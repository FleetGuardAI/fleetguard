"""
FleetGuard — Operational Event Router

Exposes the Operational Event Service through REST endpoints.

This router is intentionally thin.

Responsibilities
----------------
• Validate incoming request data (handled by Pydantic / FastAPI automatically).
• Construct the service and call the appropriate method.
• Map service exceptions to HTTP status codes.
• Return the correct Pydantic response schema.
• Enforce authentication and company-level authorization.

This router does NOT:
• Access the database or repository directly.
• Contain business logic.
• Verify event payloads.
• Dispatch events.
• Update Digital Twins or Fleet Memory.

URL Prefix
----------
All endpoints are mounted at ``/api/v1/events``.

Endpoints
---------
POST   /api/v1/events                                    Submit a new event
GET    /api/v1/events                                    List events (paginated)
GET    /api/v1/events/{event_id}                         Get single event by UUID
GET    /api/v1/events/entity/{entity_type}/{entity_id}   Events for a specific entity
GET    /api/v1/events/type/{event_type}                  Events by event type
GET    /api/v1/events/status/{verification_status}       Events by verification status
PATCH  /api/v1/events/{event_id}/notes                   Update annotation
PATCH  /api/v1/events/{event_id}/metadata                Update event metadata

Exception Mapping
-----------------
EventNotFound   → HTTP 404
EventWriteError → HTTP 500

Security
--------
All endpoints require authentication via get_current_user.
Events are scoped to the authenticated user's company.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db, get_uow
from models.operational_event import EntityType, EventType, VerificationStatus
from schemas.operational_event import (
    OperationalEventCreate,
    OperationalEventResponse,
    OperationalEventUpdate,
)
from services.operational_event_service import (
    EventNotFound,
    EventWriteError,
    OperationalEventService,
)
from services.auth_service import get_current_user, requires_role, require_any_permission
from models.user import User, UserRole

_EVENT_READ_ROLES = (
    UserRole.COMPANY_ADMIN,
    UserRole.FLEET_MANAGER,
    UserRole.DISPATCHER,
    UserRole.ACCOUNTANT,
    UserRole.ADMIN,
    UserRole.SUPER_ADMIN,
)

router = APIRouter(
    prefix="/api/v1/events",
    tags=["Operational Events"],
    dependencies=[Depends(require_any_permission("dashboard.view", "vehicles.view", "drivers.view", "trips.view", "fuel.view", "expenses.view", "maintenance.view"))],
)


# ---------------------------------------------------------------------------
# Dependency — service factory
# ---------------------------------------------------------------------------

from dispatchers.event_dispatcher import default_dispatcher

def get_event_service(
    uow = Depends(get_uow),
) -> OperationalEventService:
    """
    FastAPI dependency that constructs an ``OperationalEventService``.

    Inject with ``Depends(get_event_service)`` in endpoint signatures.
    """
    return OperationalEventService(uow, dispatcher=default_dispatcher)


# ---------------------------------------------------------------------------
# PATCH schemas (inline — narrow request bodies for update endpoints)
# ---------------------------------------------------------------------------

from pydantic import BaseModel, Field


class NotesUpdateRequest(BaseModel):
    """Request body for PATCH /events/{event_id}/notes."""

    notes: str | None = Field(
        None,
        description="Free-text annotation. Pass null to clear the notes field.",
        examples=["Reviewed and confirmed by fleet manager."],
    )


class MetadataUpdateRequest(BaseModel):
    """Request body for PATCH /events/{event_id}/metadata."""

    event_metadata: dict[str, Any] = Field(
        ...,
        description=(
            "Operational metadata to associate with the event. "
            "Replaces the existing metadata entirely."
        ),
        examples=[{"enriched_by": "validation_engine_v1", "processed_at": "2026-07-14T10:00:00Z"}],
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _handle_service_error(exc: Exception, event_id: uuid.UUID | None = None) -> None:
    """
    Translate service-layer exceptions into appropriate HTTP responses.

    Called at the bottom of every except block in this router.
    """
    if isinstance(exc, EventNotFound):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Operational event '{exc.event_id}' not found.",
        )
    if isinstance(exc, EventWriteError):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Event write error: {exc.detail}",
        )
    # Unexpected — re-raise so FastAPI's default handler logs it
    raise exc


# ---------------------------------------------------------------------------
# POST /api/v1/events
# ---------------------------------------------------------------------------

@router.post(
    "",
    response_model=OperationalEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a new Operational Event",
    description=(
        "Record a new fleet Operational Event. "
        "Internal pipeline events and system-generated capture methods are forbidden via REST."
    ),
)
async def create_event(
    payload: OperationalEventCreate,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(get_current_user),
) -> OperationalEventResponse:
    """Submit a new fleet Operational Event. Requires authentication & role/event-type guardrails."""
    from models.operational_event import EventType as _ET
    from models.user import UserRole as _UR
    from schemas.operational_event import CaptureMethod as _CM

    forbidden_internal_events = {
        _ET.VALIDATION_SUCCEEDED,
        _ET.VALIDATION_FAILED,
        _ET.VALIDATION_DISPUTED,
        _ET.PROCESSING_COMPLETED,
        _ET.PROCESSING_FAILED,
        _ET.EVIDENCE_PACKAGE_READY,
    }
    if payload.event_type in forbidden_internal_events:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Internal pipeline event types cannot be submitted externally.",
        )

    if payload.capture_method == _CM.SYSTEM_GENERATED and current_user.role != _UR.SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="SYSTEM_GENERATED capture method is restricted to internal workers.",
        )

    if current_user.role == _UR.DRIVER:
        privileged_events = {
            _ET.EXPENSE_APPROVED, _ET.EXPENSE_REJECTED,
            _ET.DRIVER_REGISTERED, _ET.DRIVER_STATUS_CHANGED, _ET.DRIVER_ASSIGNED, _ET.DRIVER_UNASSIGNED,
            _ET.VEHICLE_REGISTERED, _ET.VEHICLE_STATUS_CHANGED, _ET.VEHICLE_ASSIGNED, _ET.VEHICLE_UNASSIGNED,
            _ET.ASSET_REGISTERED, _ET.ASSET_INSTALLED, _ET.ASSET_REMOVED, _ET.ASSET_RETIRED,
            _ET.TYRE_REGISTERED, _ET.TYRE_RETIRED,
        }
        if payload.event_type in privileged_events:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Drivers cannot submit administrative state-mutation events.",
            )

    try:
        # Derive created_by from the authenticated user (ignore spoofed client created_by)
        payload.created_by = str(current_user.id)
        return await service.create_event(current_user.company_id, payload)
    except (EventNotFound, EventWriteError) as exc:
        _handle_service_error(exc)


# ---------------------------------------------------------------------------
# GET /api/v1/events
# ---------------------------------------------------------------------------

@router.get(
    "",
    response_model=list[OperationalEventResponse],
    status_code=status.HTTP_200_OK,
    summary="List Operational Events",
    description="Return a paginated list of all events, ordered by occurred_at descending.",
)
async def list_events(
    limit: Annotated[int, Query(ge=1, le=200, description="Maximum records to return.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Records to skip.")] = 0,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(get_current_user),
) -> list[OperationalEventResponse]:
    """List all Operational Events with pagination. Requires authentication."""
    events = await service.list_events(current_user.company_id, limit=limit, offset=offset)
    return list(events)


# ---------------------------------------------------------------------------
# GET /api/v1/events/entity/{entity_type}/{entity_id}
#
# NOTE: Static-prefix routes (/entity/, /type/, /status/) are defined BEFORE
# the parameterised /{event_id} route so FastAPI does not mistake them for UUID
# path parameters.
# ---------------------------------------------------------------------------

@router.get(
    "/entity/{entity_type}/{entity_id}",
    response_model=list[OperationalEventResponse],
    status_code=status.HTTP_200_OK,
    summary="List Events for a Specific Entity",
    description=(
        "Return all events for a given fleet entity (e.g. vehicle MH12AB1234). "
        "Uses the composite (entity_type, entity_id) index."
    ),
)
async def list_events_by_entity(
    entity_type: EntityType,
    entity_id: str,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(get_current_user),
) -> list[OperationalEventResponse]:
    """List all events for a specific fleet entity. Requires authentication."""
    events = await service.list_events_by_entity(
        current_user.company_id, entity_type, entity_id, limit=limit, offset=offset
    )
    return list(events)


# ---------------------------------------------------------------------------
# GET /api/v1/events/type/{event_type}
# ---------------------------------------------------------------------------

@router.get(
    "/type/{event_type}",
    response_model=list[OperationalEventResponse],
    status_code=status.HTTP_200_OK,
    summary="List Events by Event Type",
    description="Return all events of a given EventType (e.g. FUEL_FILLED).",
)
async def list_events_by_type(
    event_type: EventType,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(get_current_user),
) -> list[OperationalEventResponse]:
    """List all events of a specific EventType. Requires authentication."""
    events = await service.list_events_by_type(current_user.company_id, event_type, limit=limit, offset=offset)
    return list(events)


# ---------------------------------------------------------------------------
# GET /api/v1/events/status/{verification_status}
# ---------------------------------------------------------------------------

@router.get(
    "/status/{verification_status}",
    response_model=list[OperationalEventResponse],
    status_code=status.HTTP_200_OK,
    summary="List Events by Verification Status",
    description=(
        "Return all events in a given verification state "
        "(PENDING, VERIFIED, DISPUTED, REJECTED)."
    ),
)
async def list_events_by_status(
    verification_status: VerificationStatus,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(get_current_user),
) -> list[OperationalEventResponse]:
    """List all events in a specific VerificationStatus state. Requires authentication."""
    events = await service.list_events_by_verification_status(
        current_user.company_id, verification_status, limit=limit, offset=offset
    )
    return list(events)


# ---------------------------------------------------------------------------
# GET /api/v1/events/{event_id}
# ---------------------------------------------------------------------------

@router.get(
    "/{event_id}",
    response_model=OperationalEventResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a Single Operational Event",
    description="Retrieve a single Operational Event by its UUID.",
)
async def get_event(
    event_id: uuid.UUID,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(requires_role(*_EVENT_READ_ROLES)),
) -> OperationalEventResponse:
    """Retrieve a single Operational Event by UUID. Restricted to operational/management roles."""
    try:
        return await service.get_event(event_id, current_user.company_id)
    except EventNotFound as exc:
        _handle_service_error(exc)


# ---------------------------------------------------------------------------
# PATCH /api/v1/events/{event_id}/notes
# ---------------------------------------------------------------------------

@router.patch(
    "/{event_id}/notes",
    response_model=OperationalEventResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Event Notes",
    description=(
        "Update the free-text annotation of an existing event. "
        "Pass null to clear the notes field."
    ),
)
async def update_event_notes(
    event_id: uuid.UUID,
    payload: NotesUpdateRequest,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(get_current_user),
) -> OperationalEventResponse:
    """Update the notes annotation of an Operational Event. Restricted to management roles."""
    from models.user import UserRole as _UR
    if current_user.role == _UR.DRIVER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
    try:
        return await service.update_notes(event_id, current_user.company_id, payload.notes)
    except (EventNotFound, EventWriteError) as exc:
        _handle_service_error(exc)


# ---------------------------------------------------------------------------
# PATCH /api/v1/events/{event_id}/metadata
# ---------------------------------------------------------------------------

@router.patch(
    "/{event_id}/metadata",
    response_model=OperationalEventResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Event Metadata",
    description=(
        "Replace the event_metadata JSONB field of an existing event. "
        "Restricted to fleet managers and administrators."
    ),
)
async def update_event_metadata(
    event_id: uuid.UUID,
    payload: MetadataUpdateRequest,
    service: OperationalEventService = Depends(get_event_service),
    current_user: User = Depends(get_current_user),
) -> OperationalEventResponse:
    """Replace the event_metadata of an Operational Event. Restricted to management roles."""
    from models.user import UserRole as _UR
    if current_user.role not in (_UR.COMPANY_ADMIN, _UR.FLEET_MANAGER, _UR.ADMIN, _UR.SUPER_ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
    try:
        return await service.update_metadata(event_id, current_user.company_id, payload.event_metadata)
    except (EventNotFound, EventWriteError) as exc:
        _handle_service_error(exc)
