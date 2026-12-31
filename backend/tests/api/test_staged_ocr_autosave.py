"""
Tests for Stage-then-Link OCR Auto-Save Pipeline and Expanded Vehicle Fields:
1. RC OCR upload creates a STAGED `staged_uploads` row under `staging/{org_id}/...` and returns `upload_id` + `preview_url`.
2. Creating a vehicle with `rc_staged_upload_id` + expanded operational/compliance fields moves the file to
   `{org_id}/vehicles/{vehicle_id}/rc/{uuid}.{ext}`, links a `Document` row, sets `vehicles.rc_url`, and marks `staged_uploads.status = 'LINKED'`.
3. Cross-org RLS isolation rejects linking another org's `staged_upload_id`.
4. Saving an expense (both owner `/api/v1/expenses` and trip-linked) with `receipt_staged_upload_id` moves the receipt to
   `{org_id}/trips/{trip_id}/receipts/...` or `{org_id}/expenses/{expense_id}/receipts/...` and auto-links `expenses.receipt_url`.
5. `cleanup_expired_staged_uploads` deletes expired unlinked `STAGED` rows and removes files from `staging/`.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import select

from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.document import Document
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense
from models.staged_upload import StagedUpload
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.document_link_service import cleanup_expired_staged_uploads, promote_staged_upload
from services.file_upload_service import storage_service
from utils.security import create_access_token, hash_password


def _make_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color="green").save(buf, format="JPEG")
    buf.seek(0)
    return buf.getvalue()


async def _seed_company_owner(db_session, *, suffix: str):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"Stage Fleet {suffix}",
        owner_name=f"Owner {suffix}",
        mobile_number=f"+9193{uuid.uuid4().int % 100000000:08d}",
        email=f"stage_{suffix}_{uuid.uuid4().hex[:6]}@stage.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {suffix}",
        mobile_number=f"+9194{uuid.uuid4().int % 100000000:08d}",
        email=f"owner_{suffix}_{uuid.uuid4().hex[:6]}@stage.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.COMPANY_ADMIN,
        user_type="OWNER",
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        is_active=True,
    )
    db_session.add(owner)
    await db_session.flush()

    jti = f"jti_{uuid.uuid4().hex}"
    db_session.add(
        AuthSession(
            user_id=owner.id,
            company_id=comp.id,
            session_jti=jti,
            expires_at=now + timedelta(hours=2),
        )
    )
    await db_session.commit()
    token = create_access_token(
        data={
            "sub": str(owner.id),
            "company_id": comp.id,
            "role": UserRole.COMPANY_ADMIN.value,
            "jti": jti,
        }
    )
    return comp, owner, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_rc_ocr_stages_and_vehicle_create_promotes(client, db_session):
    comp, _owner, headers = await _seed_company_owner(db_session, suffix="A")

    # 1. Upload RC for OCR -> staged under staging/{org_id}/...
    rc_res = client.post(
        "/api/v1/documents/ocr/rc",
        headers=headers,
        files={"file": ("rc.jpg", io.BytesIO(_make_jpeg_bytes()), "image/jpeg")},
    )
    assert rc_res.status_code == 200, rc_res.text
    rc_body = rc_res.json()
    upload_id = rc_body["upload_id"]
    assert upload_id
    assert rc_body["preview_url"]

    staged = await db_session.get(StagedUpload, uuid.UUID(upload_id))
    assert staged is not None
    assert staged.org_id == comp.id
    assert staged.doc_category == "RC"
    assert staged.status == "STAGED"
    assert staged.storage_path.startswith(f"staging/{comp.id}/")
    staging_path = staged.storage_path
    assert (storage_service.bucket, staging_path) in storage_service.supabase._objects

    # 2. Create vehicle with rc_staged_upload_id and expanded operational/compliance fields
    plate = f"HR55ST{uuid.uuid4().int % 9000 + 1000}"
    veh_res = client.post(
        "/api/v1/vehicles",
        headers=headers,
        json={
            "license_plate": plate,
            "make": "Tata Motors",
            "model": "Prima 5530.S",
            "year": 2024,
            "fuel_type": "DIESEL",
            "chassis_number": f"MAT{uuid.uuid4().hex[:10].upper()}",
            "engine_number": "ENG998877",
            "expected_mileage_kmpl": 4.2,
            "current_odometer_km": 12450.0,
            "ownership_type": "ATTACHED",
            "insurance_expiry": "2027-06-30",
            "fitness_expiry": "2027-12-31",
            "puc_expiry": "2027-03-15",
            "permit_expiry": "2028-01-01",
            "rc_staged_upload_id": upload_id,
        },
    )
    assert veh_res.status_code == 201, veh_res.text
    veh_body = veh_res.json()
    veh_id = veh_body["id"]
    assert veh_body["expected_mileage_kmpl"] == 4.2
    assert veh_body["current_odometer_km"] == 12450.0
    assert veh_body["ownership_type"] == "ATTACHED"
    assert veh_body["engine_number"] == "ENG998877"
    assert veh_body["insurance_expiry"] == "2027-06-30"
    assert veh_body["rc_url"].startswith(f"{comp.id}/vehicles/{veh_id}/rc/")

    # Staging object removed, permanent object present, Document row linked
    assert (storage_service.bucket, staging_path) not in storage_service.supabase._objects
    assert (storage_service.bucket, veh_body["rc_url"]) in storage_service.supabase._objects

    await db_session.refresh(staged)
    assert staged.status == "LINKED"
    assert staged.linked_entity_type == "VEHICLE"
    assert staged.linked_entity_id == str(veh_id)

    doc_row = (
        await db_session.execute(
            select(Document).where(
                Document.company_id == comp.id,
                Document.target_type == "VEHICLE",
                Document.vehicle_id == veh_id,
                Document.category == "RC",
            )
        )
    ).scalar_one_or_none()
    assert doc_row is not None
    assert doc_row.storage_path == veh_body["rc_url"]


@pytest.mark.asyncio
async def test_cross_org_staged_upload_link_rejected(client, db_session):
    comp_a, _owner_a, headers_a = await _seed_company_owner(db_session, suffix="IsoA")
    comp_b, _owner_b, headers_b = await _seed_company_owner(db_session, suffix="IsoB")

    rc_res = client.post(
        "/api/v1/documents/ocr/rc",
        headers=headers_a,
        files={"file": ("rc.jpg", io.BytesIO(_make_jpeg_bytes()), "image/jpeg")},
    )
    assert rc_res.status_code == 200
    upload_id = rc_res.json()["upload_id"]

    # Org B tries to link Org A's staged RC upload while creating a vehicle -> 404
    bad_veh = client.post(
        "/api/v1/vehicles",
        headers=headers_b,
        json={
            "license_plate": f"DL01XX{uuid.uuid4().int % 9000 + 1000}",
            "make": "Ashok Leyland",
            "rc_staged_upload_id": upload_id,
        },
    )
    assert bad_veh.status_code == 404

    staged = await db_session.get(StagedUpload, uuid.UUID(upload_id))
    assert staged.org_id == comp_a.id
    assert staged.status == "STAGED"


@pytest.mark.asyncio
async def test_receipt_ocr_stages_and_expense_promotes(client, db_session):
    comp, _owner, headers = await _seed_company_owner(db_session, suffix="Exp")

    # Seed vehicle + driver + trip
    veh = Vehicle(
        company_id=comp.id,
        registration_number=f"MH12EX{uuid.uuid4().int % 9000 + 1000}",
        make="Eicher",
        status=VehicleStatus.ACTIVE,
    )
    drv = Driver(
        company_id=comp.id,
        name="Suresh Driver",
        phone_number=f"+9197{uuid.uuid4().int % 100000000:08d}",
        status=DriverStatus.ACTIVE,
    )
    db_session.add_all([veh, drv])
    await db_session.flush()
    trip = Trip(
        company_id=comp.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:8]}",
        vehicle_id=veh.id,
        driver_id=drv.id,
        origin_location="Pune",
        destination_location="Mumbai",
        status=TripStatus.IN_PROGRESS,
    )
    db_session.add(trip)
    await db_session.commit()

    # 1. Receipt OCR upload -> returns upload_id & preview_url
    ocr_res = client.post(
        "/api/v1/expenses/receipt/ocr",
        headers=headers,
        files={"file": ("receipt.jpg", io.BytesIO(_make_jpeg_bytes()), "image/jpeg")},
    )
    assert ocr_res.status_code == 200, ocr_res.text
    ocr_body = ocr_res.json()
    upload_id = ocr_body["upload_id"]
    assert upload_id
    assert ocr_body["preview_url"]

    # 2. Save trip-linked expense with receipt_staged_upload_id -> moves to {org_id}/trips/{trip_id}/receipts/...
    exp_res = client.post(
        "/api/v1/expenses",
        headers=headers,
        json={
            "amount": 2400.0,
            "category": "FUEL",
            "description": "Diesel fill",
            "vehicle_id": veh.id,
            "driver_id": drv.id,
            "trip_id": trip.id,
            "receipt_staged_upload_id": upload_id,
        },
    )
    assert exp_res.status_code == 201, exp_res.text
    exp_body = exp_res.json()
    assert exp_body["receipt_reference"].startswith(f"{comp.id}/trips/{trip.id}/receipts/")
    assert exp_body["receipt_url"]

    exp_row = await db_session.get(Expense, exp_body["id"])
    assert exp_row.receipt_url.startswith(f"{comp.id}/trips/{trip.id}/receipts/")
    assert (storage_service.bucket, exp_row.receipt_url) in storage_service.supabase._objects

    trip_doc = (
        await db_session.execute(
            select(Document).where(
                Document.company_id == comp.id,
                Document.target_type == "TRIP",
                Document.trip_id == trip.id,
                Document.category == "RECEIPT",
            )
        )
    ).scalar_one_or_none()
    assert trip_doc is not None
    assert trip_doc.storage_path == exp_row.receipt_url


@pytest.mark.asyncio
async def test_driver_kyc_promote_and_cleanup_expired_staged_uploads(client, db_session):
    comp, _owner, headers = await _seed_company_owner(db_session, suffix="Clean")

    # 1. Stage DL via OCR and promote for a driver
    dl_res = client.post(
        "/api/v1/documents/ocr/license",
        headers=headers,
        files={"file": ("dl.jpg", io.BytesIO(_make_jpeg_bytes()), "image/jpeg")},
    )
    assert dl_res.status_code == 200, dl_res.text
    dl_upload_id = dl_res.json()["upload_id"]

    drv = Driver(
        company_id=comp.id,
        name="Karan Driver",
        phone_number=f"+9196{uuid.uuid4().int % 100000000:08d}",
        status=DriverStatus.INACTIVE,
    )
    db_session.add(drv)
    await db_session.flush()

    doc = await promote_staged_upload(
        db_session,
        org_id=comp.id,
        upload_id=dl_upload_id,
        entity_type="DRIVER",
        entity_id=drv.id,
        doc_type="DL",
    )
    assert doc.storage_path.startswith(f"{comp.id}/drivers/{drv.id}/kyc/dl_")
    await db_session.refresh(drv)
    assert drv.license_front_url == doc.storage_path

    # 2. Expired unlinked upload is removed by cleanup_expired_staged_uploads
    rc_res = client.post(
        "/api/v1/documents/ocr/rc",
        headers=headers,
        files={"file": ("stale_rc.jpg", io.BytesIO(_make_jpeg_bytes()), "image/jpeg")},
    )
    stale_id = uuid.UUID(rc_res.json()["upload_id"])
    stale_row = await db_session.get(StagedUpload, stale_id)
    stale_path = stale_row.storage_path
    stale_row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    await db_session.commit()

    assert (storage_service.bucket, stale_path) in storage_service.supabase._objects
    cleaned = await cleanup_expired_staged_uploads(db_session)
    await db_session.commit()
    assert cleaned >= 1
    assert await db_session.get(StagedUpload, stale_id) is None
    assert (storage_service.bucket, stale_path) not in storage_service.supabase._objects
