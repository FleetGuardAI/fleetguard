"""Centralize trip documents, add PDF/versioning metadata, and safely reclassify legacy POD documents.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-18 14:00:00.000000

"""

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

logger = logging.getLogger("alembic.runtime.migration")

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TRIP_ONLY_CATS = {
    "LR", "LORRY_RECEIPT", "LR_PDF", "DISPATCH_CHALLAN", "DELIVERY_CHALLAN",
    "CHALLAN", "DRIVER_TRIP_SHEET", "TRIP_SHEET", "FREIGHT_INVOICE",
    "TAX_INVOICE", "INVOICE", "RECEIPT", "EXPENSE_REPORT", "TRIP_SELFIE",
    "DRIVER_SIGNATURE", "SIGNATURE", "RECEIVER_SIGNATURE", "CUSTOMER_SIGNATURE",
    "POD", "POD_CERTIFICATE", "POD_PDF", "PROOF_OF_DELIVERY", "POD_PHOTO",
    "DELIVERY_PHOTO", "DELIVERY_PHOTOS", "LOADING_PHOTO", "LOADING_PHOTOS",
    "UNLOADING_PHOTO", "LOADING_REPORT", "LOADING_UNLOADING_REPORT",
    "TRIP_SUMMARY", "EWAY_BILL", "E_WAY_BILL", "TRIP_VEHICLE_ATTACHMENT",
    "VEHICLE_ATTACHMENT", "TRIP_COMPLIANCE", "TRIP_DOCUMENT",
}


def _norm_cat(cat: Union[str, None]) -> str:
    if not cat:
        return ""
    c = str(cat).strip().upper()
    for ch in ("-", " ", "/", "&"):
        c = c.replace(ch, "_")
    while "__" in c:
        c = c.replace("__", "_")
    return c.strip("_")


def _trip_group_for_cat(cat: Union[str, None]) -> str:
    c = _norm_cat(cat)
    if c in ("LR", "LORRY_RECEIPT", "LR_PDF", "DISPATCH_CHALLAN", "DELIVERY_CHALLAN", "CHALLAN", "DRIVER_TRIP_SHEET", "TRIP_SHEET"):
        return "DISPATCH"
    if c in ("FREIGHT_INVOICE", "TAX_INVOICE", "INVOICE", "RECEIPT", "EXPENSE_REPORT"):
        return "FINANCIAL"
    if c in ("TRIP_SELFIE", "DRIVER_SIGNATURE"):
        return "DRIVER"
    if c in ("LOADING_PHOTO", "LOADING_PHOTOS", "UNLOADING_PHOTO", "LOADING_REPORT", "LOADING_UNLOADING_REPORT"):
        return "LOADING"
    if c in ("POD", "POD_CERTIFICATE", "POD_PDF", "PROOF_OF_DELIVERY", "SIGNATURE", "RECEIVER_SIGNATURE", "CUSTOMER_SIGNATURE", "POD_PHOTO", "DELIVERY_PHOTO", "DELIVERY_PHOTOS", "TRIP_SUMMARY"):
        return "DELIVERY"
    return "COMPLIANCE"


def _add_col_if_missing(table_name: str, existing_cols: set[str], column: sa.Column) -> None:
    if column.name not in existing_cols:
        op.add_column(table_name, column)


def _create_idx_if_missing(table_name: str, existing_idxs: set[str], idx_name: str, cols: list[str], unique: bool = False) -> None:
    if idx_name not in existing_idxs:
        op.create_index(idx_name, table_name, cols, unique=unique)


def _pg_col_is_tz_aware(bind: Any, table_name: str, column_name: str, default: bool = True) -> bool:
    """Inspect PostgreSQL information_schema to check whether a timestamp column is tz-aware."""
    if bind.dialect.name != "postgresql":
        return default
    row = bind.execute(
        sa.text(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = :table_name
              AND column_name = :column_name
            LIMIT 1
            """
        ),
        {"table_name": table_name, "column_name": column_name},
    ).fetchone()
    if not row or not row[0]:
        return default
    dt_str = str(row[0]).lower()
    return "with time zone" in dt_str or dt_str == "timestamptz"


def _normalize_dt(value: Any, tz_aware: bool, *, parse_strings: bool = False) -> Any:
    """Normalize a datetime value to match target PostgreSQL timestamp tz-awareness for asyncpg."""
    if value is None:
        return None
    if parse_strings and isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    if not isinstance(value, datetime):
        return value
    if tz_aware:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    # 1. Add lr_number on trips
    if "trips" in tables:
        trip_cols = {c["name"] for c in inspector.get_columns("trips")}
        trip_idxs = {i["name"] for i in inspector.get_indexes("trips")}
        _add_col_if_missing("trips", trip_cols, sa.Column("lr_number", sa.String(length=80), nullable=True))
        _create_idx_if_missing("trips", trip_idxs, op.f("ix_trips_lr_number"), ["lr_number"], unique=True)

    # 2. Add centralized trip/driver/vehicle FKs, versioning & audit fields on documents
    if "documents" not in tables:
        return

    doc_cols = {c["name"] for c in inspector.get_columns("documents")}
    doc_idxs = {i["name"] for i in inspector.get_indexes("documents")}
    is_sqlite = bind.dialect.name == "sqlite"

    new_doc_columns = [
        sa.Column("trip_id", sa.Integer(), nullable=True) if is_sqlite else sa.Column("trip_id", sa.Integer(), sa.ForeignKey("trips.id", ondelete="SET NULL"), nullable=True),
        sa.Column("driver_id", sa.Integer(), nullable=True) if is_sqlite else sa.Column("driver_id", sa.Integer(), sa.ForeignKey("drivers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("vehicle_id", sa.Integer(), nullable=True) if is_sqlite else sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True),
        sa.Column("document_group", sa.String(length=50), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=True),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("is_current", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_generated", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("needs_manual_review", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("verification_code", sa.String(length=64), nullable=True),
        sa.Column("document_status", sa.String(length=50), nullable=True),
    ]
    for col in new_doc_columns:
        _add_col_if_missing("documents", doc_cols, col)

    _create_idx_if_missing("documents", doc_idxs, op.f("ix_documents_trip_id"), ["trip_id"])
    _create_idx_if_missing("documents", doc_idxs, op.f("ix_documents_driver_id"), ["driver_id"])
    _create_idx_if_missing("documents", doc_idxs, op.f("ix_documents_vehicle_id"), ["vehicle_id"])
    _create_idx_if_missing("documents", doc_idxs, op.f("ix_documents_document_group"), ["document_group"])
    _create_idx_if_missing("documents", doc_idxs, op.f("ix_documents_is_current"), ["is_current"])
    _create_idx_if_missing("documents", doc_idxs, op.f("ix_documents_needs_manual_review"), ["needs_manual_review"])
    _create_idx_if_missing("documents", doc_idxs, op.f("ix_documents_verification_code"), ["verification_code"])
    _create_idx_if_missing(
        "documents",
        doc_idxs,
        "ix_documents_company_trip_current",
        ["company_id", "trip_id", "is_current"],
    )
    _create_idx_if_missing(
        "documents",
        doc_idxs,
        "ix_documents_company_target_current",
        ["company_id", "target_type", "target_id", "is_current"],
    )

    # 3. Safe metadata backfill & legacy reclassification
    def _extract_obj_path(val: Union[str, None]) -> str:
        if not val:
            return ""
        raw = str(val).strip()
        if "://" not in raw:
            return raw
        base = raw.split("?", 1)[0]
        if "/object/sign/" in base:
            after = base.split("/object/sign/", 1)[1].lstrip("/")
            parts = after.split("/", 1)
            # Handle both /object/sign/<bucket>/<path> and mock /object/sign/<path>
            if len(parts) == 2 and parts[0] not in ("pod", "documents", "general") and not parts[0].startswith("company_"):
                return parts[1]
            return after
        return raw

    docs_table = sa.table(
        "documents",
        sa.column("id", sa.String if is_sqlite else sa.Uuid(as_uuid=True)),
        sa.column("company_id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("category", sa.String),
        sa.column("target_type", sa.String),
        sa.column("target_id", sa.String),
        sa.column("storage_path", sa.String),
        sa.column("uploaded_by", sa.String),
        sa.column("is_non_expiring", sa.Boolean),
        sa.column("non_expiring_justification", sa.Text),
        sa.column("version", sa.Integer),
        sa.column("document_metadata", sa.JSON),
        sa.column("trip_id", sa.Integer),
        sa.column("driver_id", sa.Integer),
        sa.column("vehicle_id", sa.Integer),
        sa.column("document_group", sa.String),
        sa.column("is_generated", sa.Boolean),
        sa.column("needs_manual_review", sa.Boolean),
        sa.column("document_status", sa.String),
        sa.column("is_current", sa.Boolean),
    )

    valid_trip_ids = set()
    if "trips" in tables:
        valid_trip_ids = {r[0] for r in bind.execute(sa.text("SELECT id FROM trips")).fetchall()}
    valid_driver_ids = set()
    if "drivers" in tables:
        valid_driver_ids = {r[0] for r in bind.execute(sa.text("SELECT id FROM drivers")).fetchall()}
    valid_vehicle_ids = set()
    if "vehicles" in tables:
        valid_vehicle_ids = {r[0] for r in bind.execute(sa.text("SELECT id FROM vehicles")).fetchall()}

    # Load ProofOfDelivery lookup by storage_path / (company_id, driver_id)
    pods_by_path: dict[str, list[tuple[int, int, int]]] = {}
    if "proof_of_delivery" in tables:
        pod_rows = bind.execute(
            sa.text("SELECT id, trip_id, driver_id, company_id, signature_url, invoice_url, photos FROM proof_of_delivery")
        ).fetchall()
        for pod_row in pod_rows:
            _pod_id, pod_trip_id, pod_driver_id, pod_company_id, sig_url, inv_url, photos_raw = pod_row
            candidate_paths = []
            if sig_url:
                candidate_paths.append(_extract_obj_path(sig_url))
            if inv_url:
                candidate_paths.append(_extract_obj_path(inv_url))
            if photos_raw:
                parsed_photos = photos_raw
                if isinstance(photos_raw, str):
                    try:
                        parsed_photos = json.loads(photos_raw)
                    except Exception:
                        parsed_photos = []
                if isinstance(parsed_photos, list):
                    for p in parsed_photos:
                        if p:
                            candidate_paths.append(_extract_obj_path(p))
            for cp in candidate_paths:
                pods_by_path.setdefault(cp, []).append((pod_trip_id, pod_driver_id, pod_company_id))

    all_docs = bind.execute(
        sa.select(
            docs_table.c.id,
            docs_table.c.company_id,
            docs_table.c.category,
            docs_table.c.target_type,
            docs_table.c.target_id,
            docs_table.c.storage_path,
            docs_table.c.uploaded_by,
            docs_table.c.document_metadata,
            docs_table.c.trip_id,
            docs_table.c.driver_id,
            docs_table.c.vehicle_id,
        )
    ).fetchall()

    reclassified_count = 0
    manual_review_count = 0
    linked_fk_count = 0
    existing_trip_paths: set[tuple[int, str]] = set()

    for row in all_docs:
        doc_id, comp_id, cat, ttype, tid, spath, uploaded_by, meta, cur_trip_id, cur_drv_id, cur_veh_id = row
        norm_ttype = (ttype or "").strip().upper()
        norm_cat = _norm_cat(cat)
        meta_dict = dict(meta) if isinstance(meta, dict) else {}

        updates = {}
        # Fill normalized FK from explicit target_id where unambiguous
        tid_int = int(tid) if (tid and str(tid).isdigit()) else None

        if norm_ttype == "TRIP" and tid_int and tid_int in valid_trip_ids:
            if cur_trip_id != tid_int:
                updates["trip_id"] = tid_int
                linked_fk_count += 1
            updates.setdefault("document_group", _trip_group_for_cat(norm_cat))
            if spath:
                existing_trip_paths.add((tid_int, str(spath).strip()))

        elif norm_ttype == "DRIVER" and norm_cat in _TRIP_ONLY_CATS:
            # Legacy misclassified POD/signature/invoice/receipt uploaded under DRIVER!
            drv_id = tid_int if (tid_int and tid_int in valid_driver_ids) else None
            if drv_id is None and uploaded_by and str(uploaded_by).startswith("driver_"):
                suffix = str(uploaded_by).split("driver_", 1)[1]
                if suffix.isdigit() and int(suffix) in valid_driver_ids:
                    drv_id = int(suffix)

            if drv_id and cur_drv_id is None:
                updates["driver_id"] = drv_id

            # Attempt exact recovery via ProofOfDelivery storage_path match inside the same company
            path_key = _extract_obj_path(spath)
            matches = [
                m for m in pods_by_path.get(path_key, [])
                if (comp_id is None or m[2] == comp_id) and (drv_id is None or m[1] == drv_id)
            ]
            # Deduplicate by trip_id
            unique_trips = {m[0] for m in matches if m[0] in valid_trip_ids}

            if len(unique_trips) == 1:
                matched_trip_id = next(iter(unique_trips))
                updates["trip_id"] = matched_trip_id
                updates["target_type"] = "TRIP"
                updates["target_id"] = str(matched_trip_id)
                updates["document_group"] = _trip_group_for_cat(norm_cat)
                updates["document_status"] = "UPLOADED"
                updates["needs_manual_review"] = False
                meta_dict["migrated_from_target_type"] = "DRIVER"
                meta_dict["migrated_at"] = datetime.now(timezone.utc).isoformat()
                updates["document_metadata"] = meta_dict
                existing_trip_paths.add((matched_trip_id, path_key))
                reclassified_count += 1
            else:
                # Never assign to an arbitrary trip — flag for manual review and remove from permanent Driver display
                updates["document_group"] = _trip_group_for_cat(norm_cat)
                updates["document_status"] = "NEEDS_REVIEW"
                updates["needs_manual_review"] = True
                meta_dict["migration_note"] = "Legacy trip-type document previously tagged DRIVER without unambiguous POD match; flagged for manual trip assignment."
                updates["document_metadata"] = meta_dict
                manual_review_count += 1

        else:
            if norm_ttype == "DRIVER" and tid_int and tid_int in valid_driver_ids and cur_drv_id != tid_int:
                updates["driver_id"] = tid_int
                updates["document_group"] = "IDENTITY" if norm_cat in ("AADHAAR", "AADHAAR_CARD", "AADHAAR_FRONT", "AADHAAR_BACK", "PAN", "PAN_CARD", "PASSPORT", "VOTER_ID", "DRIVING_LICENSE", "LICENSE_FRONT", "LICENSE_BACK") else "ONBOARDING"
                linked_fk_count += 1
            elif norm_ttype == "VEHICLE" and tid_int and tid_int in valid_vehicle_ids and cur_veh_id != tid_int:
                updates["vehicle_id"] = tid_int
                if "INSURANCE" in norm_cat:
                    updates["document_group"] = "INSURANCE"
                elif "PERMIT" in norm_cat:
                    updates["document_group"] = "PERMITS"
                else:
                    updates["document_group"] = "REGISTRATION"
                linked_fk_count += 1

        if updates:
            bind.execute(
                docs_table.update().where(docs_table.c.id == doc_id).values(**updates)
            )

    # 4. Backfill missing Document records from existing TripStartSelfie & ProofOfDelivery rows (preserving storage paths!)
    now_utc = datetime.now(timezone.utc)
    created_at_tz = _pg_col_is_tz_aware(bind, "documents", "created_at", default=True)
    updated_at_tz = _pg_col_is_tz_aware(bind, "documents", "updated_at", default=True)
    selfie_linked = 0
    pod_linked = 0

    if "trip_start_selfies" in tables:
        selfies = bind.execute(
            sa.text("SELECT id, trip_id, driver_id, vehicle_id, company_id, selfie_url, captured_at FROM trip_start_selfies")
        ).fetchall()
        for s_id, s_trip_id, s_driver_id, s_vehicle_id, s_comp_id, s_url, s_cap in selfies:
            if not s_url or s_trip_id not in valid_trip_ids:
                continue
            clean_url = _extract_obj_path(s_url)
            key = (s_trip_id, clean_url)
            if key in existing_trip_paths:
                continue
            safe_drv_id = s_driver_id if s_driver_id in valid_driver_ids else None
            safe_veh_id = s_vehicle_id if s_vehicle_id in valid_vehicle_ids else None
            ts_val = s_cap or now_utc
            bind.execute(
                sa.text(
                    """
                    INSERT INTO documents (
                        id, original_filename, mime_type, storage_path, status, verification_status,
                        uploaded_by, company_id, name, category, is_non_expiring, non_expiring_justification,
                        version, target_id, target_type, trip_id, driver_id, vehicle_id, document_group,
                        is_current, is_generated, needs_manual_review, document_status, created_at, updated_at
                    ) VALUES (
                        :id, :original_filename, :mime_type, :storage_path, 'AVAILABLE', 'APPROVED',
                        :uploaded_by, :company_id, :name, 'TRIP_SELFIE', :is_non_expiring, :justif,
                        1, :target_id, 'TRIP', :trip_id, :driver_id, :vehicle_id, 'DRIVER',
                        :is_current, :is_generated, :needs_review, 'CAPTURED', :created_at, :updated_at
                    )
                    """
                ),
                {
                    "id": uuid.uuid4().hex if bind.dialect.name == "sqlite" else str(uuid.uuid4()),
                    "original_filename": f"trip_{s_trip_id}_start_selfie.jpg",
                    "mime_type": "image/jpeg",
                    "storage_path": clean_url,
                    "uploaded_by": f"driver_{safe_drv_id}" if safe_drv_id else "system",
                    "company_id": s_comp_id,
                    "name": f"Trip Start Verification Selfie (#{s_id})"[:255],
                    "is_non_expiring": True,
                    "justif": "Trip verification artifact captured at trip start",
                    "target_id": str(s_trip_id),
                    "trip_id": s_trip_id,
                    "driver_id": safe_drv_id,
                    "vehicle_id": safe_veh_id,
                    "is_current": True,
                    "is_generated": False,
                    "needs_review": False,
                    "created_at": _normalize_dt(ts_val, created_at_tz, parse_strings=not is_sqlite),
                    "updated_at": _normalize_dt(ts_val, updated_at_tz, parse_strings=not is_sqlite),
                },
            )
            existing_trip_paths.add(key)
            selfie_linked += 1

    if "proof_of_delivery" in tables:
        pods = bind.execute(
            sa.text("SELECT id, trip_id, driver_id, company_id, signature_url, invoice_url, photos, receiver_name, created_at FROM proof_of_delivery")
        ).fetchall()
        for pod_id, p_trip_id, p_driver_id, p_comp_id, sig_url, inv_url, photos_raw, recv_name, p_created in pods:
            if p_trip_id not in valid_trip_ids:
                continue
            entries: list[tuple[str, str, str, str, str]] = []
            if sig_url:
                entries.append((_extract_obj_path(sig_url), "RECEIVER_SIGNATURE", "DELIVERY", f"Receiver Signature ({recv_name or 'POD'})", "image/png"))
            if inv_url:
                clean_inv = _extract_obj_path(inv_url)
                mime = "application/pdf" if clean_inv.lower().endswith(".pdf") else "image/jpeg"
                entries.append((clean_inv, "INVOICE", "FINANCIAL", "Delivery Invoice / Challan", mime))
            if photos_raw:
                parsed_photos = photos_raw
                if isinstance(photos_raw, str):
                    try:
                        parsed_photos = json.loads(photos_raw)
                    except Exception:
                        parsed_photos = []
                if isinstance(parsed_photos, list):
                    for idx, p_url in enumerate(parsed_photos, start=1):
                        if p_url:
                            entries.append((_extract_obj_path(p_url), "DELIVERY_PHOTO", "DELIVERY", f"Delivery Photo #{idx}", "image/jpeg"))

            for path_val, cat_val, grp_val, disp_name, mime_val in entries:
                if not path_val:
                    continue
                key = (p_trip_id, path_val)
                if key in existing_trip_paths:
                    continue
                ext = ".pdf" if mime_val == "application/pdf" else (".png" if mime_val == "image/png" else ".jpg")
                safe_pod_drv_id = p_driver_id if p_driver_id in valid_driver_ids else None
                pod_ts_val = p_created or now_utc
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO documents (
                            id, original_filename, mime_type, storage_path, status, verification_status,
                            uploaded_by, company_id, name, category, is_non_expiring, non_expiring_justification,
                            version, target_id, target_type, trip_id, driver_id, document_group,
                            is_current, is_generated, needs_manual_review, document_status, created_at, updated_at
                        ) VALUES (
                            :id, :original_filename, :mime_type, :storage_path, 'AVAILABLE', 'APPROVED',
                            :uploaded_by, :company_id, :name, :category, :is_non_expiring, :justif,
                            1, :target_id, 'TRIP', :trip_id, :driver_id, :document_group,
                            :is_current, :is_generated, :needs_review, 'UPLOADED', :created_at, :updated_at
                        )
                        """
                    ),
                    {
                        "id": uuid.uuid4().hex if bind.dialect.name == "sqlite" else str(uuid.uuid4()),
                        "original_filename": f"pod_{pod_id}_{cat_val.lower()}{ext}"[:255],
                        "mime_type": mime_val,
                        "storage_path": path_val,
                        "uploaded_by": f"driver_{safe_pod_drv_id}" if safe_pod_drv_id else "system",
                        "company_id": p_comp_id,
                        "name": disp_name[:255],
                        "category": cat_val,
                        "is_non_expiring": True,
                        "justif": "POD delivery artifact migrated to trip documents",
                        "target_id": str(p_trip_id),
                        "trip_id": p_trip_id,
                        "driver_id": safe_pod_drv_id,
                        "document_group": grp_val,
                        "is_current": True,
                        "is_generated": False,
                        "needs_review": False,
                        "created_at": _normalize_dt(pod_ts_val, created_at_tz, parse_strings=not is_sqlite),
                        "updated_at": _normalize_dt(pod_ts_val, updated_at_tz, parse_strings=not is_sqlite),
                    },
                )
                existing_trip_paths.add(key)
                pod_linked += 1

    logger.info(
        "[MIGRATION d4e5f6a7b8c9] reclassified=%d manual_review=%d linked_fks=%d selfies_linked=%d pod_items_linked=%d",
        reclassified_count,
        manual_review_count,
        linked_fk_count,
        selfie_linked,
        pod_linked,
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "documents" in tables:
        doc_idxs = {i["name"] for i in inspector.get_indexes("documents")}
        doc_cols = {c["name"] for c in inspector.get_columns("documents")}
        for idx_name in (
            "ix_documents_company_target_current",
            "ix_documents_company_trip_current",
            op.f("ix_documents_verification_code"),
            op.f("ix_documents_needs_manual_review"),
            op.f("ix_documents_is_current"),
            op.f("ix_documents_document_group"),
            op.f("ix_documents_vehicle_id"),
            op.f("ix_documents_driver_id"),
            op.f("ix_documents_trip_id"),
        ):
            if idx_name in doc_idxs:
                op.drop_index(idx_name, table_name="documents")
        for col_name in (
            "document_status",
            "verification_code",
            "needs_manual_review",
            "is_generated",
            "superseded_at",
            "is_current",
            "checksum_sha256",
            "file_size",
            "document_group",
            "vehicle_id",
            "driver_id",
            "trip_id",
        ):
            if col_name in doc_cols:
                op.drop_column("documents", col_name)

    if "trips" in tables:
        trip_idxs = {i["name"] for i in inspector.get_indexes("trips")}
        trip_cols = {c["name"] for c in inspector.get_columns("trips")}
        if op.f("ix_trips_lr_number") in trip_idxs:
            op.drop_index(op.f("ix_trips_lr_number"), table_name="trips")
        if "lr_number" in trip_cols:
            op.drop_column("trips", "lr_number")
