"""
FleetGuard — Copilot Router
Provides authenticated endpoints for AI Copilot chat and full conversation history management.
All endpoints strictly enforce tenant and user isolation.
"""

import base64
import hashlib
import inspect
import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select

import database
from services.auth_service import get_current_user, requires_role, require_any_permission
from services.subscription_service import require_feature
from services.cache_service import cache_service
from models.driver_domain import Driver
from models.operational_memory import FindingResolution
from models.trip_domain import Trip
from models.user import User, UserRole
from database import bind_session_tenant, get_read_uow, get_uow
from infrastructure.uow import AbstractUnitOfWork, SqlAlchemyUnitOfWork
from routers.ws_driver import emit_ws_room_event
from schemas.approval_queue import (
    ApprovalQueueItemOut,
    ApprovalQueueListResponse,
    ApprovalStatus,
    ApproveQueueItemRequest,
    DriverNudgeRequest,
    DriverNudgeResponse,
    RejectQueueItemRequest,
    SubmissionType,
)
from schemas.copilot import (
    CopilotChatRequest,
    CopilotChatResponse,
    CreateConversationRequest,
    UpdateConversationRequest,
    ConversationOut,
    ConversationListResponse,
    ConversationDetailResponse,
    DeleteConversationResponse,
    MorningBriefingResponse,
    FindingResolutionUpsertRequest,
    FindingResolutionOut,
    FindingResolutionListResponse,
    DeleteFindingResolutionResponse,
    ReceiptDraftPayload,
    VoiceTranscribeResponse,
)
from infrastructure.llm.openai_provider import OpenAIProvider
from infrastructure.llm.provider import LLMProviderError, LLMValidationError, LLMServiceUnavailableError
from services.approval_queue_service import ApprovalQueueService
from services.copilot_service import CopilotService
from services.morning_briefing_service import (
    MorningBriefingService,
    normalize_text_for_indian_tts,
)
from services.owner_today_service import OwnerTodayService
from services.receipt_extraction_service import ReceiptExtractionService
from services.voice_transcription_service import VoiceTranscriptionService
from utils.rate_limiter import limiter


router = APIRouter(
    prefix="/copilot",
    tags=["Copilot"],
    dependencies=[
        Depends(require_any_permission("dashboard.view", "vehicles.view", "drivers.view", "trips.view", "expenses.view", "maintenance.view")),
        Depends(require_feature("operational_intelligence")),
    ],
)
logger = logging.getLogger("fleetguard.routers.copilot")
_COPILOT_ROLES = (
    UserRole.COMPANY_ADMIN,
    UserRole.FLEET_MANAGER,
    UserRole.DISPATCHER,
    UserRole.ACCOUNTANT,
    UserRole.ADMIN,
    UserRole.SUPER_ADMIN,
)


_BRIEF_TEXT_TTL_SECONDS = 300
_brief_text_mem_cache: dict[str, tuple[float, dict]] = {}


def _brief_text_cache_enabled() -> bool:
    if os.environ.get("ENABLE_BRIEFING_CACHE_IN_TESTS") == "1":
        return True
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return True


async def _get_cached_briefing(company_id: int, limit: int) -> Optional[MorningBriefingResponse]:
    if not _brief_text_cache_enabled():
        return None
    cache_key = f"company:{int(company_id)}:brief_text:{int(limit)}"
    redis_client = getattr(cache_service, "redis_client", None)
    if redis_client is not None:
        try:
            raw = redis_client.get(cache_key)
            if inspect.isawaitable(raw):
                raw = await raw
            if raw:
                data = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
                return MorningBriefingResponse.model_validate(data)
        except Exception:
            pass

    entry = _brief_text_mem_cache.get(cache_key)
    if entry is not None:
        exp, payload = entry
        if time.monotonic() < exp:
            return MorningBriefingResponse.model_validate(payload)
        _brief_text_mem_cache.pop(cache_key, None)
    return None


async def _set_cached_briefing(company_id: int, limit: int, briefing: MorningBriefingResponse) -> None:
    if not _brief_text_cache_enabled():
        return
    cache_key = f"company:{int(company_id)}:brief_text:{int(limit)}"
    payload = briefing.model_dump(mode="json")
    redis_client = getattr(cache_service, "redis_client", None)
    if redis_client is not None:
        try:
            res = redis_client.set(
                cache_key,
                json.dumps(payload),
                ex=_BRIEF_TEXT_TTL_SECONDS,
            )
            if inspect.isawaitable(res):
                await res
        except Exception:
            pass
    if len(_brief_text_mem_cache) >= 256:
        _brief_text_mem_cache.clear()
    _brief_text_mem_cache[cache_key] = (time.monotonic() + _BRIEF_TEXT_TTL_SECONDS, payload)


async def _invalidate_briefing_cache(company_id: int) -> None:
    prefix = f"company:{int(company_id)}:brief_text:"
    for k in [k for k in list(_brief_text_mem_cache.keys()) if k.startswith(prefix)]:
        _brief_text_mem_cache.pop(k, None)
    redis_client = getattr(cache_service, "redis_client", None)
    if redis_client is not None:
        for lim in range(1, 11):
            try:
                res = redis_client.delete(f"{prefix}{lim}")
                if inspect.isawaitable(res):
                    await res
            except Exception:
                pass


@router.get(
    "/morning-briefing",
    response_model=MorningBriefingResponse,
    summary="Proactive Morning Briefing & Exception Triage",
    description="Aggregates top fuel, maintenance, trip, and document expiry exceptions ranked by urgency and INR impact.",
)
async def get_morning_briefing(
    limit: int = Query(5, ge=1, le=10, description="Max priority exception items to return"),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> MorningBriefingResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    briefing = await _get_cached_briefing(current_user.company_id, limit)
    if briefing is None:
        service = MorningBriefingService(db=uow, company_id=current_user.company_id)
        briefing = await service.generate_briefing(limit=limit)
        await _set_cached_briefing(current_user.company_id, limit, briefing)

    today_feed = await OwnerTodayService(uow, company_id=current_user.company_id).get_today_feed()
    briefing.today_script = MorningBriefingService.build_today_audio_script(
        today_feed,
        lang="hinglish",
    )
    return briefing


_AUDIO_BRIEF_TTL_SECONDS = 6 * 3600
_AUDIO_MEM_CACHE_MAX_ENTRIES = 256
_audio_mem_cache: dict[str, tuple[float, bytes]] = {}


async def _get_cached_brief_audio(cache_key: str) -> Optional[bytes]:
    redis_client = getattr(cache_service, "redis_client", None)
    if redis_client is not None:
        try:
            raw = redis_client.get(cache_key)
            if inspect.isawaitable(raw):
                raw = await raw
            if raw is None:
                return None
            if isinstance(raw, (bytes, bytearray)):
                return bytes(raw)
            if isinstance(raw, str):
                if raw.startswith("b64:"):
                    return base64.b64decode(raw[4:])
                return raw.encode("latin-1")
        except Exception as exc:
            logger.warning("Redis brief audio cache get failed for %s: %s", cache_key, exc)
            return None

    entry = _audio_mem_cache.get(cache_key)
    if entry is not None:
        exp, payload = entry
        if time.monotonic() < exp:
            return payload
        _audio_mem_cache.pop(cache_key, None)
    return None


async def _set_cached_brief_audio(cache_key: str, audio_bytes: bytes) -> None:
    redis_client = getattr(cache_service, "redis_client", None)
    if redis_client is not None:
        try:
            encoded = "b64:" + base64.b64encode(audio_bytes).decode("ascii")
            res = redis_client.set(cache_key, encoded, ex=_AUDIO_BRIEF_TTL_SECONDS)
            if inspect.isawaitable(res):
                await res
            return
        except Exception as exc:
            logger.warning("Redis brief audio cache set failed for %s: %s", cache_key, exc)

    if len(_audio_mem_cache) >= _AUDIO_MEM_CACHE_MAX_ENTRIES:
        oldest_key = next(iter(_audio_mem_cache), None)
        if oldest_key:
            _audio_mem_cache.pop(oldest_key, None)
    _audio_mem_cache[cache_key] = (time.monotonic() + _AUDIO_BRIEF_TTL_SECONDS, audio_bytes)


@router.get(
    "/morning-briefing/audio",
    summary="Cached 30-Second Hinglish Morning Audio Brief",
    description="Synthesizes and caches a deterministic spoken morning briefing from active fleet exceptions and pending approvals.",
)
async def get_morning_briefing_audio(
    lang: Literal["hinglish", "en"] = Query("hinglish", description="Spoken briefing language"),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> Response:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    today_feed = await OwnerTodayService(uow, company_id=current_user.company_id).get_today_feed()
    raw_script = MorningBriefingService.build_today_audio_script(today_feed, lang=lang)
    script = normalize_text_for_indian_tts(raw_script)

    items_hash = hashlib.sha256(script.encode("utf-8")).hexdigest()
    yyyy_mm_dd = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cache_key = f"company:{current_user.company_id}:brief_audio:{yyyy_mm_dd}:{lang}:{items_hash[:16]}"

    cached_bytes = await _get_cached_brief_audio(cache_key)
    if cached_bytes is not None:
        return Response(
            content=cached_bytes,
            media_type="audio/mpeg",
            headers={"X-Audio-Cache": "HIT"},
        )

    try:
        audio_bytes = await OpenAIProvider().synthesize_speech(script, lang=lang)
    except LLMServiceUnavailableError as se:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(se) or "Morning audio briefing TTS service is temporarily unavailable.",
        )
    await _set_cached_brief_audio(cache_key, audio_bytes)
    return Response(
        content=audio_bytes,
        media_type="audio/mpeg",
        headers={"X-Audio-Cache": "MISS"},
    )


def _to_resolution_out(row: FindingResolution) -> FindingResolutionOut:
    return FindingResolutionOut(
        id=str(row.id),
        company_id=row.company_id,
        finding_key=row.finding_key,
        domain=row.domain,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        status=row.status,
        reason_note=row.reason_note,
        snooze_until=row.snooze_until,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post(
    "/findings/resolutions",
    response_model=FindingResolutionOut,
    summary="Upsert Finding Resolution / Snooze",
    description="Acknowledge, snooze, or resolve a fleet intelligence finding for the authenticated tenant.",
)
async def upsert_finding_resolution(
    payload: FindingResolutionUpsertRequest,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> FindingResolutionOut:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    session = getattr(uow, "session", None) or getattr(uow, "_session", None)
    now = datetime.now(timezone.utc)
    snooze_until = (
        now + timedelta(days=payload.snooze_days)
        if payload.status == "SNOOZED" and payload.snooze_days is not None
        else None
    )

    existing = (
        await session.execute(
            select(FindingResolution).where(
                FindingResolution.company_id == current_user.company_id,
                FindingResolution.finding_key == payload.finding_key,
            )
        )
    ).scalar_one_or_none()

    if existing:
        existing.domain = payload.domain
        existing.entity_type = payload.entity_type
        existing.entity_id = payload.entity_id
        existing.status = payload.status
        existing.reason_note = payload.reason_note
        existing.snooze_until = snooze_until
        existing.created_by = current_user.id
        existing.updated_at = now
        row = existing
    else:
        row = FindingResolution(
            id=uuid.uuid4(),
            company_id=current_user.company_id,
            finding_key=payload.finding_key,
            domain=payload.domain,
            entity_type=payload.entity_type,
            entity_id=payload.entity_id,
            status=payload.status,
            reason_note=payload.reason_note,
            snooze_until=snooze_until,
            created_by=current_user.id,
        )
        session.add(row)

    await session.flush()
    await uow.commit()
    await session.refresh(row)
    await _invalidate_briefing_cache(current_user.company_id)
    return _to_resolution_out(row)


@router.get(
    "/findings/resolutions",
    response_model=FindingResolutionListResponse,
    summary="List Finding Resolutions",
    description="List active or historical finding resolutions for the authenticated tenant.",
)
async def list_finding_resolutions(
    status_filter: Optional[Literal["ACKNOWLEDGED", "SNOOZED", "RESOLVED"]] = Query(
        None,
        alias="status",
        description="Optional resolution status filter",
    ),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> FindingResolutionListResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    session = getattr(uow, "session", None) or getattr(uow, "_session", None)
    stmt = (
        select(FindingResolution)
        .where(FindingResolution.company_id == current_user.company_id)
        .order_by(FindingResolution.updated_at.desc())
    )
    if status_filter:
        stmt = stmt.where(FindingResolution.status == status_filter)

    rows = (await session.execute(stmt)).scalars().all()
    items = [_to_resolution_out(r) for r in rows]
    return FindingResolutionListResponse(items=items, total_count=len(items))


@router.delete(
    "/findings/resolutions/{finding_key:path}",
    response_model=DeleteFindingResolutionResponse,
    summary="Reopen / Clear Finding Resolution",
    description="Deletes a finding resolution so the finding is actively monitored again.",
)
async def delete_finding_resolution(
    finding_key: str,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> DeleteFindingResolutionResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    session = getattr(uow, "session", None) or getattr(uow, "_session", None)
    res = await session.execute(
        delete(FindingResolution).where(
            FindingResolution.company_id == current_user.company_id,
            FindingResolution.finding_key == finding_key,
        )
    )
    if not res.rowcount:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding resolution not found.",
        )

    await uow.commit()
    await _invalidate_briefing_cache(current_user.company_id)
    return DeleteFindingResolutionResponse(success=True, finding_key=finding_key)


@router.post(
    "/chat",
    response_model=CopilotChatResponse,
    summary="Interact with Fleet Copilot",
    description="Send a message to the AI copilot. Automatically scopes tools, history, and memory to the authenticated user's fleet."
)
async def chat_with_copilot(
    request: CopilotChatRequest,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow)
) -> CopilotChatResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company."
        )

    try:
        service = CopilotService(
            uow=uow,
            company_id=current_user.company_id,
            user_id=current_user.id,
            user_name=current_user.full_name or "Fleet Manager"
        )
        response = await service.chat(request)
        return response
    except PermissionError as pe:
        logger.warning(f"Unauthorized or invalid conversation access: {pe}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found or unauthorized access."
        )
    except LLMValidationError as ve:
        logger.error(f"Provider tool schema or argument validation failure: {ve}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The AI provider could not process the tool parameters for this request. Please try rephrasing your question."
        )
    except LLMServiceUnavailableError as se:
        logger.error(f"LLM provider service unavailable: {se}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The AI service is temporarily unavailable. Please try again in a few moments."
        )
    except RuntimeError as re:
        logger.error(f"Copilot runtime failure: {re}")
        user_msg = str(re)
        if any(marker in user_msg for marker in ("{", "Error code:", "failed_generation", "Traceback", "BadRequestError")):
            user_msg = "The AI service encountered an issue processing tool arguments. Please try again or rephrase your request."
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=user_msg
        )
    except Exception as e:
        logger.error(f"Error in Copilot chat: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while communicating with the Copilot service. Please try again later."
        )


@router.post(
    "/chat/stream",
    summary="Stream Fleet Copilot Response (SSE)",
    description="Streams tool execution status, verified event citations, and response tokens over Server-Sent Events.",
)
async def stream_chat_with_copilot(
    request: CopilotChatRequest,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
):
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    company_id = current_user.company_id
    user_id = current_user.id
    user_name = current_user.full_name or "Fleet Manager"

    async def event_generator():
        async with SqlAlchemyUnitOfWork(database.async_session_factory) as uow:
            await bind_session_tenant(uow.session, company_id)
            service = CopilotService(
                uow=uow,
                company_id=company_id,
                user_id=user_id,
                user_name=user_name,
            )
            async for item in service.chat_stream(request):
                event_name = item.get("event", "message")
                data_payload = json.dumps(item.get("data", {}), default=str)
                yield f"event: {event_name}\ndata: {data_payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/receipts/extract",
    response_model=ReceiptDraftPayload,
    summary="Extract Fuel Receipt Draft (Zero DB Expense Mutations)",
    description="Validates and stages a receipt image, extracts structured fuel fields via isolated Vision OCR, and returns an editable draft.",
)
async def extract_receipt_draft(
    file: UploadFile = File(...),
    conversation_id: Optional[str] = Form(None),
    vehicle_id: Optional[str] = Form(None),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> ReceiptDraftPayload:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    conv_id = conversation_id.strip() if conversation_id and conversation_id.strip() else None
    if conv_id:
        conv = await uow.repositories.conversation.get_conversation(
            conv_id,
            user_id=current_user.id,
            company_id=current_user.company_id,
        )
        if not conv:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found or unauthorized access.",
            )

    service = ReceiptExtractionService(
        db=uow,
        company_id=current_user.company_id,
        user_id=current_user.id,
    )
    try:
        draft = await service.extract_receipt(
            file=file,
            conversation_id=conv_id,
            context_vehicle_id=vehicle_id,
        )
    except HTTPException:
        await uow.rollback()
        raise
    except LLMValidationError as ve:
        await uow.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(ve) or "Could not extract fuel receipt fields cleanly. Please try a clearer image.",
        )
    except (LLMServiceUnavailableError, LLMProviderError) as se:
        await uow.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(se) or "Receipt Vision service is temporarily unavailable.",
        )
    except Exception as exc:
        logger.error("Unexpected receipt extraction failure: %s", exc, exc_info=True)
        await uow.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Could not process the receipt image cleanly. Please upload a clearer PNG/JPG photo or enter details manually.",
        )

    if conv_id:
        await uow.repositories.conversation.add_message(
            conversation_id=conv_id,
            role="assistant",
            content="Extracted fuel receipt details below. Review the fields and click **Log Fuel Expense** to confirm.",
            message_metadata={"expense_drafts": [draft.model_dump(mode="json")]},
        )

    await uow.commit()
    return draft


@router.post(
    "/voice/transcribe",
    response_model=VoiceTranscribeResponse,
    summary="Transcribe Ephemeral Hinglish Fleet Voice Command",
    description="Validates in-memory audio, primes STT with tenant-scoped vehicle plates, and returns a normalized transcript without persisting audio.",
)
@limiter.limit("20/minute")
async def transcribe_voice_command(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> VoiceTranscribeResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )

    service = VoiceTranscriptionService(
        db=uow,
        company_id=current_user.company_id,
    )
    return await service.transcribe(file=file)



@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    summary="List Conversations",
    description="Lists persistent conversations for the authenticated user and company, ordered by recent activity."
)
async def list_conversations(
    limit: int = Query(20, ge=1, le=100, description="Max conversations to retrieve"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow)
) -> ConversationListResponse:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = CopilotService(
        uow=uow,
        company_id=current_user.company_id,
        user_id=current_user.id,
        user_name=current_user.full_name or "Fleet Manager"
    )
    return await service.list_conversations(limit=limit, offset=offset)


@router.post(
    "/conversations",
    response_model=ConversationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create Conversation",
    description="Explicitly starts a fresh conversation thread with a unique ID."
)
async def create_conversation(
    request: CreateConversationRequest = CreateConversationRequest(),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow)
) -> ConversationOut:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = CopilotService(
        uow=uow,
        company_id=current_user.company_id,
        user_id=current_user.id,
        user_name=current_user.full_name or "Fleet Manager"
    )
    return await service.create_conversation(title=request.title)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Get Conversation Detail",
    description="Retrieves a conversation's details and full chronological messages. Strictly scoped to the authenticated user and tenant."
)
async def get_conversation_detail(
    conversation_id: str,
    limit: int = Query(100, ge=1, le=500, description="Max messages to retrieve"),
    offset: int = Query(0, ge=0, description="Message pagination offset"),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow)
) -> ConversationDetailResponse:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = CopilotService(
        uow=uow,
        company_id=current_user.company_id,
        user_id=current_user.id,
        user_name=current_user.full_name or "Fleet Manager"
    )
    try:
        return await service.get_conversation_detail(conversation_id, limit=limit, offset=offset)
    except PermissionError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found or unauthorized access.")


@router.patch(
    "/conversations/{conversation_id}",
    response_model=ConversationOut,
    summary="Update Conversation Title",
    description="Updates the title of an existing conversation."
)
async def update_conversation_title(
    conversation_id: str,
    request: UpdateConversationRequest,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow)
) -> ConversationOut:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = CopilotService(
        uow=uow,
        company_id=current_user.company_id,
        user_id=current_user.id,
        user_name=current_user.full_name or "Fleet Manager"
    )
    try:
        return await service.update_conversation_title(conversation_id, request.title)
    except PermissionError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found or unauthorized access.")


@router.delete(
    "/conversations/{conversation_id}",
    response_model=DeleteConversationResponse,
    summary="Delete Conversation",
    description="Soft-deletes a conversation and its messages. Enforces strict ownership checks."
)
async def delete_conversation(
    conversation_id: str,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow)
) -> DeleteConversationResponse:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = CopilotService(
        uow=uow,
        company_id=current_user.company_id,
        user_id=current_user.id,
        user_name=current_user.full_name or "Fleet Manager"
    )
    try:
        await service.delete_conversation(conversation_id)
        return DeleteConversationResponse(success=True, message="Conversation deleted successfully.")
    except PermissionError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found or unauthorized access.")


@router.delete(
    "/conversations",
    response_model=DeleteConversationResponse,
    summary="Clear History",
    description="Clears all conversation history for the authenticated user within their company."
)
async def clear_all_conversations(
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow)
) -> DeleteConversationResponse:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = CopilotService(
        uow=uow,
        company_id=current_user.company_id,
        user_id=current_user.id,
        user_name=current_user.full_name or "Fleet Manager"
    )
    count = await service.clear_all_conversations()
    return DeleteConversationResponse(success=True, message=f"Successfully cleared {count} conversations.")


@router.get(
    "/approvals",
    response_model=ApprovalQueueListResponse,
    summary="List Copilot Approval Queue Items",
    description="Lists staged driver submissions awaiting owner approval or previously reviewed within the company.",
)
async def list_approval_queue_items(
    status_filter: Optional[ApprovalStatus] = Query("PENDING", alias="status"),
    submission_type: Optional[SubmissionType] = Query(None),
    limit: int = Query(20, ge=1, le=50),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> ApprovalQueueListResponse:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = ApprovalQueueService(uow=uow, company_id=current_user.company_id)
    return await service.list_items(
        status_filter=status_filter,
        submission_type=submission_type,
        limit=limit,
    )


@router.post(
    "/approvals/{item_id}/approve",
    response_model=ApprovalQueueItemOut,
    summary="1-Tap Approve Queued Submission",
    description="Commits a staged PENDING queue item into authoritative domain and operational event records.",
)
async def approve_queue_item(
    item_id: str,
    payload: Optional[ApproveQueueItemRequest] = Body(default=None),
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> ApprovalQueueItemOut:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = ApprovalQueueService(uow=uow, company_id=current_user.company_id)
    return await service.approve_item(
        item_id=item_id,
        reviewer_user_id=current_user.id,
        overrides=payload.overrides if payload else None,
    )


@router.post(
    "/approvals/{item_id}/reject",
    response_model=ApprovalQueueItemOut,
    summary="Reject Queued Submission",
    description="Rejects a staged PENDING queue item with a reason and notifies the driver post-commit.",
)
async def reject_queue_item(
    item_id: str,
    payload: RejectQueueItemRequest,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> ApprovalQueueItemOut:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    service = ApprovalQueueService(uow=uow, company_id=current_user.company_id)
    return await service.reject_item(
        item_id=item_id,
        reviewer_user_id=current_user.id,
        rejection_reason=payload.rejection_reason,
    )


@router.post(
    "/drivers/{driver_id}/nudge",
    response_model=DriverNudgeResponse,
    summary="Send Action Nudge to Driver",
    description="Sends a real-time WebSocket nudge to a tenant driver (e.g., requesting receipt or POD upload).",
)
async def nudge_driver(
    driver_id: int,
    payload: DriverNudgeRequest,
    current_user: User = Depends(requires_role(*_COPILOT_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> DriverNudgeResponse:
    if not current_user.company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not associated with a company.")

    session = getattr(uow, "session", None) or getattr(uow, "_session", None)
    driver = (
        await session.execute(
            select(Driver).where(
                Driver.id == driver_id,
                Driver.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if driver is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Driver not found.")

    if payload.trip_id is not None:
        trip = (
            await session.execute(
                select(Trip).where(
                    Trip.id == payload.trip_id,
                    Trip.company_id == current_user.company_id,
                )
            )
        ).scalar_one_or_none()
        if trip is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found.")

    await emit_ws_room_event(
        f"company:{current_user.company_id}:driver:{driver.id}",
        "driver.nudge",
        {
            "driver_id": driver.id,
            "company_id": current_user.company_id,
            "topic": payload.topic,
            "trip_id": payload.trip_id,
            "note": payload.note,
            "nudged_by": current_user.id,
        },
    )
    return DriverNudgeResponse(
        success=True,
        driver_id=driver.id,
        company_id=current_user.company_id,
        topic=payload.topic,
        trip_id=payload.trip_id,
        note=payload.note,
    )
