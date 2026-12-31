"""
Tests for Automated Vehicle Compliance Expiry Alerts, Snooze & Renewal:
1. Scanner classifies expiry dates against IST today (`>15d` none, `12d` MEDIUM/EXPIRING_SOON,
   `2d` HIGH/URGENT, `-1d` CRITICAL/EXPIRED).
2. Re-running `scan_vehicle_compliance` produces zero duplicate alerts.
3. Escalating an existing 10-day alert (`MEDIUM`) to 2 days (`HIGH`) and -1 day (`CRITICAL`)
   updates the existing row in place and only fires WhatsApp on creation / escalation to CRITICAL.
4. `POST /api/v1/vehicles/{vehicle_id}/compliance/renew` updates vehicle expiry date, promotes
   optional `staged_upload_id` to `{org_id}/vehicles/{vehicle_id}/compliance/...`, links `Document`,
   and resolves open compliance alerts for `(vehicle_id, doc_type)`.
5. Vehicle create/update endpoints trigger single-vehicle scan immediately & Morning Brief / Today Feed
   surface `COMPLIANCE_EXPIRY` cards + Hinglish urgent mention + 3-day snooze behavior.
6. Cross-org isolation blocks accessing/snoozing/renewing another org's vehicle or alert.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image
from sqlalchemy import func, select

from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.compliance_alert import ComplianceAlert
from models.document import Document
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.compliance_alert_service import (
    ist_today,
    scan_vehicle_compliance,
)
from services.file_upload_service import storage_service
from utils.security import create_access_token, hash_password


def _make_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color="blue").save(buf, format="JPEG")
    buf.seek(0)
    return buf.getvalue()


async def _seed_company_owner(db_session, *, suffix: str):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"Compliance Fleet {suffix}",
        owner_name=f"Owner {suffix}",
        mobile_number=f"+9198{uuid.uuid4().int % 100000000:08d}",
        email=f"comp_{suffix}_{uuid.uuid4().hex[:6]}@comp.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {suffix}",
        mobile_number=f"+9197{uuid.uuid4().int % 100000000:08d}",
        email=f"owner_{suffix}_{uuid.uuid4().hex[:6]}@comp.test",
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
            expires_at=now + timedelta(hours=24),
        )
    )
    await db_session.commit()

    token = create_access_token(
        data={
            "sub": str(owner.id),
            "role": owner.role.value,
            "company_id": comp.id,
            "user_type": "OWNER",
            "jti": jti,
        }
    )
    return comp, owner, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_compliance_scanner_thresholds_and_deduplication(db_session):
    comp, _owner, _headers = await _seed_company_owner(db_session, suffix="Thresh")
    today = ist_today()

    veh = Vehicle(
        company_id=comp.id,
        registration_number=f"UP12AZ{uuid.uuid4().int % 9000 + 1000}",
        make="Tata",
        model="Prima",
        status=VehicleStatus.ACTIVE,
        insurance_expiry=today + timedelta(days=20),  # > 15d -> no alert
        fitness_expiry=today + timedelta(days=12),    # 4..15d -> MEDIUM / EXPIRING_SOON
        puc_expiry=today + timedelta(days=2),         # 0..3d -> HIGH / URGENT
        permit_expiry=today - timedelta(days=1),      # < 0d -> CRITICAL / EXPIRED
    )
    db_session.add(veh)
    await db_session.commit()

    summary1 = await scan_vehicle_compliance(
        db_session,
        org_id=comp.id,
        today_ist=today,
        notify_whatsapp=False,
    )
    await db_session.commit()
    assert summary1["created"] == 3

    rows = (
        await db_session.execute(
            select(ComplianceAlert).where(
                ComplianceAlert.org_id == comp.id,
                ComplianceAlert.vehicle_id == veh.id,
            )
        )
    ).scalars().all()
    by_doc = {r.doc_type: r for r in rows}

    assert "INSURANCE" not in by_doc
    assert by_doc["FITNESS"].status == "EXPIRING_SOON"
    assert by_doc["FITNESS"].severity == "MEDIUM"
    assert by_doc["FITNESS"].days_remaining == 12

    assert by_doc["PUC"].status == "URGENT"
    assert by_doc["PUC"].severity == "HIGH"
    assert by_doc["PUC"].days_remaining == 2

    assert by_doc["PERMIT"].status == "EXPIRED"
    assert by_doc["PERMIT"].severity == "CRITICAL"
    assert by_doc["PERMIT"].days_remaining == -1

    # Re-running the scanner produces zero duplicates
    summary2 = await scan_vehicle_compliance(
        db_session,
        org_id=comp.id,
        today_ist=today,
        notify_whatsapp=False,
    )
    await db_session.commit()
    assert summary2["created"] == 0
    total_count = (
        await db_session.execute(
            select(func.count(ComplianceAlert.id)).where(
                ComplianceAlert.org_id == comp.id,
                ComplianceAlert.vehicle_id == veh.id,
            )
        )
    ).scalar_one()
    assert total_count == 3


@pytest.mark.asyncio
async def test_compliance_escalation_in_place_and_whatsapp_triggers(db_session):
    comp, _owner, _headers = await _seed_company_owner(db_session, suffix="Esc")
    ref_day_1 = ist_today()
    exp_date = ref_day_1 + timedelta(days=10)

    veh = Vehicle(
        company_id=comp.id,
        registration_number=f"HR55ES{uuid.uuid4().int % 9000 + 1000}",
        make="Ashok Leyland",
        status=VehicleStatus.ACTIVE,
        insurance_expiry=exp_date,
    )
    db_session.add(veh)
    await db_session.commit()

    with (
        patch("config.settings.WHATSAPP_ENABLED", True),
        patch(
            "services.whatsapp_service.WhatsAppService.send_compliance_expiry_alert",
            new=AsyncMock(return_value="wamid.1"),
        ) as mock_wa,
    ):
        # 1. Creation at 10 days -> MEDIUM + 1 WhatsApp notification
        res1 = await scan_vehicle_compliance(
            db_session,
            org_id=comp.id,
            vehicle_id=veh.id,
            today_ist=ref_day_1,
        )
        await db_session.commit()
        assert res1["created"] == 1
        assert mock_wa.await_count == 1

        alert = (
            await db_session.execute(
                select(ComplianceAlert).where(
                    ComplianceAlert.org_id == comp.id,
                    ComplianceAlert.vehicle_id == veh.id,
                )
            )
        ).scalar_one()
        original_id = alert.id
        assert alert.severity == "MEDIUM"
        assert alert.status == "EXPIRING_SOON"

        # 2. Fast-forward 8 days (2 days remaining) -> escalates in place to HIGH (no duplicate WhatsApp yet)
        res2 = await scan_vehicle_compliance(
            db_session,
            org_id=comp.id,
            vehicle_id=veh.id,
            today_ist=ref_day_1 + timedelta(days=8),
        )
        await db_session.commit()
        assert res2["escalated"] == 1
        await db_session.refresh(alert)
        assert alert.id == original_id
        assert alert.severity == "HIGH"
        assert alert.status == "URGENT"
        assert alert.days_remaining == 2
        assert mock_wa.await_count == 1

        # 3. Fast-forward past expiry (-1 day) -> escalates in place to CRITICAL/EXPIRED & re-notifies WhatsApp
        res3 = await scan_vehicle_compliance(
            db_session,
            org_id=comp.id,
            vehicle_id=veh.id,
            today_ist=exp_date + timedelta(days=1),
        )
        await db_session.commit()
        assert res3["escalated"] == 1
        await db_session.refresh(alert)
        assert alert.id == original_id
        assert alert.severity == "CRITICAL"
        assert alert.status == "EXPIRED"
        assert mock_wa.await_count == 2


@pytest.mark.asyncio
async def test_compliance_renew_snooze_today_feed_morning_brief_and_rls(client, db_session):
    comp_a, _owner_a, headers_a = await _seed_company_owner(db_session, suffix="OrgA")
    comp_b, _owner_b, headers_b = await _seed_company_owner(db_session, suffix="OrgB")
    today = ist_today()

    # 1. Create vehicle in Org A with insurance expiring in 2 days -> immediate scan creates HIGH alert
    create_res = client.post(
        "/api/v1/vehicles",
        headers=headers_a,
        json={
            "license_plate": f"UP12RN{uuid.uuid4().int % 9000 + 1000}",
            "make": "Tata",
            "model": "Signa",
            "insurance_expiry": (today + timedelta(days=2)).isoformat(),
            "puc_expiry": (today + timedelta(days=12)).isoformat(),
        },
    )
    assert create_res.status_code == 201, create_res.text
    veh_id = create_res.json()["id"]

    # 2. Today feed surfaces both COMPLIANCE_EXPIRY cards & urgent Hinglish mention
    feed_res = client.get("/api/v1/owner/today-feed", headers=headers_a)
    assert feed_res.status_code == 200, feed_res.text
    feed = feed_res.json()
    comp_cards = [c for c in feed["action_cards"] if c["card_type"] == "COMPLIANCE_EXPIRY"]
    assert len(comp_cards) == 2
    assert "expire" in feed["summary"]["briefing_preview_text"].lower()

    ins_card = next(c for c in comp_cards if c["doc_type"] == "INSURANCE")
    puc_card = next(c for c in comp_cards if c["doc_type"] == "PUC")
    assert ins_card["days_remaining"] == 2
    assert puc_card["days_remaining"] == 12

    # Morning brief script includes urgent compliance Hinglish mention
    mb_res = client.get("/api/v1/copilot/morning-briefing", headers=headers_a)
    assert mb_res.status_code == 200, mb_res.text
    mb_body = mb_res.json()
    assert "expire" in (mb_body.get("today_script") or "").lower()

    # 3. Cross-org RLS rejection on snooze & renew
    cross_snooze = client.post(
        f"/api/v1/compliance-alerts/{puc_card['id']}/snooze",
        headers=headers_b,
        json={"days": 3},
    )
    assert cross_snooze.status_code == 404

    cross_renew = client.post(
        f"/api/v1/vehicles/{veh_id}/compliance/renew",
        headers=headers_b,
        json={
            "doc_type": "INSURANCE",
            "new_expiry_date": (today + timedelta(days=365)).isoformat(),
        },
    )
    assert cross_renew.status_code == 404

    # 4. Org A snoozes the non-expired PUC alert -> hidden from today-feed
    snooze_res = client.post(
        f"/api/v1/compliance-alerts/{puc_card['id']}/snooze",
        headers=headers_a,
        json={"days": 3},
    )
    assert snooze_res.status_code == 200, snooze_res.text

    feed_after_snooze = client.get("/api/v1/owner/today-feed", headers=headers_a).json()
    visible_ids = {c["id"] for c in feed_after_snooze["action_cards"]}
    assert puc_card["id"] not in visible_ids
    assert ins_card["id"] in visible_ids

    # 5. Stage a renewed Insurance document and call /compliance/renew
    stage_res = client.post(
        "/api/v1/documents/stage",
        headers=headers_a,
        data={"doc_category": "INSURANCE"},
        files={"file": ("policy.jpg", io.BytesIO(_make_jpeg_bytes()), "image/jpeg")},
    )
    assert stage_res.status_code == 200, stage_res.text
    staged_id = stage_res.json()["upload_id"]

    new_ins_expiry = (today + timedelta(days=365)).isoformat()
    renew_res = client.post(
        f"/api/v1/vehicles/{veh_id}/compliance/renew",
        headers=headers_a,
        json={
            "doc_type": "INSURANCE",
            "new_expiry_date": new_ins_expiry,
            "staged_upload_id": staged_id,
        },
    )
    assert renew_res.status_code == 200, renew_res.text
    renew_body = renew_res.json()
    assert renew_body["new_expiry_date"] == new_ins_expiry
    assert renew_body["document_path"].startswith(
        f"{comp_a.id}/vehicles/{veh_id}/compliance/insurance_"
    )
    assert (storage_service.bucket, renew_body["document_path"]) in storage_service.supabase._objects

    # Verify vehicle expiry updated, Document row exists, and alert resolved
    veh_row = await db_session.get(Vehicle, veh_id)
    assert veh_row.insurance_expiry.isoformat() == new_ins_expiry
    assert veh_row.insurance_url == renew_body["document_path"]

    doc_row = await db_session.get(Document, uuid.UUID(renew_body["document_id"]))
    assert doc_row is not None
    assert doc_row.vehicle_id == veh_id
    assert doc_row.category == "INSURANCE"

    alert_uuid = uuid.UUID(ins_card["id"].split(":", 1)[1])
    ins_alert = await db_session.get(ComplianceAlert, alert_uuid)
    assert ins_alert.status == "RESOLVED"
    assert ins_alert.resolved_at is not None

    # 6. Updating PUC date via PATCH /vehicles/{id} to >15d immediately resolves its alert
    patch_res = client.patch(
        f"/api/v1/vehicles/{veh_id}",
        headers=headers_a,
        json={"puc_expiry": (today + timedelta(days=180)).isoformat()},
    )
    assert patch_res.status_code == 200, patch_res.text
    puc_alert_uuid = uuid.UUID(puc_card["id"].split(":", 1)[1])
    db_session.expire_all()
    puc_alert = await db_session.get(ComplianceAlert, puc_alert_uuid)
    assert puc_alert.status == "RESOLVED"
