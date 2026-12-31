"""
FleetGuard — Driver Expense Router with AI OCR & Fraud Detection

Allows drivers to submit fuel, toll, parking, repair, and food expenses with receipt photos.
Simulates AI OCR extraction & fraud detection for production-ready API interface.
"""

import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db, get_uow
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus, PaymentStatus, VerificationStatus
from models.operational_event import (
    EventType,
    CaptureMethod,
    EntityType,
    VerificationStatus as OESVerificationStatus,
)
from repositories.operational_event_repository import OperationalEventRepository
from models.driver_domain import Driver
from services.auth_service import get_current_user
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from models.trip_domain import Trip
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.user import User
from schemas.operational_event import OperationalEventCreate
from services.operational_event_service import OperationalEventService
from services.file_upload_service import storage_service, read_bounded_file, MAX_OCR_FILE_SIZE_BYTES
from models.driver_domain import Driver
from services.auth_service import get_current_user
from models.user import User
from config import settings
from routers.driver_mobile import get_current_driver

logger = logging.getLogger("fleetguard.driver_expenses")

router = APIRouter(prefix="/api/v1/driver-app", tags=["Driver Expenses"])


# --- Schemas ---

from schemas.expense_domain import ExpenseResponse as CanonicalExpenseResponse
from services.realtime_sync import emit_realtime_notification
from models.notification import NotificationCategory


class ExpenseCreateRequest(BaseModel):
    category: str  # FUEL, TOLL, PARKING, MAINTENANCE, ALLOWANCE, MISCELLANEOUS
    amount: float = Field(..., gt=0, le=10_000_000, description="Expense amount must be strictly positive")
    title: Optional[str] = None
    description: Optional[str] = None
    receipt_url: Optional[str] = None
    receipt_reference: Optional[str] = None
    receipt_staged_upload_id: Optional[str] = None
    staged_upload_id: Optional[str] = None
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    driver_id: Optional[int] = None  # Ignored for security, identity derived from JWT
    idempotency_key: Optional[str] = Field(None, max_length=128)
    
    # Fuel specific fields (Milestone 1C)
    fuel_quantity_liters: Optional[float] = Field(None, gt=0)
    fuel_liters: Optional[float] = Field(None, gt=0)
    fuel_type: Optional[str] = "DIESEL"
    price_per_liter: Optional[float] = None
    fuel_station: Optional[str] = None
    odometer_reading: Optional[float] = Field(None, ge=0)
    odometer: Optional[float] = Field(None, ge=0)
    is_full_tank: Optional[bool] = None
    expense_metadata: Optional[dict] = None


class ExpenseResponse(BaseModel):
    id: int
    business_id: str
    category: str
    amount: float
    currency: str = "INR"
    status: str
    expense_date: datetime
    description: Optional[str] = None
    receipt_reference: Optional[str] = None
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    fuel_liters: Optional[float] = None
    fuel_type: Optional[str] = None
    price_per_liter: Optional[float] = None
    fuel_station: Optional[str] = None
    odometer: Optional[float] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class OcrExtractResponse(BaseModel):
    upload_id: Optional[str] = None
    preview_url: Optional[str] = None
    vendor: str
    gst_number: Optional[str] = None
    date: str
    amount: float
    category: str
    fraud_risk_score: float  # 0.0 to 1.0
    is_suspicious: bool
    fraud_flags: List[str] = []
    receipt_url: Optional[str] = None
    receipt_reference: Optional[str] = None
    receipt_staged_upload_id: Optional[str] = None
    staged_upload_id: Optional[str] = None
    signed_url: Optional[str] = None


@router.post("/expenses/ocr", response_model=OcrExtractResponse)
async def process_receipt_ocr(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    uow = Depends(get_uow),
    current_user: User = Depends(get_current_user),
):
    """
    Process receipt image via AI OCR framework.
    Extracts Vendor, Date, Amount.
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    # FG-SEC-029: Bounded file read to prevent memory exhaustion
    content = await read_bounded_file(file, MAX_OCR_FILE_SIZE_BYTES)
    await file.seek(0)
    
    url = await storage_service.upload_file(file, folder=f"staging/{current_user.company_id}")
    
    # We use get_ocr_provider which instantiates based on settings.
    # Note: If openai is missing key, main.py injects a warning. For driver_expenses,
    # we can try to use it and catch RuntimeError.
    from infrastructure.ocr.provider import get_ocr_provider
    provider = get_ocr_provider()
    
    try:
        ocr_result = await provider.extract_text(
            file_data=content, 
            mime_type=file.content_type or "image/jpeg", 
            document_type="receipt"
        )
    except RuntimeError as re:
        logger.error(f"OCR AI service unavailable: {re}")
        err_str = str(re)
        detail_msg = err_str if ("not configured" in err_str.lower() or "key" in err_str.lower()) else "Receipt processing service is temporarily unavailable. Please try again later."
        raise HTTPException(
            status_code=503, 
            detail=detail_msg
        )
    except ValueError as ve:
        logger.warning(f"OCR input validation failed: {ve}")
        raise HTTPException(
            status_code=400, 
            detail="Invalid receipt image. Please upload a clear photo of the receipt."
        )
    except Exception as e:
        logger.error(f"OCR failed unexpectedly: {e}")
        raise HTTPException(
            status_code=500, 
            detail="Receipt processing failed. Please try again."
        )
    text = getattr(ocr_result, "text", "") or ""
    fields = getattr(ocr_result, "extracted_fields", None) or {}
    
    vendor = "Unknown Vendor"
    date = datetime.now().strftime("%Y-%m-%d")
    amount = 0.0
    gst_number = None

    category = "MISCELLANEOUS"

    # If text is already JSON (e.g. from structured Vision OCR provider), parse it directly
    if text.strip().startswith("{") and text.strip().endswith("}"):
        import json
        try:
            parsed = json.loads(text.strip())
            if isinstance(parsed, dict):
                vendor = parsed.get("vendor") or vendor
                date = parsed.get("date") or date
                if parsed.get("amount") is not None:
                    try:
                        amount = float(parsed["amount"])
                    except (ValueError, TypeError):
                        pass
                gst_number = parsed.get("gst_number") or gst_number
                if parsed.get("category"):
                    category = str(parsed["category"]).upper()
        except Exception:
            pass

    # Try AI Extraction only if real AI provider is selected and configured
    from services.ai_extraction_service import ai_extractor
    
    is_mock_provider = getattr(settings, "OCR_PROVIDER", "").lower() == "mock"
    if not is_mock_provider and ai_extractor.is_available and (vendor == "Unknown Vendor" and amount == 0.0):
        try:
            ai_data = await ai_extractor.extract_expense_data(text)
            if ai_data.get("vendor") or ai_data.get("amount") is not None:
                vendor = ai_data.get("vendor") or vendor
                date = ai_data.get("date") or date
                amount = float(ai_data.get("amount") or 0.0)
                gst_number = ai_data.get("gst_number")
                if ai_data.get("category"):
                    category = str(ai_data["category"]).upper()
        except Exception as e:
            logger.error(f"AI Extraction failed, falling back to basic fields: {e}")
            
    if vendor == "Unknown Vendor" and amount == 0.0:
        # Fallback to OCR Provider Extracted Fields
        vendor = fields.get("MerchantName", "Unknown Vendor")
        date = fields.get("TransactionDate", datetime.now().strftime("%Y-%m-%d"))
        
        amount_raw = fields.get("Total")
        if amount_raw is not None:
            try:
                if isinstance(amount_raw, str):
                    clean_amount = amount_raw.replace("₹", "").replace("Rs.", "").replace("INR", "").replace(",", "").strip()
                    amount = float(clean_amount)
                else:
                    amount = float(amount_raw)
            except ValueError:
                amount = 0.0
                
        gst_number = fields.get("MerchantTaxId")

    # Store OCR evidence using the existing Evidence framework
    try:
        from models.operational_event import OperationalEvent, EventType, EntityType, CaptureMethod
        from models.evidence import Evidence, EvidenceType, EvidenceStatus
        
        # Create a document upload event
        event = OperationalEvent(
            company_id=current_user.company_id,
            event_type=EventType.DOCUMENT_UPLOADED,
            entity_type=EntityType.DOCUMENT,
            entity_id=url,
            occurred_at=datetime.now(timezone.utc),
            capture_method=CaptureMethod.SYSTEM_GENERATED,
            created_by=f"user_{current_user.id}",
            payload={"url": url, "filename": file.filename}
        )
        db.add(event)
        await db.flush() # To get event.id
        
        # Create the OCR evidence record
        evidence = Evidence(
            event_id=event.id,
            evidence_type=EvidenceType.OCR_EXTRACTION,
            source=getattr(ocr_result, "provider_name", "OCR"),
            status=EvidenceStatus.COMPLETED,
            summary=f"Extracted {amount} from {vendor}",
            details=getattr(ocr_result, "text", "")[:500] if getattr(ocr_result, "text", None) else None,
            raw_data={
                "extracted_fields": getattr(ocr_result, "extracted_fields", {}),
                "confidence": getattr(ocr_result, "confidence", 1.0),
                "processing_time_ms": getattr(ocr_result, "processing_time_ms", 0),
                "provider_request_id": getattr(ocr_result, "provider_request_id", None),
                "metadata": getattr(ocr_result, "metadata", {})
            }
        )
        db.add(evidence)
        await db.commit()
    except Exception as e:
        logger.error(f"Failed to save OCR evidence: {e}")
        await db.rollback()

    signed_url = storage_service.create_signed_url(
        url, expires_in=3600, expected_company_id=current_user.company_id
    )

    upload_id_val: Optional[str] = None
    preview_url_val: Optional[str] = signed_url or url
    try:
        from services.document_link_service import stage_ocr_upload
        staged = await stage_ocr_upload(
            db,
            org_id=current_user.company_id,
            user_id=current_user.id,
            doc_category="RECEIPT",
            file_bytes=content,
            mime_type=file.content_type or "image/jpeg",
            ocr_payload={
                "vendor": vendor,
                "gst_number": gst_number,
                "date": date,
                "amount": amount,
                "category": category,
            },
            existing_storage_path=url,
        )
        await db.commit()
        upload_id_val = staged["upload_id"]
        preview_url_val = staged["preview_url"]
    except Exception as stage_err:
        logger.warning(f"Failed to record staged upload metadata: {stage_err}")

    return OcrExtractResponse(
        upload_id=upload_id_val,
        preview_url=preview_url_val,
        vendor=vendor,
        gst_number=gst_number,
        date=date,
        amount=amount,
        category=category,
        fraud_risk_score=0.0,
        is_suspicious=False,
        fraud_flags=[],
        receipt_url=url,
        receipt_reference=url,
        signed_url=signed_url or url,
    )


def _serialize_driver_expense(exp: Expense, plate: Optional[str], driver_name: Optional[str]) -> CanonicalExpenseResponse:
    signed_url = None
    ref = exp.receipt_reference or exp.receipt_url
    if ref:
        if ref.startswith("http://") or ref.startswith("https://"):
            signed_url = ref
        elif not ref.startswith("data:"):
            signed_url = storage_service.create_signed_url(
                ref, expected_company_id=exp.company_id
            )
    return CanonicalExpenseResponse(
        id=exp.id,
        business_id=exp.business_id,
        category=exp.category.value,
        title=exp.title,
        amount=exp.amount,
        approved_amount=exp.approved_amount,
        currency=exp.currency or "INR",
        status=exp.status.value,
        payment_status=exp.payment_status.value if hasattr(exp.payment_status, "value") else str(exp.payment_status or "UNPAID"),
        verification_status=exp.verification_status.value if hasattr(exp.verification_status, "value") else str(exp.verification_status or "UNVERIFIED"),
        expense_date=exp.expense_date,
        description=exp.description,
        receipt_reference=exp.receipt_reference,
        receipt_url=signed_url,
        ocr_data=exp.ocr_data,
        vehicle_id=exp.vehicle_id,
        vehicle_plate=plate,
        driver_id=exp.driver_id,
        driver_name=driver_name,
        trip_id=exp.trip_id,
        maintenance_id=exp.maintenance_id,
        company_id=exp.company_id,
        submitted_by=exp.submitted_by,
        origin_type=exp.origin_type,
        origin_id=exp.origin_id,
        reviewed_by=exp.reviewed_by,
        reviewed_at=exp.reviewed_at,
        rejection_reason=exp.rejection_reason,
        reviewer_notes=exp.reviewer_notes,
        payment_reference=exp.payment_reference,
        paid_at=exp.paid_at,
        paid_by=exp.paid_by,
        fuel_liters=exp.fuel_liters,
        fuel_type=exp.fuel_type,
        price_per_liter=exp.price_per_liter,
        fuel_station=exp.fuel_station,
        odometer=exp.odometer,
        expense_metadata=exp.expense_metadata,
        created_at=exp.created_at,
        updated_at=exp.updated_at or exp.created_at,
    )


@router.post("/expenses", response_model=CanonicalExpenseResponse, status_code=status.HTTP_201_CREATED)
async def create_expense(
    payload: ExpenseCreateRequest,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Submit a driver expense claim cleanly into the single authoritative Expense ledger."""
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Expense amount must be strictly greater than zero.")

    if not driver or driver.company_id != current_user.company_id:
        raise HTTPException(status_code=403, detail="Unauthorized driver")

    # Deduplicate offline retries via idempotency_key
    if payload.idempotency_key:
        dup_res = await db.execute(
            select(Expense).where(
                Expense.company_id == driver.company_id,
                Expense.idempotency_key == payload.idempotency_key.strip(),
            )
        )
        existing_exp = dup_res.scalar_one_or_none()
        if existing_exp:
            veh = await db.get(Vehicle, existing_exp.vehicle_id) if existing_exp.vehicle_id else None
            return _serialize_driver_expense(existing_exp, veh.registration_number if veh else None, driver.name)

    target_driver = driver
    if payload.driver_id and payload.driver_id != driver.id:
        if current_user.role == UserRole.DRIVER:
            raise HTTPException(status_code=403, detail="Drivers cannot submit expenses for another driver")
        fetched_driver = await db.get(Driver, payload.driver_id)
        if not fetched_driver or fetched_driver.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized driver")
        target_driver = fetched_driver

    resolved_vehicle_id = payload.vehicle_id
    resolved_plate: Optional[str] = None
    if resolved_vehicle_id:
        vehicle = await db.get(Vehicle, resolved_vehicle_id)
        if not vehicle or vehicle.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized vehicle")
        resolved_plate = getattr(vehicle, "registration_number", None)

    if payload.trip_id:
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized trip")
        if not resolved_vehicle_id and trip.vehicle_id:
            resolved_vehicle_id = trip.vehicle_id
            veh_from_trip = await db.get(Vehicle, resolved_vehicle_id)
            if veh_from_trip and veh_from_trip.company_id == current_user.company_id:
                resolved_plate = getattr(veh_from_trip, "registration_number", None)

    cat_enum = ExpenseCategory.normalize(payload.category)
    fuel_liters_val = payload.fuel_quantity_liters if payload.fuel_quantity_liters is not None else payload.fuel_liters
    odometer_val = payload.odometer_reading if payload.odometer_reading is not None else payload.odometer

    if cat_enum == ExpenseCategory.FUEL and fuel_liters_val is not None:
        if fuel_liters_val <= 0:
            raise HTTPException(status_code=400, detail="Fuel quantity must be greater than 0")
        if not resolved_vehicle_id:
            raise HTTPException(status_code=400, detail="vehicle_id is required for fuel expenses")

    receipt_ref = payload.receipt_reference or payload.receipt_url
    price_per_l = payload.price_per_liter
    if not price_per_l and fuel_liters_val and fuel_liters_val > 0:
        price_per_l = round(payload.amount / fuel_liters_val, 2)

    meta = dict(payload.expense_metadata or {})
    if payload.is_full_tank is not None:
        meta["is_full_tank"] = payload.is_full_tank

    business_id = f"EXP-{uuid.uuid4().hex[:10].upper()}"
    occurred_at = datetime.now(timezone.utc)
    title = payload.title or payload.description or f"{cat_enum.value.replace('_', ' ').title()} Claim"

    op_event = await OperationalEventRepository(db).record_in_transaction(
        company_id=target_driver.company_id,
        event_type=EventType.EXPENSE_ADDED,
        entity_type=EntityType.EXPENSE,
        entity_id=business_id,
        occurred_at=occurred_at,
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.PENDING,
        created_by=f"driver_{target_driver.id}",
        payload={
            "business_id": business_id,
            "category": cat_enum.value,
            "amount": payload.amount,
            "currency": "INR",
            "vehicle_id": resolved_vehicle_id,
            "driver_id": target_driver.id,
            "trip_id": payload.trip_id,
        },
        notes=payload.description or title,
    )

    expense = Expense(
        business_id=business_id,
        category=cat_enum,
        title=title,
        amount=payload.amount,
        currency="INR",
        status=ExpenseStatus.PENDING,
        payment_status=PaymentStatus.UNPAID,
        verification_status=VerificationStatus.OCR_SUCCESS if receipt_ref else VerificationStatus.UNVERIFIED,
        expense_date=occurred_at,
        description=payload.description or payload.title,
        receipt_reference=receipt_ref,
        receipt_url=receipt_ref,
        vehicle_id=resolved_vehicle_id,
        driver_id=target_driver.id,
        company_id=target_driver.company_id,
        trip_id=payload.trip_id,
        submitted_by=f"driver_{target_driver.id}",
        fuel_liters=fuel_liters_val,
        fuel_type=payload.fuel_type or "DIESEL",
        price_per_liter=price_per_l,
        fuel_station=payload.fuel_station or payload.description,
        odometer=odometer_val,
        expense_metadata=meta or None,
        idempotency_key=payload.idempotency_key.strip() if payload.idempotency_key else None,
        origin_type="driver_app",
        origin_id=f"driver_{target_driver.id}",
        operational_event_id=op_event.id,
    )

    db.add(expense)
    await db.flush()

    staged_id = payload.receipt_staged_upload_id or payload.staged_upload_id
    if staged_id:
        from services.document_link_service import promote_staged_upload
        await promote_staged_upload(
            db,
            org_id=target_driver.company_id,
            upload_id=staged_id,
            entity_type="EXPENSE",
            entity_id=expense.id,
            doc_type="RECEIPT",
            trip_id=expense.trip_id,
            uploaded_by=f"driver_{target_driver.id}",
        )

    driver_name = getattr(target_driver, "name", None) or "Driver"
    await emit_realtime_notification(
        db,
        company_id=target_driver.company_id,
        category=NotificationCategory.FINANCE,
        title=f"New Expense Claim: ₹{expense.amount:,.2f} ({cat_enum.value})",
        description=f"{driver_name} submitted {expense.title}",
        event_type="expense_submitted",
        payload={
            "expense_id": expense.id,
            "business_id": expense.business_id,
            "amount": expense.amount,
            "category": cat_enum.value,
            "status": expense.status.value,
            "driver_id": target_driver.id,
        },
        reference_type="expense",
        reference_id=str(expense.id),
        action_url="/dashboard/expenses",
    )

    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=target_driver, action="EXPENSE_CREATED", category="FINANCIAL",
        resource_type="EXPENSE", resource_id=str(expense.id), resource_name=expense.business_id,
        new_value={"amount": expense.amount, "category": cat_enum.value, "status": expense.status.value},
    )

    await db.commit()
    await db.refresh(expense)
    return _serialize_driver_expense(expense, resolved_plate, driver_name)


@router.get("/expenses", response_model=List[CanonicalExpenseResponse])
async def list_driver_expenses(
    driver_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List expenses for a specific driver with full canonical fields."""
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    target_driver = driver
    if driver_id and driver_id != driver.id:
        if current_user.role == UserRole.DRIVER:
            raise HTTPException(status_code=403, detail="Drivers can only view their own expenses")
        fetched = await db.get(Driver, driver_id)
        if not fetched or fetched.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized driver")
        target_driver = fetched

    stmt = (
        select(Expense, Vehicle.registration_number)
        .outerjoin(Vehicle, Expense.vehicle_id == Vehicle.id)
        .where(Expense.driver_id == target_driver.id)
    )
    if current_user.role != UserRole.SUPER_ADMIN:
        stmt = stmt.where(Expense.company_id == current_user.company_id)
    driver_name = getattr(target_driver, "name", None) or "Driver"
    res = await db.execute(stmt.order_by(desc(Expense.created_at)).limit(limit))
    rows = res.all() if hasattr(res, "all") else [(exp, None) for exp in (res.scalars().all() or [])]
    return [_serialize_driver_expense(exp, plate, driver_name) for exp, plate in rows]
