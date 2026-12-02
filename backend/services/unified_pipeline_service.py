"""
FleetGuard — Unified Document Pipeline Service

Handles the complete lifecycle of document ingestion:
1. Upload file and permanent storage
2. Create Document DB record
3. Trigger OCR via Google Document AI
4. Save Evidence and OperationalEvent
5. Extract expiry dates and structured fields
"""

import logging
from datetime import datetime, timezone
from dateutil import parser
from typing import Optional, Dict, Any, Tuple
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from models.document import DocumentStorageStatus
from services.document_service import DocumentService
from infrastructure.ocr.provider import get_ocr_provider
from models.operational_event import OperationalEvent, EventType, EntityType, CaptureMethod
from models.evidence import Evidence, EvidenceType, EvidenceStatus
from models.driver_domain import Driver
from models.vehicle_domain import Vehicle

logger = logging.getLogger("fleetguard.unified_pipeline")


class UnifiedPipelineService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.document_service = DocumentService(db)

    async def process_document(
        self,
        file: UploadFile,
        document_type: str,
        entity_type: EntityType,
        entity_id: str,
        uploaded_by: str,
        company_id: Optional[int] = None,
        category: Optional[str] = None,
        expiry_date: Optional[str] = None,
        is_non_expiring: bool = False,
        non_expiring_justification: Optional[str] = None,
        document_number: Optional[str] = None,
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        """
        Process a document upload through the unified pipeline.
        Returns the stored URL and extracted fields (if OCR succeeded).
        """
        # Read file bytes once upfront (bounded against memory exhaustion) so both upload
        # and OCR can use them without re-reading an exhausted UploadFile stream.
        from services.file_upload_service import read_bounded_file, MAX_FILE_SIZE_BYTES
        file_content = await read_bounded_file(file, MAX_FILE_SIZE_BYTES)
        file_content_type = file.content_type or "image/jpeg"
        await file.seek(0)

        # Step 1 & 2: Upload and Create Document Record
        try:
            doc_response = await self.document_service.upload_document(
                file=file,
                uploaded_by=uploaded_by,
                company_id=company_id,
                target_id=entity_id,
                target_type=entity_type.value,
                category=category or document_type,
                expiry_date=expiry_date,
                is_non_expiring=is_non_expiring,
                non_expiring_justification=non_expiring_justification,
                non_expiring_authorized_by=uploaded_by if is_non_expiring else None,
                document_number=document_number,
            )
            # Use raw_storage_path (the actual Supabase object path) not the signed URL
            url = doc_response.raw_storage_path or doc_response.storage_path
            doc_id = doc_response.id
        except Exception as e:
            logger.error(f"Failed to upload document: {e}")
            raise RuntimeError(f"Document upload failed: {e}")

        # Step 3: Trigger OCR using pre-read bytes (stream already exhausted after upload)
        provider = get_ocr_provider()
        
        extracted_fields = None
        ocr_failed = False
        ocr_error = None
        ocr_result = None

        if document_type in ("signature", "pod_photo"):
            # Visual POD documents (signature, photo) do not require OCR extraction
            await self.document_service.update_document_status(doc_id, DocumentStorageStatus.AVAILABLE, company_id)
        else:
            try:
                ocr_result = await provider.extract_text(
                    file_data=file_content,
                    mime_type=file_content_type,
                    document_type=document_type
                )
                extracted_fields = ocr_result.extracted_fields
            except Exception as e:
                logger.error(f"OCR processing failed for {url}: {e}")
                ocr_failed = True
                ocr_error = str(e)
                # DO NOT fail the upload. Mark Document as FAILED OCR but keep it.
                await self.document_service.update_document_status(doc_id, DocumentStorageStatus.FAILED, company_id)

        # Step 4: Save Evidence and OperationalEvent
        event = OperationalEvent(
            event_type=EventType.DOCUMENT_UPLOADED,
            entity_type=entity_type,
            entity_id=entity_id,
            occurred_at=datetime.now(timezone.utc),
            capture_method=CaptureMethod.SYSTEM_GENERATED,
            created_by=uploaded_by,
            payload={"url": url, "filename": file.filename, "document_type": document_type, "document_id": str(doc_id)},
            company_id=company_id
        )
        self.db.add(event)
        await self.db.flush()

        if ocr_result and not ocr_failed:
            evidence = Evidence(
                event_id=event.id,
                evidence_type=EvidenceType.OCR_EXTRACTION,
                source=ocr_result.provider_name,
                status=EvidenceStatus.COMPLETED,
                summary=f"Extracted {len(extracted_fields)} fields",
                details=ocr_result.text[:500] if ocr_result.text else None,
                raw_data={
                    "extracted_fields": extracted_fields,
                    "confidence": ocr_result.confidence,
                    "processing_time_ms": ocr_result.processing_time_ms,
                    "provider_request_id": ocr_result.provider_request_id,
                    "metadata": ocr_result.metadata
                }
            )
            self.db.add(evidence)
            
            # Update Document status to AVAILABLE since OCR succeeded
            await self.document_service.update_document_status(doc_id, DocumentStorageStatus.AVAILABLE, company_id)

        await self.db.commit()

        # Step 5: Extract Expiry Data and update models
        if extracted_fields:
            await self._update_entity_expiry(entity_type, entity_id, document_type, extracted_fields, doc_id=doc_id)

        return url, extracted_fields

    async def _update_entity_expiry(
        self,
        entity_type: EntityType,
        entity_id: str,
        document_type: str,
        fields: Dict[str, Any],
        doc_id: Optional[Any] = None,
    ):
        """Update Expiry dates on Document and domain models based on OCR extraction."""
        expiry_str = (
            fields.get("DateOfExpiration")
            or fields.get("ExpiryDate")
            or fields.get("valid_until")
            or fields.get("expiry_date")
        )
        parsed_expiry = None
        if expiry_str:
            try:
                parsed_expiry = parser.parse(str(expiry_str)).date()
            except Exception as e:
                logger.warning(f"Could not parse expiry date '{expiry_str}': {e}")

        if doc_id:
            from models.document import Document
            doc_obj = await self.db.get(Document, doc_id)
            if doc_obj:
                if parsed_expiry and not doc_obj.expiry_date:
                    doc_obj.expiry_date = parsed_expiry.isoformat()
                merged_meta = dict(doc_obj.document_metadata or {})
                merged_meta["ocr_fields"] = fields
                doc_obj.document_metadata = merged_meta
                self.db.add(doc_obj)
                await self.db.commit()

        if not parsed_expiry:
            return
        expiry_date = parsed_expiry

        if entity_type == EntityType.DRIVER:
            if document_type in ["driving_license", "license_front", "license"]:
                from sqlalchemy import select
                result = await self.db.execute(select(Driver).where(Driver.id == int(entity_id)))
                driver = result.scalar_one_or_none()
                if driver:
                    driver.license_valid_until = expiry_date
                    await self.db.commit()

        elif entity_type == EntityType.VEHICLE:
            from sqlalchemy import select
            try:
                vid = int(entity_id)
                result = await self.db.execute(select(Vehicle).where(Vehicle.id == vid))
                vehicle = result.scalar_one_or_none()
                if vehicle:
                    if document_type == "insurance":
                        vehicle.insurance_expiry = expiry_date
                    elif document_type == "puc":
                        vehicle.puc_expiry = expiry_date
                    elif document_type == "fitness_certificate":
                        vehicle.fitness_expiry = expiry_date
                    elif document_type == "permit":
                        vehicle.permit_expiry = expiry_date
                    await self.db.commit()
            except ValueError:
                logger.warning(f"Invalid vehicle ID format: {entity_id}")
