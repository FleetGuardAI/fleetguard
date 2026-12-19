"""
End-to-End Verification Suite for Document Management & PDF Generation Overhaul:
  1. Genuine server-side LR PDF generation & content correctness (with QR + multi-page).
  2. Strict validation (HTTP 422 when required data missing; never fake data).
  3. All 8 reusable PDF templates (LR, Challan, Freight Invoice, POD, Trip Summary,
     Loading/Unloading Report, Expense Report, Driver Trip Sheet).
  4. Document regeneration & version history preservation (non-overwrite).
  5. Authenticated Preview, Download, Replace Attachment, and Delete RBAC.
  6. POD, Signature, and Start Selfie automatic linkage to Trip Documents + strict
     Driver Documents separation (never appearing under Driver KYC endpoints).
  7. Multi-tenancy & RBAC isolation across companies and drivers.
  8. Real Alembic migration test on a disposable SQLite DB: reclassifies matched legacy POD
     records and flags ambiguous records for manual review without data/file loss.
"""

import io
import os
import re
import uuid
import zlib
import base64
import sqlite3
from datetime import datetime, timezone, timedelta

import pytest
from PIL import Image
from fastapi.testclient import TestClient
from sqlalchemy import select
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

from main import app
from database import get_db
from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
from models.driver_domain import VerificationStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.permit_entity import PermitEntity
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from models.user import UserRole
from routers.driver_mobile import get_current_driver, get_onboarding_driver
from services.auth_service import get_current_user
from tests.trip.test_dispatch_operations_integrity import setup_dispatch_env


def _extract_pdf_text_tokens(pdf_bytes: bytes) -> str:
    """Decode ReportLab compressed content streams (Flate and/or ASCII85+Flate)."""
    chunks = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, re.DOTALL):
        raw = match.group(1).strip(b"\r\n")
        decoded = False
        for candidate in (raw, match.group(1)):
            try:
                chunks.append(zlib.decompress(candidate).decode("latin-1", errors="ignore"))
                decoded = True
                break
            except Exception:
                pass
        if not decoded and raw.endswith(b"~>"):
            try:
                a85 = base64.a85decode(raw[:-2], adobe=False)
                try:
                    chunks.append(zlib.decompress(a85).decode("latin-1", errors="ignore"))
                except Exception:
                    chunks.append(a85.decode("latin-1", errors="ignore"))
                decoded = True
            except Exception:
                pass
        if not decoded:
            chunks.append(raw.decode("latin-1", errors="ignore"))
    return "\n".join(chunks)


def _count_pdf_pages(pdf_bytes: bytes) -> int:
    matches = re.findall(rb"/Type\s*/Page\b(?!s)", pdf_bytes)
    return len(matches)


def _png_bytes(color=(15, 118, 110)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 20), color=color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_all_eight_pdf_templates_and_lr_versioning(db_session, setup_dispatch_env):
    env = setup_dispatch_env
    comp_a = env["comp_a"]
    veh_a = env["veh_a"]
    drv_a = env["drv_a"]
    admin_a = env["admin_a"]
    suffix = env["suffix"]

    drv_a.verification_status = VerificationStatus.APPROVED
    comp_entity = PermitEntity(
        company_id=comp_a.id,
        name=comp_a.company_name,
        entity_type="Company",
        registration_number=f"27AABCF{suffix[:4].upper()}1Z5",
        address="Plot 42, Trans Logistics Hub, Bhiwandi, Maharashtra 421302",
        status="ACTIVE",
    )
    db_session.add(comp_entity)

    trip = Trip(
        trip_id=f"TRP-PDF-{suffix}",
        company_id=comp_a.id,
        vehicle_id=veh_a.id,
        driver_id=drv_a.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Mumbai Port",
        origin_address="Gate 4, Nhava Sheva JNPT, Navi Mumbai",
        destination_location="Pune Chakan MIDC",
        destination_address="Phase II, Chakan Industrial Area, Pune 410501",
        planned_distance=158.4,
        planned_start_time=datetime.now(timezone.utc) - timedelta(hours=3),
        actual_start_time=datetime.now(timezone.utc) - timedelta(hours=2),
        planned_end_time=datetime.now(timezone.utc) + timedelta(hours=4),
        cargo_category="GENERAL",
        cargo_weight=14.5,
        revenue=28500.0,
        planned_cost=16200.0,
        customer_name="Bharat Precision Industries",
        customer_phone="+919820011223",
        customer_contact_person="Rajesh Sharma",
        receiver_company="Chakan Auto Assemblies Pvt Ltd",
        receiver_name="Suresh Kulkarni",
        receiver_phone="+919823099887",
        receiver_address="Plot B-19, Chakan MIDC",
        receiver_city="Pune",
        receiver_state="Maharashtra",
        receiver_pincode="410501",
        instructions="Deliver before 18:00; weighbridge slip mandatory.",
    )
    db_session.add(trip)
    await db_session.flush()

    # Add Expenses (enough items to test multi-page Expense Report rendering!)
    for idx in range(1, 38):
        db_session.add(
            Expense(
                company_id=comp_a.id,
                business_id=f"EXP-{suffix}-{idx:03d}",
                trip_id=trip.id,
                driver_id=drv_a.id,
                vehicle_id=veh_a.id,
                category=ExpenseCategory.FUEL if idx % 2 == 0 else ExpenseCategory.TOLL,
                amount=450.0 + idx * 10,
                expense_date=datetime.now(timezone.utc),
                title=f"Toll / Fuel Checkpoint #{idx} - NH48 Express Corridor",
                description=f"Automated multi-page expense ledger line item #{idx}",
                status=ExpenseStatus.APPROVED if idx % 3 != 0 else ExpenseStatus.PENDING,
                submitted_by=str(admin_a.id),
                origin_type="test",
                origin_id=f"{suffix}-{idx}",
            )
        )
    await db_session.flush()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: admin_a
    app.dependency_overrides[get_onboarding_driver] = lambda: drv_a
    app.dependency_overrides[get_current_driver] = lambda: drv_a

    try:
        with TestClient(app) as client:
            # 1. Attempting POD_CERTIFICATE before POD exists must return 422 (no fake POD)
            pre_pod_res = client.post(
                f"/api/v1/trips/{trip.id}/documents/generate",
                json={"template_type": "POD_CERTIFICATE"},
            )
            assert pre_pod_res.status_code == 422, pre_pod_res.text

            # 2. Upload Driver signature + POD photo via Driver Mobile with explicit trip_id
            sig_up = client.post(
                "/api/v1/driver-app/upload-document",
                data={"document_type": "signature", "trip_id": str(trip.id)},
                files={"file": ("sig.png", _png_bytes((0, 0, 0)), "image/png")},
            )
            assert sig_up.status_code == 200, sig_up.text
            assert sig_up.json()["trip_id"] == trip.id

            photo_up = client.post(
                "/api/v1/driver-app/upload-document",
                data={"document_type": "pod_photo", "trip_id": str(trip.id)},
                files={"file": ("pod.png", _png_bytes((10, 120, 80)), "image/png")},
            )
            assert photo_up.status_code == 200, photo_up.text

            pod_sub = client.post(
                f"/api/v1/driver-app/pod/{trip.id}",
                json={
                    "signature_url": sig_up.json()["raw_path"],
                    "photos": [photo_up.json()["raw_path"]],
                    "remarks": "All 12 pallets unloaded intact",
                    "receiver_name": "Suresh Kulkarni",
                },
            )
            assert pod_sub.status_code == 201, pod_sub.text

            # 3. Generate LR PDF v1
            lr_v1_res = client.post(
                f"/api/v1/trips/{trip.id}/documents/generate",
                json={
                    "template_type": "LORRY_RECEIPT",
                    "payment_terms": "To Pay",
                    "package_quantity": 12,
                    "weight_unit": "MT",
                },
            )
            assert lr_v1_res.status_code == 200, lr_v1_res.text
            lr_v1 = lr_v1_res.json()
            assert lr_v1["category"] == "LR"
            assert lr_v1["version"] == 1
            assert lr_v1["is_current"] is True
            assert lr_v1["is_generated"] is True
            assert lr_v1["trip_id"] == trip.id
            assert lr_v1["file_size"] > 1000
            assert lr_v1["document_number"].startswith(f"LR-{comp_a.id:03d}-")
            assert lr_v1["verification_code"].startswith("VHN-")

            # Verify Preview streams authentic PDF bytes with real trip/company text
            prev_res = client.get(f"/api/v1/documents/{lr_v1['id']}/preview")
            assert prev_res.status_code == 200
            assert prev_res.headers["content-type"].startswith("application/pdf")
            assert "inline;" in prev_res.headers["content-disposition"]
            assert prev_res.content.startswith(b"%PDF-")

            extracted = _extract_pdf_text_tokens(prev_res.content)
            for expected_fragment in (
                comp_a.company_name,
                lr_v1["document_number"],
                veh_a.registration_number,
                drv_a.name,
                "Mumbai Port",
                "Pune Chakan MIDC",
                "Bharat Precision Industries",
                "Chakan Auto Assemblies Pvt Ltd",
                "INR 28,500.00",
                "To Pay",
                lr_v1["verification_code"],
            ):
                assert expected_fragment in extracted, f"Missing '{expected_fragment}' in generated LR PDF"

            # 4. Regenerate LR PDF -> creates v2, marks v1 superseded, preserves v1 PDF!
            lr_v2_res = client.post(
                f"/api/v1/trips/{trip.id}/documents/generate",
                json={"template_type": "LORRY_RECEIPT", "force_regenerate": True},
            )
            assert lr_v2_res.status_code == 200, lr_v2_res.text
            lr_v2 = lr_v2_res.json()
            assert lr_v2["version"] == 2
            assert lr_v2["previous_version_id"] == lr_v1["id"]
            assert lr_v2["document_number"] == lr_v1["document_number"]

            versions_res = client.get(f"/api/v1/documents/{lr_v2['id']}/versions")
            assert versions_res.status_code == 200
            versions = versions_res.json()
            assert [v["version"] for v in versions] == [2, 1]
            assert versions[0]["is_current"] is True
            assert versions[1]["is_current"] is False

            # Old v1 PDF must still be downloadable cleanly
            dl_v1 = client.get(f"/api/v1/documents/{lr_v1['id']}/download")
            assert dl_v1.status_code == 200
            assert "attachment;" in dl_v1.headers["content-disposition"]
            assert dl_v1.content.startswith(b"%PDF-")

            # 5. Generate the remaining 7 PDF templates + verify Multi-Page Expense Report
            for tpl, expected_cat in (
                ("DELIVERY_CHALLAN", "DISPATCH_CHALLAN"),
                ("FREIGHT_INVOICE", "FREIGHT_INVOICE"),
                ("POD_CERTIFICATE", "POD_CERTIFICATE"),
                ("TRIP_SUMMARY", "TRIP_SUMMARY"),
                ("LOADING_UNLOADING_REPORT", "LOADING_UNLOADING_REPORT"),
                ("EXPENSE_REPORT", "EXPENSE_REPORT"),
                ("DRIVER_TRIP_SHEET", "DRIVER_TRIP_SHEET"),
            ):
                res = client.post(
                    f"/api/v1/trips/{trip.id}/documents/generate",
                    json={"template_type": tpl, "gst_rate": 12.0},
                )
                assert res.status_code == 200, f"Failed {tpl}: {res.text}"
                body = res.json()
                assert body["category"] == expected_cat
                dl = client.get(f"/api/v1/documents/{body['id']}/preview")
                assert dl.status_code == 200
                assert dl.content.startswith(b"%PDF-")
                if tpl == "EXPENSE_REPORT":
                    page_count = _count_pdf_pages(dl.content)
                    assert page_count >= 2, f"Expected multi-page Expense Report, got {page_count} page(s)"

            # 6. Upload external E-Way Bill directly to Trip + Replace Attachment preserving history
            up_res = client.post(
                f"/api/v1/trips/{trip.id}/documents/upload",
                data={"category": "EWAY_BILL", "name": "GST E-Way Bill", "document_number": "EWB-554433"},
                files={"file": ("eway.png", _png_bytes((20, 90, 20)), "image/png")},
            )
            assert up_res.status_code == 201, up_res.text
            eway_v1 = up_res.json()
            assert eway_v1["document_group"] == "COMPLIANCE"

            rep_res = client.post(
                f"/api/v1/documents/{eway_v1['id']}/replace",
                data={"notes": "Updated validity extension"},
                files={"file": ("eway_v2.png", _png_bytes((40, 140, 40)), "image/png")},
            )
            assert rep_res.status_code == 200, rep_res.text
            assert rep_res.json()["version"] == 2
            assert rep_res.json()["previous_version_id"] == eway_v1["id"]

            # 7. Verify Trip Documents endpoint lists everything + availability states
            trip_docs_res = client.get(f"/api/v1/trips/{trip.id}/documents")
            assert trip_docs_res.status_code == 200, trip_docs_res.text
            bundle = trip_docs_res.json()
            assert bundle["lr_number"] == lr_v1["document_number"]
            cats_in_trip = {d["category"] for d in bundle["documents"]}
            assert {"LR", "RECEIVER_SIGNATURE", "DELIVERY_PHOTO", "EWAY_BILL", "FREIGHT_INVOICE", "POD_CERTIFICATE"}.issubset(cats_in_trip)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_driver_document_separation_and_tenant_rbac_isolation(db_session, setup_dispatch_env):
    env = setup_dispatch_env
    comp_a = env["comp_a"]
    veh_a = env["veh_a"]
    drv_a = env["drv_a"]
    drv_b = env["drv_b"]
    admin_a = env["admin_a"]
    admin_b = env["admin_b"]
    driver_user_a = env["driver_user_a"]
    driver_user_b = env["driver_user_b"]
    suffix = env["suffix"]

    drv_a.verification_status = VerificationStatus.APPROVED
    trip_a = Trip(
        trip_id=f"TRP-ISO-{suffix}",
        company_id=comp_a.id,
        vehicle_id=veh_a.id,
        driver_id=drv_a.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Delhi",
        destination_location="Jaipur",
        customer_name="Apex Textiles",
        actual_start_time=datetime.now(timezone.utc),
    )
    db_session.add(trip_a)
    await db_session.flush()

    # Permanent Driver KYC doc vs Trip POD doc
    perm_dl = Document(
        id=uuid.uuid4(),
        original_filename="dl_front.jpg",
        mime_type="image/jpeg",
        storage_path=f"company_{comp_a.id}/drivers/{drv_a.id}/identity/dl.jpg",
        status=DocumentStorageStatus.AVAILABLE,
        verification_status=DocumentVerificationStatus.APPROVED,
        company_id=comp_a.id,
        name="Driving License Front",
        category="DRIVING_LICENSE",
        target_id=str(drv_a.id),
        target_type="DRIVER",
        driver_id=drv_a.id,
        is_non_expiring=False,
        expiry_date="2030-01-01",
    )
    db_session.add(perm_dl)
    await db_session.flush()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: admin_a
    app.dependency_overrides[get_onboarding_driver] = lambda: drv_a
    app.dependency_overrides[get_current_driver] = lambda: drv_a

    try:
        with TestClient(app) as client:
            # 1. Start Selfie + POD uploaded via driver mobile
            selfie_res = client.post(
                f"/api/v1/driver-app/trips/{trip_a.id}/start-selfie",
                files={"file": ("selfie.png", _png_bytes((90, 90, 90)), "image/png")},
            )
            assert selfie_res.status_code == 200, selfie_res.text

            sig_res = client.post(
                "/api/v1/driver-app/upload-document",
                data={"document_type": "signature"},  # Legacy mobile call WITHOUT trip_id
                files={"file": ("sig.png", _png_bytes((0, 0, 0)), "image/png")},
            )
            assert sig_res.status_code == 200
            # Even before POD submission, staging POD doc is NEVER tagged DRIVER
            assert client.get(f"/api/v1/documents?target_type=DRIVER&target_id={drv_a.id}").json() == [
                next(d for d in client.get(f"/api/v1/documents?target_type=DRIVER&target_id={drv_a.id}").json() if d["id"] == str(perm_dl.id))
            ]

            client.post(
                f"/api/v1/driver-app/pod/{trip_a.id}",
                json={
                    "signature_url": sig_res.json()["url"],
                    "photos": [],
                    "receiver_name": "Karan Singh",
                },
            )

            # 2. Generate LR PDF as Admin A
            lr_doc = client.post(
                f"/api/v1/trips/{trip_a.id}/documents/generate",
                json={"template_type": "LORRY_RECEIPT"},
            ).json()

            # 3. STRICT SEPARATION ASSERTIONS:
            # Driver Documents APIs MUST NOT include RECEIVER_SIGNATURE, TRIP_SELFIE, or LR!
            admin_drv_docs = client.get(f"/api/v1/documents?target_type=DRIVER&target_id={drv_a.id}").json()
            assert len(admin_drv_docs) == 1
            assert admin_drv_docs[0]["category"] == "DRIVING_LICENSE"

            driver_app_docs = client.get("/api/v1/driver-app/documents").json()
            assert {d["category"] for d in driver_app_docs} == {"DRIVING_LICENSE"}

            # Reject direct upload of trip category under DRIVER target_type
            bad_upload = client.post(
                "/api/v1/documents",
                data={
                    "name": "Fake POD on Driver",
                    "category": "POD",
                    "target_type": "DRIVER",
                    "target_id": str(drv_a.id),
                    "is_non_expiring": "true",
                    "non_expiring_justification": "test",
                },
                files={"file": ("pod.png", _png_bytes(), "image/png")},
            )
            assert bad_upload.status_code == 400

            # 4. RBAC: Driver A cannot generate LR; Driver B cannot access Trip A docs; Company B Admin cannot access Trip A docs
            app.dependency_overrides[get_current_user] = lambda: driver_user_a
            assert client.post(
                f"/api/v1/trips/{trip_a.id}/documents/generate",
                json={"template_type": "LORRY_RECEIPT"},
            ).status_code == 403
            # Driver A CAN preview LR for their own assigned trip
            assert client.get(f"/api/v1/documents/{lr_doc['id']}/preview").status_code == 200

            app.dependency_overrides[get_current_user] = lambda: driver_user_b
            assert client.get(f"/api/v1/documents/{lr_doc['id']}/preview").status_code in (403, 404)
            assert client.get(f"/api/v1/trips/{trip_a.id}/documents").status_code in (403, 404)

            app.dependency_overrides[get_current_user] = lambda: admin_b
            assert client.get(f"/api/v1/trips/{trip_a.id}/documents").status_code == 404
            assert client.get(f"/api/v1/documents/{lr_doc['id']}/preview").status_code == 404
            assert client.get(f"/api/v1/documents/{lr_doc['id']}/download").status_code == 404
            assert client.post(
                f"/api/v1/trips/{trip_a.id}/documents/generate",
                json={"template_type": "LORRY_RECEIPT", "force_regenerate": True},
            ).status_code == 404
            assert client.delete(f"/api/v1/documents/{lr_doc['id']}").status_code in (403, 404)

            # 5. Missing-data validation: missing vehicle/driver -> 422
            app.dependency_overrides[get_current_user] = lambda: admin_a
            incomplete_trip = Trip(
                trip_id=f"TRP-INC-{suffix}",
                company_id=comp_a.id,
                status=TripStatus.CREATED,
                origin_location="Pune",
                destination_location="Surat",
            )
            db_session.add(incomplete_trip)
            await db_session.flush()
            inc_res = client.post(
                f"/api/v1/trips/{incomplete_trip.id}/documents/generate",
                json={"template_type": "LORRY_RECEIPT"},
            )
            assert inc_res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_alembic_upgrade_reclassifies_legacy_docs_and_downgrade(tmp_path):
    """Test real Alembic upgrade/downgrade for d4e5f6a7b8c9 on a disposable SQLite DB."""
    db_file = tmp_path / "alembic_doc_migration_test.sqlite"
    sync_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    cfg = AlembicConfig(os.path.join(backend_dir, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(backend_dir, "migrations"))

    orig_override = os.environ.get("OVERRIDE_DATABASE_URL")
    os.environ["OVERRIDE_DATABASE_URL"] = sync_url
    try:
        # Build pre-migration c3d4e5f6a7b8 schema cleanly on disposable SQLite DB and stamp revision
        conn = sqlite3.connect(db_file)
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE companies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_name TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                mobile_number TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'ACTIVE'
            );
            CREATE TABLE vehicles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                registration_number TEXT NOT NULL UNIQUE,
                tank_capacity REAL NOT NULL DEFAULT 400.0,
                maintenance_status TEXT NOT NULL DEFAULT 'NOT_DUE',
                status TEXT NOT NULL DEFAULT 'ACTIVE'
            );
            CREATE TABLE drivers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id INTEGER REFERENCES companies(id),
                name TEXT NOT NULL,
                phone_number TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'ACTIVE'
            );
            CREATE TABLE trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id TEXT NOT NULL UNIQUE,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                vehicle_id INTEGER REFERENCES vehicles(id),
                driver_id INTEGER REFERENCES drivers(id),
                status TEXT NOT NULL DEFAULT 'CREATED'
            );
            CREATE TABLE proof_of_delivery (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id INTEGER NOT NULL REFERENCES trips(id),
                driver_id INTEGER NOT NULL REFERENCES drivers(id),
                company_id INTEGER NOT NULL REFERENCES companies(id),
                signature_url TEXT,
                photos JSON,
                invoice_url TEXT,
                receiver_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE trip_start_selfies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id INTEGER NOT NULL REFERENCES trips(id),
                driver_id INTEGER NOT NULL REFERENCES drivers(id),
                vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
                company_id INTEGER NOT NULL REFERENCES companies(id),
                registration_number TEXT NOT NULL,
                selfie_url TEXT NOT NULL,
                verification_status TEXT NOT NULL DEFAULT 'PENDING',
                captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE documents (
                id TEXT PRIMARY KEY,
                original_filename TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'UPLOADED',
                uploaded_by TEXT,
                company_id INTEGER,
                name TEXT,
                category TEXT,
                expiry_date TEXT,
                document_number TEXT,
                issue_date TEXT,
                issuing_authority TEXT,
                is_non_expiring BOOLEAN NOT NULL DEFAULT 0,
                non_expiring_justification TEXT,
                non_expiring_authorized_by TEXT,
                document_metadata JSON,
                version INTEGER NOT NULL DEFAULT 1,
                previous_version_id TEXT,
                target_id TEXT,
                target_type TEXT,
                verification_status TEXT NOT NULL DEFAULT 'PENDING',
                rejection_reason TEXT,
                verified_by TEXT,
                verified_at TIMESTAMP,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        cur.execute(
            "INSERT INTO companies (id, company_name, owner_name, mobile_number, status) VALUES (1, 'Legacy Freight Co', 'Owner', '+919900001111', 'ACTIVE')"
        )
        cur.execute(
            "INSERT INTO vehicles (id, company_id, registration_number, tank_capacity, maintenance_status, status) VALUES (10, 1, 'MH12AB1234', 400.0, 'NOT_DUE', 'ACTIVE')"
        )
        cur.execute(
            "INSERT INTO drivers (id, company_id, name, phone_number, status) VALUES (20, 1, 'Legacy Driver', '+919900002222', 'ACTIVE')"
        )
        cur.execute(
            "INSERT INTO trips (id, trip_id, company_id, vehicle_id, driver_id, status) VALUES (30, 'TRP-LEGACY-30', 1, 10, 20, 'COMPLETED')"
        )
        cur.execute(
            "INSERT INTO proof_of_delivery (id, trip_id, driver_id, company_id, signature_url, photos, receiver_name) "
            "VALUES (40, 30, 20, 1, 'https://proj.supabase.co/storage/v1/object/sign/fleetguard-uploads/company_1/pod/matched_sig.png?token=abc', '[]', 'Amitabh')"
        )
        cur.execute(
            "INSERT INTO trip_start_selfies (id, trip_id, driver_id, vehicle_id, company_id, registration_number, selfie_url, verification_status) "
            "VALUES (50, 30, 20, 10, 1, 'MH12AB1234', 'company_1/trips/30/selfies/start.jpg', 'COMPLETED')"
        )

        sig_doc_id = uuid.uuid4().hex
        ambig_doc_id = uuid.uuid4().hex
        dl_doc_id = uuid.uuid4().hex
        for did, fname, spath, cat in (
            (sig_doc_id, "sig.png", "company_1/pod/matched_sig.png", "signature"),
            (ambig_doc_id, "orphan_pod.jpg", "company_1/pod/orphan.jpg", "pod_photo"),
            (dl_doc_id, "dl.jpg", "company_1/documents/dl.jpg", "DRIVING_LICENSE"),
        ):
            cur.execute(
                """
                INSERT INTO documents (
                    id, original_filename, mime_type, storage_path, status, verification_status,
                    uploaded_by, company_id, category, target_id, target_type, version, is_non_expiring,
                    created_at, updated_at
                ) VALUES (?, ?, 'image/png', ?, 'AVAILABLE', 'APPROVED', 'driver_20', 1, ?, '20', 'DRIVER', 1, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """,
                (did, fname, spath, cat),
            )
        conn.commit()
        conn.close()

        alembic_command.stamp(cfg, "c3d4e5f6a7b8")

        # Upgrade to new head d4e5f6a7b8c9
        alembic_command.upgrade(cfg, "d4e5f6a7b8c9")

        conn = sqlite3.connect(db_file)
        cur = conn.cursor()
        matched = cur.execute(
            "SELECT target_type, target_id, trip_id, storage_path, needs_manual_review FROM documents WHERE id = ?",
            (sig_doc_id,),
        ).fetchone()
        assert matched == ("TRIP", "30", 30, "company_1/pod/matched_sig.png", 0)

        ambig = cur.execute(
            "SELECT target_type, trip_id, storage_path, needs_manual_review, document_status FROM documents WHERE id = ?",
            (ambig_doc_id,),
        ).fetchone()
        assert ambig[1] is None
        assert ambig[2] == "company_1/pod/orphan.jpg"  # Storage reference preserved
        assert ambig[3] == 1  # Flagged for manual review instead of arbitrary assignment
        assert ambig[4] == "NEEDS_REVIEW"

        dl = cur.execute(
            "SELECT target_type, driver_id, needs_manual_review FROM documents WHERE id = ?",
            (dl_doc_id,),
        ).fetchone()
        assert dl == ("DRIVER", 20, 0)

        backfilled_selfie = cur.execute(
            "SELECT category, target_type, trip_id, storage_path FROM documents WHERE category = 'TRIP_SELFIE' AND trip_id = 30"
        ).fetchone()
        assert backfilled_selfie == ("TRIP_SELFIE", "TRIP", 30, "company_1/trips/30/selfies/start.jpg")
        conn.close()

        # Reversible downgrade back to c3d4e5f6a7b8
        alembic_command.downgrade(cfg, "c3d4e5f6a7b8")
        conn = sqlite3.connect(db_file)
        cur = conn.cursor()
        cols = {r[1] for r in cur.execute("PRAGMA table_info(documents)").fetchall()}
        assert "trip_id" not in cols
        assert "needs_manual_review" not in cols
        conn.close()
    finally:
        if orig_override is not None:
            os.environ["OVERRIDE_DATABASE_URL"] = orig_override
        else:
            os.environ.pop("OVERRIDE_DATABASE_URL", None)
