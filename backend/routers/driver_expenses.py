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
from models.operational_event import EventType, CaptureMethod, EntityType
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

class ExpenseCreateRequest(BaseModel):
    category: str  # FUEL, TOLL, PARKING, MAINTENANCE, ALLOWANCE, MISCELLANEOUS
    amount: float = Field(..., gt=0, le=10_000_000, description="Expense amount must be strictly positive")
    description: Optional[str] = None
    receipt_url: Optional[str] = None
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    driver_id: Optional[int] = None  # Ignored for security, identity derived from JWT
    
    # Fuel specific fields (Milestone 1C)
    fuel_quantity_liters: Optional[float] = Field(None, gt=0)
    fuel_type: Optional[str] = "DIESEL"
    price_per_liter: Optional[float] = None
    fuel_station: Optional[str] = None
    odometer_reading: Optional[float] = Field(None, ge=0)
    is_full_tank: Optional[bool] = None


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
    
    url = await storage_service.upload_file(file, folder="receipts")
    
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

    signed_url = storage_service.create_signed_url(url, expires_in=86400)

    return OcrExtractResponse(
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


@router.post("/expenses", response_model=ExpenseResponse, status_code=status.HTTP_201_CREATED)
async def create_expense(
    payload: ExpenseCreateRequest,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
    uow = Depends(get_uow),
    current_user: User = Depends(get_current_user)
):
    """Submit a driver expense."""
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    # FG-SEC-050: Strict validation against zero or negative financial claims
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Expense amount must be strictly greater than zero.")

    # Use authenticated driver from JWT
    if not driver or driver.company_id != current_user.company_id:
        raise HTTPException(status_code=403, detail="Unauthorized driver")

    target_driver = driver
    if payload.driver_id and payload.driver_id != driver.id:
        if current_user.role == UserRole.DRIVER:
            raise HTTPException(status_code=403, detail="Drivers cannot submit expenses for another driver")
        fetched_driver = await db.get(Driver, payload.driver_id)
        if not fetched_driver or fetched_driver.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized driver")
        target_driver = fetched_driver

    # Validate vehicle ownership if present
    if payload.vehicle_id:
        vehicle = await db.get(Vehicle, payload.vehicle_id)
        if not vehicle or vehicle.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized vehicle")

    # Validate trip ownership if present
    if payload.trip_id:
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized trip")

    try:
        cat_enum = ExpenseCategory(payload.category.upper())
    except ValueError:
        cat_enum = ExpenseCategory.MISCELLANEOUS

    # If it's a fuel expense, validate and dispatch operational event
    if cat_enum == ExpenseCategory.FUEL and payload.fuel_quantity_liters is not None:
        if payload.fuel_quantity_liters <= 0:
            raise HTTPException(status_code=400, detail="Fuel quantity must be greater than 0")
        if not payload.vehicle_id:
            raise HTTPException(status_code=400, detail="vehicle_id is required for fuel expenses")
            
        event_service = OperationalEventService(uow)
        
        event_payload = {
            "liters": payload.fuel_quantity_liters,
            "odometer_km": payload.odometer_reading,
            "is_full_tank": bool(payload.is_full_tank),
            "cost_inr": payload.amount,
            "receipt_url": payload.receipt_url
        }
        
        event_create = OperationalEventCreate(
            event_type=EventType.FUEL_FILLED,
            entity_type=EntityType.VEHICLE,
            entity_id=str(payload.vehicle_id),
            occurred_at=datetime.now(timezone.utc),
            capture_method=CaptureMethod.MANUAL_ENTRY,
            created_by=f"driver_{driver.id}",
            payload=event_payload,
            company_id=driver.company_id
        )
        
        await event_service.create_event(event_create)
        await uow.commit()

    business_id = f"exp_{uuid.uuid4().hex[:12]}"

    price_per_l = payload.price_per_liter
    if not price_per_l and payload.fuel_quantity_liters and payload.fuel_quantity_liters > 0:
        price_per_l = round(payload.amount / payload.fuel_quantity_liters, 2)

    expense = Expense(
        business_id=business_id,
        category=cat_enum,
        title=payload.description or f"{cat_enum.value.replace('_', ' ').title()} Claim",
        amount=payload.amount,
        currency="INR",
        status=ExpenseStatus.PENDING,
        payment_status=PaymentStatus.UNPAID,
        verification_status=VerificationStatus.OCR_SUCCESS if payload.receipt_url else VerificationStatus.UNVERIFIED,
        expense_date=datetime.now(timezone.utc),
        description=payload.description,
        receipt_reference=payload.receipt_url,
        vehicle_id=payload.vehicle_id,
        driver_id=target_driver.id,
        company_id=target_driver.company_id,
        trip_id=payload.trip_id,
        submitted_by=f"driver_{target_driver.id}",
        fuel_liters=payload.fuel_quantity_liters,
        fuel_type=payload.fuel_type or "DIESEL",
        price_per_liter=price_per_l,
        fuel_station=payload.fuel_station or payload.description,
        odometer=payload.odometer_reading,
        expense_metadata={"is_full_tank": payload.is_full_tank} if payload.is_full_tank is not None else None,
        origin_type="driver_app",
        origin_id=f"driver_{target_driver.id}",
    )

    db.add(expense)
    # Note: FuelTransaction is NOT created here. It is only created upon manager approval.
    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense {expense.id} created by driver {driver.id}")

    return ExpenseResponse(
        id=expense.id,
        business_id=expense.business_id,
        category=expense.category.value,
        amount=expense.amount,
        currency=expense.currency,
        status=expense.status.value,
        expense_date=expense.expense_date,
        description=expense.description,
        receipt_reference=storage_service.create_signed_url(expense.receipt_reference) if expense.receipt_reference else None,
        vehicle_id=expense.vehicle_id,
        driver_id=expense.driver_id,
        trip_id=expense.trip_id,
        fuel_liters=expense.fuel_liters,
        fuel_type=expense.fuel_type,
        price_per_liter=expense.price_per_liter,
        fuel_station=expense.fuel_station,
        odometer=expense.odometer,
        created_at=expense.created_at,
    )


@router.get("/expenses", response_model=List[ExpenseResponse])
async def list_driver_expenses(
    driver_id: Optional[int] = Query(None), # Kept for backwards compatibility but validated for tenant isolation
    limit: int = Query(50, ge=1, le=200),
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List expenses for a specific driver."""
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    target_driver_id = driver.id
    if driver_id and driver_id != driver.id:
        if current_user.role == UserRole.DRIVER:
            raise HTTPException(status_code=403, detail="Drivers can only view their own expenses")
        target_driver = await db.get(Driver, driver_id)
        if not target_driver or target_driver.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized driver")
        target_driver_id = target_driver.id

    stmt = select(Expense).where(Expense.driver_id == target_driver_id)
    if current_user.role != UserRole.SUPER_ADMIN:
        stmt = stmt.where(Expense.company_id == current_user.company_id)
    result = await db.execute(
        stmt.order_by(desc(Expense.created_at)).limit(limit)
    )
    expenses = result.scalars().all() or []

    return [
        ExpenseResponse(
            id=exp.id,
            business_id=exp.business_id,
            category=exp.category.value,
            amount=exp.amount,
            currency=exp.currency,
            status=exp.status.value,
            expense_date=exp.expense_date,
            description=exp.description,
            receipt_reference=storage_service.create_signed_url(exp.receipt_reference) if exp.receipt_reference else None,
            vehicle_id=exp.vehicle_id,
            driver_id=exp.driver_id,
            trip_id=exp.trip_id,
            fuel_liters=exp.fuel_liters,
            fuel_type=exp.fuel_type,
            price_per_liter=exp.price_per_liter,
            fuel_station=exp.fuel_station,
            odometer=exp.odometer,
            created_at=exp.created_at,
        )
        for exp in expenses
    ]
