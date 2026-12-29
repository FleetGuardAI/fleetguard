"""
FleetGuard — Copilot Receipt Extraction Service

Validates uploaded fuel receipt images (FG-SEC-007), stages them in tenant-scoped
storage, runs an isolated tool-less Vision/OCR extraction into a strict Pydantic schema,
performs tenant-scoped vehicle matching and duplicate detection, and returns a draft
without mutating FuelTransaction or Expense tables.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.llm.openai_provider import OpenAIProvider
from infrastructure.llm.provider import LLMProvider
from models.document import Document, DocumentStorageStatus
from models.expense_domain import Expense, ExpenseCategory
from models.fuel_domain import FuelTransaction
from models.vehicle_domain import Vehicle
from schemas.copilot import ReceiptDraftPayload, ReceiptExtractionResult
from services.file_upload_service import (
    MIME_TO_EXT,
    read_bounded_file,
    storage_service,
    validate_and_sanitize_image,
)

logger = logging.getLogger("fleetguard.services.receipt_extraction")

MAX_RECEIPT_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_RECEIPT_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
MATH_MISMATCH_TOLERANCE_INR = 5.0
NEAR_DUPLICATE_AMOUNT_TOLERANCE_INR = 5.0
NEAR_DUPLICATE_WINDOW_SECONDS = 2 * 3600  # +/- 2 hours


def _normalize_reg(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"[^A-Za-z0-9]", "", str(value)).upper()


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _unwrap_session(db: Any) -> AsyncSession:
    session = getattr(db, "session", None) or getattr(db, "_session", None)
    return session if session is not None else db


async def match_company_vehicle(
    db: Any,
    company_id: int,
    *,
    context_vehicle_id: Optional[str] = None,
    vehicle_identifier: Optional[str] = None,
) -> tuple[Optional[int], Optional[str]]:
    """
    Resolve a vehicle strictly within company_id by numeric ID, normalized plate,
    or unique last-4-character suffix fallback.
    """
    session = _unwrap_session(db)
    vehicles = (
        await session.execute(select(Vehicle).where(Vehicle.company_id == int(company_id)))
    ).scalars().all()
    if not vehicles:
        return None, None

    for candidate in (context_vehicle_id, vehicle_identifier):
        if candidate is None:
            continue
        raw_str = str(candidate).strip()
        if not raw_str:
            continue
        if raw_str.isdigit():
            target_id = int(raw_str)
            for v in vehicles:
                if v.id == target_id:
                    return v.id, v.registration_number
        norm = _normalize_reg(raw_str)
        if not norm:
            continue
        for v in vehicles:
            if _normalize_reg(v.registration_number) == norm:
                return v.id, v.registration_number
        if candidate is vehicle_identifier and len(norm) >= 4:
            suffix = norm[-4:]
            suffix_matches = [
                v for v in vehicles if _normalize_reg(v.registration_number).endswith(suffix)
            ]
            if len(suffix_matches) == 1:
                v = suffix_matches[0]
                return v.id, v.registration_number

    return None, None


async def find_near_duplicate_fuel_transactions(
    db: Any,
    company_id: int,
    *,
    vehicle_id: Optional[int],
    vehicle_reg: Optional[str],
    amount_inr: Optional[float],
    occurred_at: Optional[datetime],
) -> list[str]:
    """
    Detect tenant-scoped near-duplicate FuelTransaction rows for the same vehicle
    with abs(total_cost - amount_inr) <= 5.0 and timestamp within +/-2 hours.
    """
    if vehicle_id is None or amount_inr is None:
        return []

    session = _unwrap_session(db)
    ref_dt = _to_utc(occurred_at or datetime.now(timezone.utc))
    tx_rows = (
        await session.execute(
            select(FuelTransaction).where(
                FuelTransaction.company_id == int(company_id),
                FuelTransaction.vehicle_id == int(vehicle_id),
                FuelTransaction.total_cost.is_not(None),
                FuelTransaction.timestamp >= ref_dt - timedelta(days=1),
                FuelTransaction.timestamp <= ref_dt + timedelta(days=1),
            )
        )
    ).scalars().all()

    warnings: list[str] = []
    for tx in tx_rows:
        if tx.total_cost is None:
            continue
        if abs(float(tx.total_cost) - float(amount_inr)) > NEAR_DUPLICATE_AMOUNT_TOLERANCE_INR:
            continue
        tx_dt = _to_utc(tx.timestamp)
        if abs((tx_dt - ref_dt).total_seconds()) <= NEAR_DUPLICATE_WINDOW_SECONDS:
            label = vehicle_reg or f"Vehicle #{vehicle_id}"
            warnings.append(
                f"Possible duplicate fill: {label} already has ₹{tx.total_cost:,.2f} logged at {tx_dt.strftime('%Y-%m-%d %H:%M UTC')}."
            )
            break
    return warnings


class ReceiptExtractionService:
    """
    Stateless per-request service that extracts structured fuel receipt drafts
    strictly scoped to a single company_id.
    """

    def __init__(
        self,
        db: Any,
        company_id: int,
        llm_provider: Optional[LLMProvider] = None,
        *,
        user_id: Optional[int] = None,
    ):
        self.db = _unwrap_session(db)
        self.company_id = int(company_id)
        self.llm_provider = llm_provider or OpenAIProvider()
        self.user_id = user_id

    async def extract_receipt(
        self,
        *,
        file: UploadFile,
        conversation_id: Optional[str] = None,
        context_vehicle_id: Optional[str] = None,
    ) -> ReceiptDraftPayload:
        """
        Validate image security, stage document, run isolated Vision extraction,
        and match vehicle + detect duplicates within company_id.
        """
        raw_mime = (file.content_type or "").strip().lower()
        if raw_mime == "image/jpg":
            raw_mime = "image/jpeg"
        if raw_mime and raw_mime != "application/octet-stream" and raw_mime not in ALLOWED_RECEIPT_MIMES:
            raise HTTPException(
                status_code=400,
                detail="Unsupported file type. Allowed formats: JPEG, PNG, WEBP.",
            )

        raw_bytes = await read_bounded_file(file, MAX_RECEIPT_BYTES)
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded receipt file is empty.")

        receipt_sha256 = hashlib.sha256(raw_bytes).hexdigest()

        # FG-SEC-007: PIL.Image.verify() + decompression bomb guard + re-encode
        sanitized_bytes, detected_mime = validate_and_sanitize_image(raw_bytes)
        if detected_mime not in ALLOWED_RECEIPT_MIMES:
            raise HTTPException(
                status_code=400,
                detail="Unsupported image format. Allowed formats: JPEG, PNG, WEBP.",
            )
        if raw_mime and raw_mime != "application/octet-stream" and raw_mime != detected_mime:
            raise HTTPException(
                status_code=400,
                detail=f"Content-Type mismatch: header claims '{file.content_type}', actual content is '{detected_mime}'.",
            )

        # Stage receipt image in tenant-scoped storage before LLM call
        object_path = await storage_service.upload_bytes(
            data=sanitized_bytes,
            folder="receipts",
            content_type=detected_mime,
            company_id=self.company_id,
        )
        safe_ext = MIME_TO_EXT.get(detected_mime, ".jpg")
        raw_name = os.path.basename((file.filename or "").strip()) or f"receipt{safe_ext}"
        safe_filename = raw_name[:255]

        doc = Document(
            id=uuid.uuid4(),
            company_id=self.company_id,
            original_filename=safe_filename,
            mime_type=detected_mime,
            storage_path=object_path,
            status=DocumentStorageStatus.STORED,
            category="Fuel Receipt",
            uploaded_by=f"user_{self.user_id}" if self.user_id is not None else None,
            document_metadata={
                "receipt_sha256": receipt_sha256,
                "source": "copilot_receipt_extract",
            },
        )
        self.db.add(doc)
        await self.db.flush()

        preview_url = await storage_service.create_preview_signed_url_async(
            object_path,
            expected_company_id=self.company_id,
        )

        # Isolated, tool-less Vision/OCR extraction
        extraction = await self.llm_provider.extract_structured_from_image(
            sanitized_bytes,
            detected_mime,
            ReceiptExtractionResult,
        )

        warnings = self._build_sanity_warnings(extraction)
        matched_vehicle_id, matched_vehicle_reg = await self._match_vehicle(
            context_vehicle_id=context_vehicle_id,
            vehicle_reg_raw=extraction.vehicle_reg_raw,
        )
        duplicate_warnings = await self._detect_duplicates(
            current_document_id=doc.id,
            receipt_sha256=receipt_sha256,
            matched_vehicle_id=matched_vehicle_id,
            matched_vehicle_reg=matched_vehicle_reg,
            amount_inr=extraction.amount_inr,
            occurred_at=extraction.occurred_at,
        )

        return ReceiptDraftPayload(
            draft_id=str(uuid.uuid4()),
            receipt_document_id=str(doc.id),
            receipt_sha256=receipt_sha256,
            preview_url=preview_url,
            vehicle_reg_raw=extraction.vehicle_reg_raw,
            amount_inr=extraction.amount_inr,
            liters=extraction.liters,
            rate_per_liter=extraction.rate_per_liter,
            occurred_at=extraction.occurred_at,
            pump_name=extraction.pump_name,
            bill_number=extraction.bill_number,
            pump_city=extraction.pump_city,
            pump_lat=extraction.pump_lat,
            pump_lng=extraction.pump_lng,
            odometer_km=extraction.odometer_km,
            low_confidence_fields=list(extraction.low_confidence_fields),
            matched_vehicle_id=matched_vehicle_id,
            matched_vehicle_reg=matched_vehicle_reg,
            warnings=warnings,
            duplicate_warnings=duplicate_warnings,
            status="DRAFT",
            conversation_id=conversation_id,
        )

    @staticmethod
    def _build_sanity_warnings(extraction: ReceiptExtractionResult) -> list[str]:
        warnings: list[str] = []
        if extraction.low_confidence_fields:
            warnings.append(
                f"Low confidence on: {', '.join(extraction.low_confidence_fields)}."
            )
        if (
            extraction.amount_inr is not None
            and extraction.liters is not None
            and extraction.rate_per_liter is not None
        ):
            expected = extraction.liters * extraction.rate_per_liter
            if abs(expected - extraction.amount_inr) > MATH_MISMATCH_TOLERANCE_INR:
                warnings.append(
                    f"Math mismatch: {extraction.liters:.2f} L × ₹{extraction.rate_per_liter:.2f} "
                    f"= ₹{expected:,.2f} vs printed total ₹{extraction.amount_inr:,.2f}."
                )
        return warnings

    async def _match_vehicle(
        self,
        *,
        context_vehicle_id: Optional[str],
        vehicle_reg_raw: Optional[str],
    ) -> tuple[Optional[int], Optional[str]]:
        return await match_company_vehicle(
            self.db,
            self.company_id,
            context_vehicle_id=context_vehicle_id,
            vehicle_identifier=vehicle_reg_raw,
        )

    async def _detect_duplicates(
        self,
        *,
        current_document_id: uuid.UUID,
        receipt_sha256: str,
        matched_vehicle_id: Optional[int],
        matched_vehicle_reg: Optional[str],
        amount_inr: Optional[float],
        occurred_at: Optional[datetime],
    ) -> list[str]:
        dup_warnings: list[str] = []

        # 1. Exact SHA-256 check across logged fuel expenses in company_id
        logged_expenses = (
            await self.db.execute(
                select(Expense).where(
                    Expense.company_id == self.company_id,
                    Expense.category == ExpenseCategory.FUEL,
                )
            )
        ).scalars().all()
        matched_sha_expense = next(
            (
                exp
                for exp in logged_expenses
                if isinstance(exp.expense_metadata, dict)
                and exp.expense_metadata.get("receipt_sha256") == receipt_sha256
            ),
            None,
        )
        if matched_sha_expense is not None:
            dup_warnings.append(
                f"Duplicate receipt file: identical receipt hash already logged on {matched_sha_expense.business_id}."
            )
        else:
            prior_docs = (
                await self.db.execute(
                    select(Document).where(
                        Document.company_id == self.company_id,
                        Document.id != current_document_id,
                    )
                )
            ).scalars().all()
            prior_doc_match = next(
                (
                    d
                    for d in prior_docs
                    if isinstance(d.document_metadata, dict)
                    and d.document_metadata.get("receipt_sha256") == receipt_sha256
                ),
                None,
            )
            if prior_doc_match is not None:
                dup_warnings.append(
                    f"Duplicate receipt file: identical image was previously staged ({prior_doc_match.original_filename})."
                )

        # 2. Near-duplicate FuelTransaction check (same vehicle, +/- ₹5, +/- 2 hours)
        dup_warnings.extend(
            await find_near_duplicate_fuel_transactions(
                self.db,
                self.company_id,
                vehicle_id=matched_vehicle_id,
                vehicle_reg=matched_vehicle_reg,
                amount_inr=amount_inr,
                occurred_at=occurred_at,
            )
        )

        return dup_warnings


class OdometerOcrExtractionSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    odometer_km: Optional[int] = Field(None, ge=0, le=9999999)
    raw_text: Optional[str] = Field(None, max_length=255)
    confidence: str = "UNREADABLE"


@dataclass(frozen=True)
class OdometerOcrResult:
    odometer_km: Optional[int]
    raw_text: Optional[str]
    confidence: str
    status: str = "UNREADABLE"


def _parse_total_km_digits(raw_text: Optional[str]) -> Optional[int]:
    """Extract a 4-7 digit cumulative odometer integer while ignoring trip-meter decimals."""
    if not raw_text:
        return None
    cleaned = re.sub(r"\b\d+[.,]\d+\b", " ", str(raw_text))
    cleaned_no_commas = re.sub(r"(?<=\d),(?=\d)", "", cleaned)
    matches = re.findall(r"\b\d{4,7}\b", cleaned_no_commas)
    if not matches:
        return None
    try:
        val = int(matches[0])
        return val if val >= 100 else None
    except ValueError:
        return None


async def extract_odometer_km(
    image_bytes: bytes,
    *,
    llm_provider: Optional[LLMProvider] = None,
) -> OdometerOcrResult:
    """
    Run isolated Vision OCR against a dashboard odometer photo using the existing
    LLM provider. Never raises on blurry images or transient provider failures;
    returns `status="UNREADABLE"` cleanly so drivers are never blocked.
    """
    if not image_bytes:
        return OdometerOcrResult(
            odometer_km=None,
            raw_text=None,
            confidence="UNREADABLE",
            status="UNREADABLE",
        )

    try:
        sanitized_bytes, detected_mime = validate_and_sanitize_image(image_bytes)
        if detected_mime not in ALLOWED_RECEIPT_MIMES:
            return OdometerOcrResult(
                odometer_km=None,
                raw_text=None,
                confidence="UNREADABLE",
                status="UNREADABLE",
            )
    except Exception as exc:
        logger.debug("Odometer image sanitization fallback: %s", exc)
        return OdometerOcrResult(
            odometer_km=None,
            raw_text=None,
            confidence="UNREADABLE",
            status="UNREADABLE",
        )

    provider = llm_provider or OpenAIProvider()
    try:
        extracted = await provider.extract_structured_from_image(
            sanitized_bytes,
            detected_mime,
            OdometerOcrExtractionSchema,
        )
        raw_text = getattr(extracted, "raw_text", None)
        odo_km = getattr(extracted, "odometer_km", None)
        conf_raw = str(getattr(extracted, "confidence", "") or "").strip().upper()

        if odo_km is not None:
            odo_int = int(odo_km)
            if 0 <= odo_int <= 9_999_999:
                conf = (
                    conf_raw
                    if conf_raw in ("HIGH", "MEDIUM", "LOW")
                    else "MEDIUM"
                )
                return OdometerOcrResult(
                    odometer_km=odo_int,
                    raw_text=raw_text or str(odo_int),
                    confidence=conf,
                    status="READ",
                )

        parsed_fallback = _parse_total_km_digits(raw_text)
        if parsed_fallback is not None:
            return OdometerOcrResult(
                odometer_km=parsed_fallback,
                raw_text=raw_text,
                confidence="LOW",
                status="READ",
            )

        return OdometerOcrResult(
            odometer_km=None,
            raw_text=raw_text,
            confidence="UNREADABLE",
            status="UNREADABLE",
        )
    except Exception as exc:
        logger.warning("Odometer OCR failed cleanly (falling back to UNREADABLE): %s", exc)
        return OdometerOcrResult(
            odometer_km=None,
            raw_text=None,
            confidence="UNREADABLE",
            status="UNREADABLE",
        )
