"""
FleetGuard — Copilot Router
Provides authenticated endpoints for AI Copilot chat and full conversation history management.
All endpoints strictly enforce tenant and user isolation.
"""

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select

import database
from services.auth_service import get_current_user, requires_role, require_any_permission
from models.operational_memory import FindingResolution
from models.user import User, UserRole
from database import bind_session_tenant, get_read_uow, get_uow
from infrastructure.uow import AbstractUnitOfWork, SqlAlchemyUnitOfWork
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
)
from infrastructure.llm.provider import LLMValidationError, LLMServiceUnavailableError
from services.copilot_service import CopilotService
from services.morning_briefing_service import MorningBriefingService


router = APIRouter(
    prefix="/copilot",
    tags=["Copilot"],
    dependencies=[Depends(require_any_permission("dashboard.view", "vehicles.view", "drivers.view", "trips.view", "expenses.view", "maintenance.view"))],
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

    service = MorningBriefingService(db=uow, company_id=current_user.company_id)
    return await service.generate_briefing(limit=limit)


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
