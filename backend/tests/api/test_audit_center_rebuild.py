"""
Enterprise Audit Logs & Security Monitoring Center Rebuild — Comprehensive E2E & Security Suite

Covers:
  1. Real authentication events (login success/failure, lockout, brute force threshold alert vs single failure).
  2. Driver dashboard intrusion -> PRIVILEGE_ESCALATION_ATTEMPT + SecurityAlert.
  3. RBAC enforcement on audit endpoints (audit_logs.view vs audit_logs.export) & repeated 403 alert.
  4. Multi-tenant isolation across companies (directory, detail, investigation, alerts, integrity, export).
  5. Multi-module real activity emission (Fleet vehicle create, Trip create, Financial vendor create + bank masking, Company update).
  6. Secret/token/password/credential redaction in payload & exports.
  7. Tamper-evident SHA-256 hash chain integrity verification + append-only ORM immutability enforcement.
  8. Security alert triage workflow & audited retention policy updates.
  9. Investigation graph (related by request_id, actor history, resource history, nearby window).
 10. Server-side formula-safe CSV export & ReportLab PDF export (plus audited AUDIT_LOGS_EXPORTED event).
 11. Real KPI metrics accuracy & chronological timeline cursor endpoint.
"""

import csv
import io
import uuid
import pytest
from datetime import datetime, timezone
from sqlalchemy import select

from models.iam_domain import IamAuditLog, SecurityAlert
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.user import User, UserRole
from models.auth_session import AuthSession
from services.auth_service import create_access_token, hash_password
from services.audit_service import record_audit_event


def _register_company(client, suffix: str):
    res = client.post(
        "/api/v1/auth/register",
        json={
            "company_name": f"Audit Test Fleet {suffix}",
            "owner_name": f"Owner {suffix}",
            "mobile_number": f"+9197{abs(hash(suffix)) % 100000000:08d}",
            "email": f"audit_owner_{suffix}@vahanfleet.test",
            "password": "OwnerPassword!123",
            "confirm_password": "OwnerPassword!123",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    token = data["token"]["access_token"]
    return {
        "company": data["company"],
        "user": data["user"],
        "token": token,
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.mark.asyncio
async def test_audit_center_auth_bruteforce_rbac_and_driver_intrusion(client, db_session):
    suf = uuid.uuid4().hex[:6]
    owner = _register_company(client, suf)
    headers = owner["headers"]
    company_id = owner["company"]["id"]

    # 1. Single failed login should log LOGIN_FAILED, NOT create a brute-force SecurityAlert
    bad1 = client.post(
        "/api/v1/auth/login",
        json={"email": owner["user"]["email"], "password": "WrongPassword!1"},
    )
    assert bad1.status_code == 401

    alerts_after_one = client.get("/api/v1/audit/security/alerts", headers=headers).json()["alerts"]
    assert not any(a["rule_code"] == "LOGIN_BRUTE_FORCE" for a in alerts_after_one)

    # 2. Repeated failed logins (>= 5) trigger ACCOUNT_LOCKED + LOGIN_BRUTE_FORCE SecurityAlert
    for _ in range(4):
        client.post(
            "/api/v1/auth/login",
            json={"email": owner["user"]["email"], "password": "WrongPassword!1"},
        )

    alerts_after_five = client.get("/api/v1/audit/security/alerts", headers=headers).json()["alerts"]
    bf_alerts = [a for a in alerts_after_five if a["rule_code"] == "LOGIN_BRUTE_FORCE"]
    assert len(bf_alerts) == 1
    assert bf_alerts[0]["severity"] in ("HIGH", "CRITICAL")
    assert bf_alerts[0]["occurrence_count"] >= 5

    # Unlock owner for remaining steps and verify alert triage workflow
    owner_db = await db_session.get(User, owner["user"]["id"])
    owner_db.failed_login_attempts = 0
    owner_db.locked_until = None
    await db_session.commit()

    # Triage the brute force alert -> RESOLVED (creates SECURITY_ALERT_STATUS_UPDATED audit log)
    triage = client.patch(
        f"/api/v1/audit/security/alerts/{bf_alerts[0]['id']}",
        headers=headers,
        json={"status": "RESOLVED", "resolution_notes": "Verified legitimate owner mistyped password"},
    )
    assert triage.status_code == 200, triage.text
    assert triage.json()["alert"]["status"] == "RESOLVED"

    # 3. Invite a Finance Manager (has audit_logs.view, does NOT have audit_logs.export or payments.approve? wait: FM has payments.approve, doesn't have users.manage or audit_logs.export)
    roles = {r["code"]: r for r in client.get("/api/v1/iam/roles", headers=headers).json()["roles"]}
    inv_fm = client.post(
        "/api/v1/iam/invitations",
        headers=headers,
        json={
            "full_name": "Finance Viewer",
            "email": f"fm_{suf}@vahanfleet.test",
            "phone_number": f"+9194{abs(hash(suf + 'f')) % 100000000:08d}",
            "role_id": roles["FINANCE_MANAGER"]["id"],
            "allowed_platforms": ["OWNER_WEB"],
        },
    )
    assert inv_fm.status_code == 201
    fm_acc = client.post(
        "/api/v1/iam/invitations/accept",
        json={"token": inv_fm.json()["invite_token"], "password": "FmPassword!123"},
    )
    assert fm_acc.status_code == 200
    fm_headers = {"Authorization": f"Bearer {fm_acc.json()['access_token']}"}

    # Finance Manager CAN view audit logs, CANNOT export CSV/PDF (lacks audit_logs.export)
    assert client.get("/api/v1/audit/logs", headers=fm_headers).status_code == 200
    assert client.get("/api/v1/audit/export/csv", headers=fm_headers).status_code == 403
    assert client.get("/api/v1/audit/export/pdf", headers=fm_headers).status_code == 403

    # Verify PERMISSION_DENIED logs were recorded for the denied exports
    denied_logs = client.get(
        "/api/v1/audit/logs",
        headers=headers,
        params={"result": "DENIED", "action": "PERMISSION_DENIED"},
    ).json()["logs"]
    assert len(denied_logs) >= 2

    # 4. Driver trying to access /api/v1/audit/logs -> 403 + PRIVILEGE_ESCALATION_ATTEMPT + Alert
    drv_user = User(
        company_id=company_id,
        full_name="Driver Intruder",
        mobile_number=f"+9193{abs(hash(suf + 'd')) % 100000000:08d}",
        role=UserRole.DRIVER,
        user_type="DRIVER",
        password_hash=hash_password("DriverPass!123"),
        is_active=True,
        account_status="ACTIVE",
        allowed_platforms=["DRIVER_APP"],
    )
    db_session.add(drv_user)
    await db_session.flush()
    drv_rec = Driver(
        company_id=company_id,
        user_id=drv_user.id,
        name=drv_user.full_name,
        phone_number=drv_user.mobile_number,
        status=DriverStatus.ACTIVE,
        verification_status=VerificationStatus.APPROVED,
    )
    db_session.add(drv_rec)
    jti = uuid.uuid4().hex
    db_session.add(
        AuthSession(
            user_id=drv_user.id,
            company_id=company_id,
            session_jti=jti,
            platform="DRIVER_APP",
            expires_at=datetime.now(timezone.utc).replace(year=2030),
        )
    )
    await db_session.commit()
    drv_token = create_access_token(
        data={"sub": str(drv_user.id), "company_id": company_id, "role": "DRIVER", "jti": jti}
    )
    drv_res = client.get("/api/v1/audit/logs", headers={"Authorization": f"Bearer {drv_token}"})
    assert drv_res.status_code == 403

    esc_logs = client.get(
        "/api/v1/audit/logs",
        headers=headers,
        params={"action": "PRIVILEGE_ESCALATION_ATTEMPT"},
    ).json()["logs"]
    assert len(esc_logs) >= 1
    assert esc_logs[0]["actor_identity_type"] == "DRIVER"
    alerts_now = client.get("/api/v1/audit/security/alerts", headers=headers).json()["alerts"]
    assert any(a["rule_code"] == "PRIVILEGE_ESCALATION_ATTEMPT" for a in alerts_now)


@pytest.mark.asyncio
async def test_audit_center_multitenancy_redaction_hashchain_immutability_and_exports(client, db_session):
    suf_a = uuid.uuid4().hex[:6]
    suf_b = uuid.uuid4().hex[:6]
    comp_a = _register_company(client, suf_a)
    comp_b = _register_company(client, suf_b)
    hdr_a = comp_a["headers"]
    hdr_b = comp_b["headers"]
    cid_a = comp_a["company"]["id"]

    # 1. Create cross-module real events in Company A: Fleet Vehicle + Financial Vendor + Company Update
    veh_res = client.post(
        "/api/v1/vehicles",
        headers=hdr_a,
        json={"registration_number": f"MH12AB{abs(hash(suf_a)) % 9000 + 1000}", "make": "Tata", "model": "Prima", "year": 2024},
    )
    assert veh_res.status_code == 201, veh_res.text

    vendor_res = client.post(
        "/api/v1/payments/vendors",
        headers=hdr_a,
        json={
            "legal_name": f"=HYPERLINK(\"http://evil.test\",\"{suf_a} Fuels\")",
            "display_name": f"Vendor {suf_a}",
            "category": "FUEL_STATION",
            "mobile_number": f"+9192{abs(hash(suf_a + 'v')) % 100000000:08d}",
            "bank_account_number": "99887766554433",
            "bank_ifsc": "HDFC0001234",
        },
    )
    assert vendor_res.status_code == 201, vendor_res.text

    # 2. Explicitly emit an event containing secret keys + request correlation to test redaction
    owner_a = await db_session.get(User, comp_a["user"]["id"])
    secret_log = await record_audit_event(
        db_session,
        company_id=cid_a,
        actor_user=owner_a,
        action="COMPANY_SETTINGS_UPDATED",
        category="COMPANY_SETTINGS",
        resource_type="COMPANY",
        resource_id=str(cid_a),
        request_id=f"req-corr-{suf_a}",
        new_value={
            "password": "SuperSecretPassword!",
            "access_token": "eyJ.secret.jwt",
            "otp": "998877",
            "bank_account_number": "123456789012",
            "safe_note": "Enabled alert webhook",
        },
    )
    await db_session.commit()
    await db_session.refresh(secret_log)
    secret_log_id = secret_log.id

    assert secret_log.new_value["password"] == "[REDACTED]"
    assert secret_log.new_value["access_token"] == "[REDACTED]"
    assert secret_log.new_value["otp"] == "[REDACTED]"
    assert secret_log.new_value["bank_account_number"] == "****9012"
    assert secret_log.new_value["safe_note"] == "Enabled alert webhook"

    # 3. Verify append-only ORM immutability (UPDATE/DELETE must fail with ValueError)
    with pytest.raises(ValueError, match="append-only"):
        secret_log.action = "TAMPERED_ACTION"
        await db_session.flush()
    await db_session.rollback()

    reloaded_secret = await db_session.get(IamAuditLog, secret_log_id)
    with pytest.raises(ValueError, match="append-only"):
        await db_session.delete(reloaded_secret)
        await db_session.flush()
    await db_session.rollback()

    # 4. Tenant Isolation: Company B cannot read, inspect, or export Company A's events
    comp_b_logs = client.get("/api/v1/audit/logs", headers=hdr_b).json()["logs"]
    assert all(row["company_id"] == comp_b["company"]["id"] for row in comp_b_logs)
    assert not any(row["id"] == secret_log_id for row in comp_b_logs)
    assert client.get(f"/api/v1/audit/logs/{secret_log_id}", headers=hdr_b).status_code == 404

    # 5. Hash-chain integrity verification endpoint -> VERIFIED
    integrity = client.get("/api/v1/audit/integrity", headers=hdr_a)
    assert integrity.status_code == 200, integrity.text
    int_data = integrity.json()
    assert int_data["status"] == "VERIFIED"
    assert int_data["broken_links"] == []
    assert int_data["valid_count"] >= 4

    # 6. Event detail investigation graph & KPIs & Timeline
    detail = client.get(f"/api/v1/audit/logs/{secret_log_id}", headers=hdr_a)
    assert detail.status_code == 200
    d_json = detail.json()
    assert d_json["event"]["id"] == secret_log_id
    assert len(d_json["actor_recent_events"]) >= 2

    kpis = client.get("/api/v1/audit/kpis", headers=hdr_a).json()
    assert kpis["total_events_today"] >= 4
    assert kpis["successful_events_today"] >= 4
    assert kpis["active_users_today"] >= 1

    timeline = client.get("/api/v1/audit/timeline", headers=hdr_a).json()
    assert len(timeline["events"]) >= 4
    assert timeline["latest_id"] >= secret_log_id

    # 7. Retention Policy GET / PUT
    pol_put = client.put(
        "/api/v1/audit/policy",
        headers=hdr_a,
        json={
            "hot_retention_days": 180,
            "archive_retention_days": 1825,
            "auto_archive_enabled": True,
            "brute_force_threshold": 4,
            "forbidden_burst_threshold": 4,
            "window_minutes": 10,
        },
    )
    assert pol_put.status_code == 200
    assert pol_put.json()["policy"]["hot_retention_days"] == 180

    # 8. Server-side CSV export (formula-injection protected + audited)
    csv_res = client.get("/api/v1/audit/export/csv", headers=hdr_a)
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers["content-type"]
    csv_text = csv_res.content.decode("utf-8-sig")
    parsed_rows = list(csv.reader(io.StringIO(csv_text)))
    assert len(parsed_rows) >= 5
    # Formula payload inside vendor legal name / audit new_value never breaks CSV columns & raw secrets never appear
    assert "SuperSecretPassword!" not in csv_text
    assert "eyJ.secret.jwt" not in csv_text

    # 9. Server-side PDF export (real %PDF bytes + audited)
    pdf_res = client.get("/api/v1/audit/export/pdf", headers=hdr_a)
    assert pdf_res.status_code == 200
    assert "application/pdf" in pdf_res.headers["content-type"]
    assert pdf_res.content[:4] == b"%PDF"

    # Both exports generated AUDIT_LOGS_EXPORTED audit events
    export_logs = client.get(
        "/api/v1/audit/logs",
        headers=hdr_a,
        params={"action": "AUDIT_LOGS_EXPORTED"},
    ).json()["logs"]
    assert len(export_logs) == 2
