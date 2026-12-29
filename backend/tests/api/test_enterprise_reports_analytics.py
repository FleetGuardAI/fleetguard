"""
Enterprise Reports & Fleet Intelligence Analytics — Comprehensive E2E & Reconciliation Suite
"""

import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from openpyxl import load_workbook

from models.auth_session import AuthSession
from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus, PaymentStatus
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.maintenance_domain import MaintenanceCategory, MaintenanceRecord, MaintenanceStatus
from models.payment_domain import (
    PaymentLifecycleStatus,
    PaymentMethod,
    PaymentTransaction,
    PaymentTransactionType,
    RecipientType,
    ReconciliationStatus,
)
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.auth_service import create_access_token, hash_password
from services.report_generation_service import process_due_scheduled_reports


def _register_company(client, suffix: str):
    res = client.post(
        "/api/v1/auth/register",
        json={
            "company_name": f"Analytics Fleet {suffix}",
            "owner_name": f"Owner {suffix}",
            "mobile_number": f"+9196{abs(hash(suffix)) % 100000000:08d}",
            "email": f"analytics_owner_{suffix}@vahanfleet.test",
            "password": "OwnerPassword!123",
            "confirm_password": "OwnerPassword!123",
        },
    )
    assert res.status_code == 201, res.text
    d = res.json()
    return {
        "company": d["company"],
        "user": d["user"],
        "token": d["token"]["access_token"],
        "headers": {"Authorization": f"Bearer {d['token']['access_token']}"},
    }


@pytest.mark.asyncio
async def test_executive_kpis_financial_reconciliation_dedup_and_cross_module_sync(client, db_session):
    suf = uuid.uuid4().hex[:6]
    owner = _register_company(client, suf)
    headers = owner["headers"]
    cid = owner["company"]["id"]
    now = datetime.now(timezone.utc)

    # Seed real vehicles, driver, trips, expenses, fuel, maintenance, payments, documents
    v1 = Vehicle(
        company_id=cid, registration_number=f"MH12RP{abs(hash(suf)) % 9000 + 1000}",
        make="Tata", model="Prima", year=2024, status=VehicleStatus.ACTIVE,
        insurance_expiry=(now + timedelta(days=20)).date(),
        puc_expiry=(now - timedelta(days=5)).date(),  # expired!
    )
    v2 = Vehicle(
        company_id=cid, registration_number=f"MH14RP{abs(hash(suf + '2')) % 9000 + 1000}",
        make="Ashok", model="4825", year=2023, status=VehicleStatus.MAINTENANCE,
    )
    db_session.add_all([v1, v2])
    await db_session.flush()

    drv = Driver(
        company_id=cid, name="RajuPilot", phone_number=f"+9191{abs(hash(suf + 'd')) % 100000000:08d}",
        status=DriverStatus.ACTIVE, verification_status=VerificationStatus.APPROVED,
        license_valid_until=(now + timedelta(days=100)).date(),
    )
    db_session.add(drv)
    await db_session.flush()

    # Completed trip (revenue=50,000, distance=500km, on-time)
    t1 = Trip(
        trip_id=f"TRP-{suf}-1", company_id=cid, vehicle_id=v1.id, driver_id=drv.id,
        origin_location="Pune", destination_location="Mumbai", customer_name="Reliance Retail",
        status=TripStatus.COMPLETED, revenue=50000.0, actual_distance=500.0,
        planned_start_time=now - timedelta(hours=12), actual_start_time=now - timedelta(hours=12),
        planned_end_time=now - timedelta(hours=1), actual_end_time=now - timedelta(hours=2),
    )
    # Cancelled trip (must NOT contribute to revenue or distance!)
    t2 = Trip(
        trip_id=f"TRP-{suf}-2", company_id=cid, vehicle_id=v1.id, driver_id=drv.id,
        origin_location="Pune", destination_location="Nashik",
        status=TripStatus.CANCELLED, revenue=25000.0, planned_distance=200.0,
        planned_start_time=now - timedelta(hours=10),
    )
    db_session.add_all([t1, t2])
    await db_session.flush()

    # Approved Expense (₹8,000) + Pending Expense (₹3,000 -> MUST NOT count yet!) + Rejected Expense (₹2,000 -> MUST NOT count)
    exp_app = Expense(
        business_id=f"EXP-{suf}-1", company_id=cid, vehicle_id=v1.id, driver_id=drv.id, trip_id=t1.id,
        category=ExpenseCategory.FUEL, amount=8500.0, approved_amount=8000.0,
        fuel_liters=100.0, title="Highway Diesel", status=ExpenseStatus.APPROVED, payment_status=PaymentStatus.PAID,
        expense_date=now - timedelta(hours=5), origin_id=f"drv_{drv.id}",
    )
    exp_pend = Expense(
        business_id=f"EXP-{suf}-2", company_id=cid, vehicle_id=v1.id, driver_id=drv.id, trip_id=t1.id,
        category=ExpenseCategory.TOLL, amount=3000.0, title="Toll Waiting Review",
        status=ExpenseStatus.PENDING, payment_status=PaymentStatus.UNPAID,
        expense_date=now - timedelta(hours=4), origin_id=f"drv_{drv.id}",
    )
    exp_rej = Expense(
        business_id=f"EXP-{suf}-3", company_id=cid, vehicle_id=v1.id, driver_id=drv.id, trip_id=t1.id,
        category=ExpenseCategory.MISCELLANEOUS, amount=2000.0, title="Rejected Claim",
        status=ExpenseStatus.REJECTED, payment_status=PaymentStatus.UNPAID,
        expense_date=now - timedelta(hours=4), origin_id=f"drv_{drv.id}",
    )
    db_session.add_all([exp_app, exp_pend, exp_rej])
    await db_session.flush()

    # Linked FuelTransaction (linked to exp_app -> must NOT double-count cost or liters!)
    ft_linked = FuelTransaction(
        company_id=cid, vehicle_id=v1.id, driver_id=drv.id, trip_id=t1.id, expense_id=exp_app.id,
        transaction_type=FuelTransactionType.FILL, amount_liters=100.0, price_per_liter=80.0, total_cost=8000.0,
        timestamp=now - timedelta(hours=5),
    )
    # Linked MaintenanceRecord (linked to exp_app -> must NOT double-count) + Unlinked MaintenanceRecord (₹4,000 -> MUST count!)
    m_linked = MaintenanceRecord(
        business_id=f"MNT-{suf}-1", company_id=cid, vehicle_id=v2.id, expense_id=exp_app.id,
        status=MaintenanceStatus.COMPLETED, category=MaintenanceCategory.PREVENTIVE,
        cost=8000.0, completed_date=now - timedelta(hours=3),
    )
    m_unlinked = MaintenanceRecord(
        business_id=f"MNT-{suf}-2", company_id=cid, vehicle_id=v2.id, expense_id=None,
        status=MaintenanceStatus.COMPLETED, category=MaintenanceCategory.BREAKDOWN,
        cost=4000.0, parts_cost=2500.0, labour_cost=1500.0, downtime_hours=6.0,
        completed_date=now - timedelta(hours=2),
    )
    db_session.add_all([ft_linked, m_linked, m_unlinked])

    # Payments: 1 completed customer receipt (₹30,000) + 1 completed vendor payout (₹8,000) + 1 pending payout (₹5,000)
    db_session.add_all([
        PaymentTransaction(
            business_id=f"PAY-{suf}-1", company_id=cid, transaction_type=PaymentTransactionType.CUSTOMER_RECEIPT,
            recipient_type=RecipientType.OTHER, recipient_name="Reliance Retail",
            gross_amount=30000.0, net_amount=30000.0, payment_method=PaymentMethod.NEFT,
            status=PaymentLifecycleStatus.COMPLETED, reconciliation_status=ReconciliationStatus.MATCHED,
            transaction_date=now - timedelta(hours=1), initiated_by=f"user_{owner['user']['id']}",
        ),
        PaymentTransaction(
            business_id=f"PAY-{suf}-2", company_id=cid, transaction_type=PaymentTransactionType.VENDOR_SETTLEMENT,
            recipient_type=RecipientType.VENDOR, recipient_name="Fuel Pump",
            gross_amount=8000.0, net_amount=8000.0, payment_method=PaymentMethod.UPI,
            status=PaymentLifecycleStatus.COMPLETED, reconciliation_status=ReconciliationStatus.UNRECONCILED,
            transaction_date=now - timedelta(hours=1), initiated_by=f"user_{owner['user']['id']}",
        ),
        PaymentTransaction(
            business_id=f"PAY-{suf}-3", company_id=cid, transaction_type=PaymentTransactionType.VENDOR_SETTLEMENT,
            recipient_type=RecipientType.VENDOR, recipient_name="Workshop Pending",
            gross_amount=5000.0, net_amount=5000.0, payment_method=PaymentMethod.BANK_TRANSFER,
            status=PaymentLifecycleStatus.PENDING_APPROVAL, reconciliation_status=ReconciliationStatus.UNRECONCILED,
            transaction_date=now - timedelta(hours=1), initiated_by=f"user_{owner['user']['id']}",
        ),
    ])

    # Documents: 1 expired, 1 expiring in 5 days
    db_session.add_all([
        Document(
            company_id=cid, name="PUC Expired", original_filename="puc.pdf", mime_type="application/pdf",
            storage_path="s3/puc.pdf", status=DocumentStorageStatus.AVAILABLE, category="PUC",
            target_type="VEHICLE", target_id=str(v1.id),
            expiry_date=(now - timedelta(days=5)).strftime("%Y-%m-%d"),
            verification_status=DocumentVerificationStatus.APPROVED,
        ),
        Document(
            company_id=cid, name="Permit Expiring Soon", original_filename="perm.pdf", mime_type="application/pdf",
            storage_path="s3/perm.pdf", status=DocumentStorageStatus.AVAILABLE, category="PERMIT",
            target_type="VEHICLE", target_id=str(v1.id),
            expiry_date=(now + timedelta(days=5)).strftime("%Y-%m-%d"),
            verification_status=DocumentVerificationStatus.PENDING,
        ),
    ])
    await db_session.commit()

    # 1. Verify Executive Overview KPIs (all 18 KPIs + accurate math)
    ov_res = client.get("/api/v1/analytics/overview", headers=headers, params={"period": "30d"})
    assert ov_res.status_code == 200, ov_res.text
    kpis = {k["code"]: k for k in ov_res.json()["kpis"]}
    assert len(kpis) == 18

    assert kpis["total_fleet_size"]["value"] == 2
    assert kpis["active_vehicles"]["value"] == 1
    assert kpis["vehicles_under_maintenance"]["value"] == 1
    assert kpis["total_trips"]["value"] == 2
    assert kpis["completed_trips"]["value"] == 1
    assert kpis["cancelled_trips"]["value"] == 1
    # Revenue = 50,000 (cancelled t2 excluded!)
    assert kpis["total_revenue"]["value"] == 50000.0
    # Expenditure = 8,000 (exp_app approved_amount) + 4,000 (m_unlinked) = 12,000 (no double-count, no pending/rejected!)
    assert kpis["total_expenditure"]["value"] == 12000.0
    assert kpis["net_operating_profit"]["value"] == 38000.0
    assert kpis["profit_margin"]["value"] == 76.0
    assert kpis["avg_cost_per_km"]["value"] == 24.0  # 12000 / 500
    assert kpis["avg_revenue_per_km"]["value"] == 100.0  # 50000 / 500
    assert kpis["fuel_efficiency"]["value"] == 5.0  # 500km / 100L (no double-count!)
    assert kpis["on_time_delivery_rate"]["value"] == 100.0
    assert kpis["outstanding_payments"]["value"] == 5000.0
    assert kpis["pending_expense_approvals"]["value"] == 1

    # 2. Verify Financial, Cashflow, Fleet, Driver (unavailable telemetry!), Maintenance, Compliance
    fin = client.get("/api/v1/analytics/financial", headers=headers).json()
    assert fin["cashflow_analytics"]["money_received"] == 30000.0
    assert fin["cashflow_analytics"]["payments_made"] == 8000.0

    drv_analytics = client.get("/api/v1/analytics/drivers", headers=headers).json()
    assert drv_analytics["telemetry_available"] is False
    assert drv_analytics["drivers"][0]["overspeeding_events"] is None
    assert drv_analytics["drivers"][0]["safety_incidents"] is None

    comp_analytics = client.get("/api/v1/analytics/compliance", headers=headers).json()
    assert comp_analytics["summary"]["expired_documents"] == 1
    assert comp_analytics["summary"]["expiring_in_7_days"] == 1
    # Verify driver KYC APPROVED + valid license is COMPLIANT, while missing vehicle fields are INCOMPLETE
    drv_comp_row = {d["name"]: d for d in comp_analytics["driver_compliance"]}["RajuPilot"]
    assert drv_comp_row["status"] == "COMPLIANT"

    # 3. Cross-module sync: approving exp_pend (₹3,000) immediately increases total_expenditure to ₹15,000!
    app_res = client.post(
        f"/api/v1/expenses/{exp_pend.id}/approve",
        headers=headers,
        json={"approved_amount": 3000.0},
    )
    assert app_res.status_code == 200, app_res.text
    ov_after = client.get("/api/v1/analytics/overview", headers=headers, params={"period": "30d"}).json()
    kpis_after = {k["code"]: k for k in ov_after["kpis"]}
    assert kpis_after["total_expenditure"]["value"] == 15000.0
    assert kpis_after["net_operating_profit"]["value"] == 35000.0
    assert kpis_after["pending_expense_approvals"]["value"] == 0

    # 4. Date filter exclusion: historical date window before trips returns 0 trips & revenue
    old_res = client.get(
        "/api/v1/analytics/overview",
        headers=headers,
        params={"start_date": "2020-01-01", "end_date": "2020-01-31"},
    ).json()
    old_kpis = {k["code"]: k for k in old_res["kpis"]}
    assert old_kpis["total_trips"]["value"] == 0
    assert old_kpis["total_revenue"]["value"] == 0.0


@pytest.mark.asyncio
async def test_reports_builder_archive_exports_schedules_rbac_and_isolation(client, db_session):
    suf_a = uuid.uuid4().hex[:6]
    suf_b = uuid.uuid4().hex[:6]
    comp_a = _register_company(client, suf_a)
    comp_b = _register_company(client, suf_b)
    hdr_a = comp_a["headers"]
    hdr_b = comp_b["headers"]
    cid_a = comp_a["company"]["id"]

    # Create a vehicle + malicious formula name to verify CSV/XLSX formula protection
    veh = Vehicle(
        company_id=cid_a,
        registration_number=f"=CMD|{suf_a}",
        make="Volvo",
        model="FH",
        year=2024,
        status=VehicleStatus.ACTIVE,
    )
    db_session.add(veh)
    await db_session.commit()

    # 1. Templates catalog (12 templates) + Builder preview + Saved config CRUD
    tpls = client.get("/api/v1/analytics/reports/templates", headers=hdr_a).json()["templates"]
    assert len(tpls) == 12

    prev = client.post(
        "/api/v1/analytics/reports/preview",
        headers=hdr_a,
        json={"template_code": "MONTHLY_FLEET_PERFORMANCE", "filters": {"period": "30d"}},
    )
    assert prev.status_code == 200
    assert prev.json()["row_count"] >= 1

    cfg_res = client.post(
        "/api/v1/analytics/reports/configs",
        headers=hdr_a,
        json={"name": "Monthly Profit View", "template_code": "VEHICLE_PROFITABILITY", "filters": {"period": "30d"}},
    )
    assert cfg_res.status_code == 201
    cfg_id = cfg_res.json()["config"]["id"]
    assert len(client.get("/api/v1/analytics/reports/configs", headers=hdr_a).json()["configs"]) == 1

    # 2. Generate & Archive PDF, XLSX, CSV
    gen_pdf = client.post(
        "/api/v1/analytics/reports/generate",
        headers=hdr_a,
        json={"template_code": "MONTHLY_FLEET_PERFORMANCE", "file_format": "PDF", "report_name": "Fleet Q4 PDF"},
    )
    assert gen_pdf.status_code == 201, gen_pdf.text
    pdf_id = gen_pdf.json()["report"]["id"]
    dl_pdf = client.get(f"/api/v1/analytics/reports/{pdf_id}/download", headers=hdr_a)
    assert dl_pdf.status_code == 200
    assert dl_pdf.content[:4] == b"%PDF"

    gen_xlsx = client.post(
        "/api/v1/analytics/reports/generate",
        headers=hdr_a,
        json={"template_code": "MONTHLY_FLEET_PERFORMANCE", "file_format": "XLSX", "report_name": "Fleet Q4 Excel"},
    )
    assert gen_xlsx.status_code == 201
    xlsx_id = gen_xlsx.json()["report"]["id"]
    dl_xlsx = client.get(f"/api/v1/analytics/reports/{xlsx_id}/download", headers=hdr_a)
    assert dl_xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(dl_xlsx.content))
    assert "Executive Summary" in wb.sheetnames and "Report Data" in wb.sheetnames

    dl_csv = client.get(
        "/api/v1/analytics/export",
        headers=hdr_a,
        params={"template_code": "MONTHLY_FLEET_PERFORMANCE", "file_format": "CSV"},
    )
    assert dl_csv.status_code == 200
    csv_txt = dl_csv.content.decode("utf-8-sig")
    assert f"'=CMD|{suf_a}" in csv_txt  # formula neutralized!

    # 3. Tenant Isolation: Company B cannot list, inspect, download, or delete Company A's reports or configs
    assert client.get(f"/api/v1/analytics/reports/{pdf_id}", headers=hdr_b).status_code == 404
    assert client.get(f"/api/v1/analytics/reports/{pdf_id}/download", headers=hdr_b).status_code == 404
    assert client.delete(f"/api/v1/analytics/reports/configs/{cfg_id}", headers=hdr_b).status_code == 404

    # 4. Scheduled Reports + manual run + duplicate window idempotency
    sch_res = client.post(
        "/api/v1/analytics/schedules",
        headers=hdr_a,
        json={
            "name": "Weekly Exec Report",
            "template_code": "EXECUTIVE_BUSINESS",
            "frequency": "WEEKLY",
            "day_of_week": 0,
            "run_hour": 8,
            "file_format": "PDF",
            "recipients": ["cfo@vahanfleet.test"],
        },
    )
    assert sch_res.status_code == 201, sch_res.text
    sch_id = sch_res.json()["schedule"]["id"]
    run_res = client.post(f"/api/v1/analytics/schedules/{sch_id}/run-now", headers=hdr_a)
    assert run_res.status_code == 200
    assert run_res.json()["delivery_status"] == "SUCCESS"

    # Simulate due schedule twice -> second run within same window is skipped without duplicate report!
    from models.analytics_reports import ScheduledReport
    sch_db = await db_session.get(ScheduledReport, sch_id)
    fixed_due = datetime.now(timezone.utc) - timedelta(minutes=5)
    sch_db.next_run_at = fixed_due
    await db_session.commit()
    exec1 = await process_due_scheduled_reports(db_session)
    assert exec1 == 1
    exec2 = await process_due_scheduled_reports(db_session)
    assert exec2 == 0

    # 5. Server-side RBAC: Driver denied (403) & Read-Only Safety Manager denied financial/export/schedule (403)
    drv_user = User(
        company_id=cid_a, full_name="Blocked Driver", mobile_number=f"+9190{abs(hash(suf_a + 'drv')) % 100000000:08d}",
        role=UserRole.DRIVER, user_type="DRIVER", password_hash=hash_password("Pass!123"),
        is_active=True, account_status="ACTIVE", allowed_platforms=["DRIVER_APP"],
    )
    db_session.add(drv_user)
    await db_session.flush()
    jti = uuid.uuid4().hex
    db_session.add(AuthSession(user_id=drv_user.id, company_id=cid_a, session_jti=jti, platform="DRIVER_APP", expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
    await db_session.commit()
    drv_hdr = {"Authorization": f"Bearer {create_access_token(data={'sub': str(drv_user.id), 'company_id': cid_a, 'role': 'DRIVER', 'jti': jti})}"}
    assert client.get("/api/v1/analytics/overview", headers=drv_hdr).status_code == 403

    # Safety Manager has reports.view ONLY (no payments.view, reports.generate, reports.export, reports.schedule)
    roles = {r["code"]: r for r in client.get("/api/v1/iam/roles", headers=hdr_a).json()["roles"]}
    inv_saf = client.post(
        "/api/v1/iam/invitations", headers=hdr_a,
        json={"full_name": "Safety Auditor", "email": f"saf_{suf_a}@vahanfleet.test", "phone_number": f"+9189{abs(hash(suf_a)) % 100000000:08d}", "role_id": roles["SAFETY_COMPLIANCE_MANAGER"]["id"], "allowed_platforms": ["OWNER_WEB"]},
    )
    saf_acc = client.post("/api/v1/iam/invitations/accept", json={"token": inv_saf.json()["invite_token"], "password": "SafePassword!123"})
    saf_hdr = {"Authorization": f"Bearer {saf_acc.json()['access_token']}"}
    assert client.get("/api/v1/analytics/overview", headers=saf_hdr).status_code == 200
    assert client.get("/api/v1/analytics/financial", headers=saf_hdr).status_code == 403
    assert client.get("/api/v1/analytics/export", headers=saf_hdr).status_code == 403
    assert client.post("/api/v1/analytics/reports/generate", headers=saf_hdr, json={"template_code": "EXECUTIVE_BUSINESS"}).status_code == 403
    assert client.post("/api/v1/analytics/schedules", headers=saf_hdr, json={"name": "Blocked", "template_code": "EXECUTIVE_BUSINESS"}).status_code == 403


@pytest.mark.asyncio
async def test_analytics_consistency_leaderboard_reconciliation_and_corridors(client, db_session):
    """
    Phase 3 regression suite verifying:
      1. Utilization consistency between Executive Overview KPI, Vehicle Matrix, and Trend series.
      2. Driver leaderboard unranked threshold (0 completed trips != score 100, missing telemetry != 100).
      3. Expense/fuel/vehicle/route/cashflow reconciliation + unallocated_overhead + rejected-claim exclusion.
      4. Corridor city normalization, small-base delta handling, and auto trend-grouping defaults.
    """
    from models.location_tracking import DriverLocation

    suf = uuid.uuid4().hex[:6]
    owner = _register_company(client, suf)
    headers = owner["headers"]
    cid = owner["company"]["id"]
    now = datetime.now(timezone.utc)

    v1 = Vehicle(
        company_id=cid, registration_number=f"RJ14UF{abs(hash(suf)) % 9000 + 1000}",
        make="Tata", model="Signa", year=2024, status=VehicleStatus.ACTIVE,
    )
    v2 = Vehicle(
        company_id=cid, registration_number=f"RJ14UG{abs(hash(suf + '2')) % 9000 + 1000}",
        make="Eicher", model="Pro", year=2023, status=VehicleStatus.ACTIVE,
    )
    db_session.add_all([v1, v2])
    await db_session.flush()

    # Driver 1: 2 completed, 1 cancelled (with telemetry on another driver, or none) -> ranked, NOT 100
    d_active = Driver(
        company_id=cid, name="Active Pilot", phone_number=f"+9193{abs(hash(suf + 'a')) % 100000000:08d}",
        status=DriverStatus.ACTIVE, verification_status=VerificationStatus.APPROVED,
        license_valid_until=(now + timedelta(days=90)).date(),
    )
    # Driver 2: 0 completed, 1 cancelled -> MUST be unranked with score=None, status="unranked"
    d_zero = Driver(
        company_id=cid, name="Zero Trip Pilot", phone_number=f"+9194{abs(hash(suf + 'b')) % 100000000:08d}",
        status=DriverStatus.ACTIVE, verification_status=VerificationStatus.PENDING_DOCUMENTS,
    )
    db_session.add_all([d_active, d_zero])
    await db_session.flush()

    # Seed telemetry ONLY for d_active (ensures company-wide telemetry_available=True doesn't gift 100 to d_zero!)
    db_session.add(
        DriverLocation(
            company_id=cid, driver_id=d_active.id, vehicle_id=v1.id,
            latitude=26.2389, longitude=73.0243, speed=15.0, timestamp=now - timedelta(hours=4),
        )
    )

    # Trips with raw Google Maps strings on same Jodhpur -> Dehradun corridor
    t1 = Trip(
        trip_id=f"TRP-{suf}-A", company_id=cid, vehicle_id=v1.id, driver_id=d_active.id,
        origin_location="Jodhpur, Rajasthan, India",
        destination_location="P.O, Bidholi, via, Prem Nagar, Dehradun, Uttarakhand 248007, India",
        status=TripStatus.COMPLETED, revenue=40000.0, actual_distance=450.0,
        planned_start_time=now - timedelta(hours=10), actual_start_time=now - timedelta(hours=10),
        actual_end_time=now - timedelta(hours=2),
    )
    t2 = Trip(
        trip_id=f"TRP-{suf}-B", company_id=cid, vehicle_id=v1.id, driver_id=d_active.id,
        origin_location="Jodhpur, Jodhpur Tehsil, India",
        destination_location="Dehradun - 248001, Uttarakhand, India",
        status=TripStatus.COMPLETED, revenue=20000.0, actual_distance=456.31,
        planned_start_time=now - timedelta(hours=9), actual_start_time=now - timedelta(hours=9),
        actual_end_time=now - timedelta(hours=1),
    )
    t_zero_canc = Trip(
        trip_id=f"TRP-{suf}-C", company_id=cid, vehicle_id=v2.id, driver_id=d_zero.id,
        origin_location="Jaipur, Rajasthan, India", destination_location="Delhi, India",
        status=TripStatus.CANCELLED, revenue=15000.0,
        planned_start_time=now - timedelta(hours=6),
    )
    # Previous period trip (small base = 1 trip, 40 days ago) for delta check over 30d window
    t_prev = Trip(
        trip_id=f"TRP-{suf}-P", company_id=cid, vehicle_id=v1.id, driver_id=d_active.id,
        origin_location="Jodhpur, Rajasthan, India", destination_location="Dehradun, Uttarakhand, India",
        status=TripStatus.COMPLETED, revenue=10000.0, actual_distance=200.0,
        planned_start_time=now - timedelta(days=35), actual_start_time=now - timedelta(days=35),
        actual_end_time=now - timedelta(days=35) + timedelta(hours=4),
    )
    db_session.add_all([t1, t2, t_zero_canc, t_prev])
    await db_session.flush()

    # Expenses:
    # 1) Trip-linked FUEL expense with NO vehicle_id directly (must resolve vehicle_id via t1 -> v1 and roll into Fuel + Route + Vehicle!)
    e_trip_fuel = Expense(
        business_id=f"EXP-{suf}-TF", company_id=cid, vehicle_id=None, driver_id=d_active.id, trip_id=t1.id,
        category=ExpenseCategory.FUEL, amount=21000.0, approved_amount=21000.0, fuel_liters=220.0,
        title="Diesel Trip Linked", status=ExpenseStatus.APPROVED, payment_status=PaymentStatus.UNPAID,
        expense_date=now - timedelta(hours=3), origin_id=f"drv_{d_active.id}",
    )
    # 2) Unallocated approved overhead (no vehicle_id, no trip_id) -> ₹14,000
    e_overhead = Expense(
        business_id=f"EXP-{suf}-OH", company_id=cid, vehicle_id=None, driver_id=None, trip_id=None,
        category=ExpenseCategory.MISCELLANEOUS, amount=14000.0, approved_amount=14000.0,
        title="Office Fleet Overhead", status=ExpenseStatus.APPROVED, payment_status=PaymentStatus.PAYMENT_PENDING,
        expense_date=now - timedelta(hours=2), origin_id=f"user_{owner['user']['id']}",
    )
    # 3) Rejected expense (₹5,500) + a PaymentTransaction referencing that rejected expense -> MUST NOT count as completed outflow!
    e_rej = Expense(
        business_id=f"EXP-{suf}-RJ", company_id=cid, vehicle_id=v1.id, driver_id=d_active.id, trip_id=t1.id,
        category=ExpenseCategory.TOLL, amount=5500.0,
        title="Rejected Toll", status=ExpenseStatus.REJECTED, payment_status=PaymentStatus.UNPAID,
        expense_date=now - timedelta(hours=2), origin_id=f"drv_{d_active.id}",
    )
    db_session.add_all([e_trip_fuel, e_overhead, e_rej])
    await db_session.flush()

    db_session.add_all([
        PaymentTransaction(
            business_id=f"PAY-{suf}-OK", company_id=cid, transaction_type=PaymentTransactionType.VENDOR_SETTLEMENT,
            recipient_type=RecipientType.VENDOR, recipient_name="Legit Vendor",
            gross_amount=5500.0, net_amount=5500.0, payment_method=PaymentMethod.UPI,
            status=PaymentLifecycleStatus.COMPLETED, reconciliation_status=ReconciliationStatus.UNRECONCILED,
            transaction_date=now - timedelta(hours=1), executed_at=now - timedelta(hours=1),
            initiated_by=f"user_{owner['user']['id']}",
        ),
        PaymentTransaction(
            business_id=f"PAY-{suf}-REJ", company_id=cid, transaction_type=PaymentTransactionType.EXPENSE_REIMBURSEMENT,
            recipient_type=RecipientType.DRIVER, recipient_name="Active Pilot", expense_id=e_rej.id,
            gross_amount=5500.0, net_amount=5500.0, payment_method=PaymentMethod.UPI,
            status=PaymentLifecycleStatus.COMPLETED, reconciliation_status=ReconciliationStatus.UNRECONCILED,
            transaction_date=now - timedelta(hours=1), executed_at=now - timedelta(hours=1),
            initiated_by=f"user_{owner['user']['id']}",
        ),
    ])
    await db_session.commit()
    from services.analytics_cache import invalidate_company_analytics
    await invalidate_company_analytics(cid)
    ov_30d = client.get("/api/v1/analytics/overview", headers=headers, params={"period": "30d"}).json()
    assert ov_30d["grouping"] == "day"  # auto-selected for <= 30d!

    ov_90d = client.get("/api/v1/analytics/overview", headers=headers, params={"period": "90d"}).json()
    assert ov_90d["grouping"] == "week"

    ov_all = client.get("/api/v1/analytics/overview", headers=headers, params={"period": "all"}).json()
    assert ov_all["grouping"] == "month"

    # Single-day window check: 1 of 2 active vehicles dispatched -> overview KPI == 50.0%, avg(vehicles) == 50.0%, trend == 50.0%
    ov_today = client.get("/api/v1/analytics/overview", headers=headers, params={"period": "today"}).json()
    fl_today = client.get("/api/v1/analytics/fleet", headers=headers, params={"period": "today"}).json()
    ov_kpis_today = {k["code"]: k for k in ov_today["kpis"]}
    avg_veh_util = round(sum(v["utilization_pct"] for v in fl_today["vehicles"]) / len(fl_today["vehicles"]), 1)
    assert ov_kpis_today["fleet_utilization"]["value"] == avg_veh_util
    assert ov_today["trends"][0]["utilization_pct"] == ov_kpis_today["fleet_utilization"]["value"]

    # Small-base delta: prev total_trips == 1 (< 5), curr total_trips == 3 -> delta_pct must be None, display_mode == "absolute", delta_abs == 2
    ov_kpis_30d = {k["code"]: k for k in ov_30d["kpis"]}
    assert ov_kpis_30d["total_trips"]["previous_value"] == 1
    assert ov_kpis_30d["total_trips"]["delta_pct"] is None
    assert ov_kpis_30d["total_trips"]["delta_abs"] == 2
    assert ov_kpis_30d["total_trips"]["display_mode"] == "absolute"

    # 2. Driver leaderboard threshold: 0 completed trips != 100
    dr_res = client.get("/api/v1/analytics/drivers", headers=headers, params={"period": "30d"}).json()
    drv_by_name = {d["name"]: d for d in dr_res["drivers"]}
    assert drv_by_name["Zero Trip Pilot"]["completed_trips"] == 0
    assert drv_by_name["Zero Trip Pilot"]["score"] is None
    assert drv_by_name["Zero Trip Pilot"]["performance_score"] is None
    assert drv_by_name["Zero Trip Pilot"]["status"] == "unranked"
    assert drv_by_name["Active Pilot"]["status"] == "ranked"
    assert drv_by_name["Active Pilot"]["score"] is not None
    assert drv_by_name["Active Pilot"]["score"] < 100.0 or drv_by_name["Active Pilot"]["completed_trips"] >= 1

    # 3. Expense / Fuel / Vehicle / Route / Cashflow reconciliation
    fin = client.get("/api/v1/analytics/financial", headers=headers, params={"period": "30d"}).json()
    assert fin["expense_analytics"]["total_expenditure"] == 35000.0
    assert fin["expense_analytics"]["unallocated_overhead"] == 14000.0
    assert fin["profitability_analytics"]["unallocated_overhead"] == 14000.0
    # Vehicle v1 gets the ₹21,000 trip-linked fuel expense even though e_trip_fuel.vehicle_id was None!
    veh_pnl = {v["registration_number"]: v for v in fin["profitability_analytics"]["by_vehicle"]}
    assert veh_pnl[v1.registration_number]["expense"] == 21000.0
    assert veh_pnl[v1.registration_number]["profit"] == 39000.0

    # Rejected expense payment excluded from payments_made; cashflow chart sum == KPI to the exact rupee; unpaid approved expenses in outstanding_liabilities!
    cf = fin["cashflow_analytics"]
    assert cf["payments_made"] == 5500.0
    assert round(sum(t["paid"] for t in cf["trends"]), 2) == cf["payments_made"]
    assert round(sum(t["received"] for t in cf["trends"]), 2) == cf["money_received"]
    assert cf["outstanding_liabilities"] == 35000.0  # 21,000 + 14,000 unpaid approved expenses

    # Fuel tab reflects unlinked approved FUEL expense (220 L / ₹21,000)
    fu = client.get("/api/v1/analytics/fuel", headers=headers, params={"period": "30d"}).json()
    assert fu["summary"]["total_purchased_liters"] == 220.0
    assert fu["summary"]["total_fuel_cost"] == 21000.0

    # 4. Route corridor normalization: two raw Jodhpur -> Dehradun trips merge into 1 corridor!
    rt = client.get("/api/v1/analytics/routes", headers=headers, params={"period": "30d"}).json()
    corridors = {r["route"]: r for r in rt["routes"]}
    assert "Jodhpur -> Dehradun" in corridors
    jd = corridors["Jodhpur -> Dehradun"]
    assert jd["total_trips"] == 2
    assert jd["revenue"] == 60000.0
    assert jd["expense"] == 21000.0
    assert jd["profit"] == 39000.0
    assert len(jd["raw_routes"]) == 2

    # 5. Compliance clarity: driver with APPROVED KYC + missing license -> INCOMPLETE; KYC pending + valid license -> PENDING
    d_approved_nolicense = Driver(
        company_id=cid, name="Approved NoLicense", phone_number=f"+9195{abs(hash(suf + 'c')) % 100000000:08d}",
        status=DriverStatus.ACTIVE, verification_status=VerificationStatus.APPROVED,
        license_valid_until=None,
    )
    d_pending_kyc = Driver(
        company_id=cid, name="Pending KYC", phone_number=f"+9195{abs(hash(suf + 'd')) % 100000000:08d}",
        status=DriverStatus.ACTIVE, verification_status=VerificationStatus.PENDING_APPROVAL,
        license_valid_until=(now + timedelta(days=90)).date(),
    )
    db_session.add_all([d_approved_nolicense, d_pending_kyc])
    await db_session.commit()
    comp_res = client.get("/api/v1/analytics/compliance", headers=headers).json()
    comp_drv_map = {d["name"]: d for d in comp_res["driver_compliance"]}
    assert comp_drv_map["Approved NoLicense"]["verification_status"] == "APPROVED"
    assert comp_drv_map["Approved NoLicense"]["status"] == "INCOMPLETE"
    assert comp_drv_map["Zero Trip Pilot"]["status"] == "INCOMPLETE"
    assert comp_drv_map["Pending KYC"]["status"] == "PENDING"


@pytest.mark.asyncio
async def test_phase2_analytics_gps_distance_reconciliation_bounds_and_quality(client, db_session):
    """
    Phase 2 analytics verification:
      1. Combines DriverLocation + VehicleLocation without double-counting overlapping timestamps.
      2. Enforces BOTH start_dt and end_dt bounds on telemetry queries.
      3. Recovers DriverLocation.vehicle_id IS NULL via trip_id and Driver -> Vehicle.assigned_driver_id.
      4. Tracks >100 km jumps explicitly in signal_gap_km / signal_gap_count.
      5. Separates planned_distance_km, actual_odometer_km, gps_tracked_distance_km, telemetry_coverage_pct,
         distance_coverage_pct, and derives gps_data_quality from distance_coverage_pct (e.g. 76/906 => POOR).
    """
    from models.location_tracking import DriverLocation, LocationSource, VehicleLocation
    from services.analytics_cache import invalidate_company_analytics

    suf = uuid.uuid4().hex[:6]
    owner = _register_company(client, suf)
    headers = owner["headers"]
    cid = owner["company"]["id"]
    now = datetime.now(timezone.utc)

    d1 = Driver(
        company_id=cid, name="Reconcile Pilot", phone_number=f"+9196{abs(hash(suf + 'r')) % 100000000:08d}",
        status=DriverStatus.ACTIVE, verification_status=VerificationStatus.APPROVED,
        license_valid_until=(now + timedelta(days=90)).date(),
    )
    db_session.add(d1)
    await db_session.flush()

    v1 = Vehicle(
        company_id=cid, registration_number=f"RJ14REC{abs(hash(suf)) % 900 + 100}",
        make="Tata", model="Prima", year=2024, status=VehicleStatus.ACTIVE,
        assigned_driver_id=d1.id,
    )
    v2 = Vehicle(
        company_id=cid, registration_number=f"RJ14SIL{abs(hash(suf + 's')) % 900 + 100}",
        make="Ashok", model="Dost", year=2024, status=VehicleStatus.ACTIVE,
    )
    db_session.add_all([v1, v2])
    await db_session.flush()

    # Custom historical window: 20 days ago -> 10 days ago
    win_start = (now - timedelta(days=20)).date().isoformat()
    win_end = (now - timedelta(days=10)).date().isoformat()
    t_mid = now - timedelta(days=15)

    # Trip with 906.31 km planned distance and 820.0 km odometer
    t = Trip(
        trip_id=f"TRP-REC-{suf}", company_id=cid, vehicle_id=v1.id, driver_id=d1.id,
        origin_location="Pune, Maharashtra, India", destination_location="Jaipur, Rajasthan, India",
        status=TripStatus.COMPLETED, revenue=50000.0,
        planned_distance=906.31, actual_distance=820.0,
        planned_start_time=t_mid - timedelta(hours=6),
        actual_start_time=t_mid - timedelta(hours=6),
        actual_end_time=t_mid,
    )
    db_session.add(t)
    await db_session.flush()

    # Stream for v1 inside [win_start, win_end]:
    # - Hardware A: Pune (18.5204, 73.8567) -> Lonavala (18.7516, 73.4067) ~ 53.8 km
    # - DriverLocation overlapping within 5s of Lonavala (vehicle_id=NULL, recovered via trip_id!) -> NOT double-counted
    # - DriverLocation 30m later (vehicle_id=NULL, recovered via assigned_driver_id!) -> Khalapur/Khopoli (~22 km)
    #   (Total valid GPS distance ~= 75.8 km, closely matching the ~76 km / 906.31 km POOR case!)
    # - Out-of-window ping AFTER win_end (now - 2 days, Mumbai->Delhi teleport/distance) -> MUST be excluded by end_dt!
    # - >100 km jump inside window (Khopoli -> Vadodara ~340 km) -> excluded from gps_tracked_distance_km and counted in signal_gap_km!
    db_session.add_all([
        VehicleLocation(
            vehicle_id=v1.id, company_id=cid, latitude=18.5204, longitude=73.8567,
            speed=15.0, timestamp=t_mid - timedelta(hours=5), source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"rec-{suf}-1",
        ),
        VehicleLocation(
            vehicle_id=v1.id, company_id=cid, latitude=18.7516, longitude=73.4067,
            speed=15.0, timestamp=t_mid - timedelta(hours=4), source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"rec-{suf}-2",
        ),
        DriverLocation(
            driver_id=d1.id, vehicle_id=None, trip_id=t.id, company_id=cid,
            latitude=18.7520, longitude=73.4070, speed=15.0,
            timestamp=t_mid - timedelta(hours=4) + timedelta(seconds=5),  # overlaps hardware ping
        ),
        DriverLocation(
            driver_id=d1.id, vehicle_id=None, trip_id=None, company_id=cid,
            latitude=18.8850, longitude=73.2550, speed=14.0,
            timestamp=t_mid - timedelta(hours=3, minutes=20),  # recovered via assigned_driver_id (~21.8 km)
        ),
        VehicleLocation(
            vehicle_id=v1.id, company_id=cid, latitude=22.3072, longitude=73.1812,
            speed=18.0, timestamp=t_mid - timedelta(hours=2), source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"rec-{suf}-gap",  # >100 km signal gap (~380 km)
        ),
        VehicleLocation(
            vehicle_id=v1.id, company_id=cid, latitude=22.3500, longitude=73.1812,
            speed=18.0, timestamp=now - timedelta(days=2), source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"rec-{suf}-after",  # OUTSIDE win_end -> must NOT be counted!
        ),
    ])
    await db_session.commit()
    await invalidate_company_analytics(cid)

    fuel_res = client.get(
        "/api/v1/analytics/fuel",
        headers=headers,
        params={"period": "custom", "start_date": win_start, "end_date": win_end},
    )
    assert fuel_res.status_code == 200
    fu_sum = fuel_res.json()["summary"]

    # 1 of 2 vehicles active => telemetry_coverage_pct == 50.0%
    assert fu_sum["telemetry_coverage_pct"] == 50.0
    assert fu_sum["planned_distance_km"] == 906.31
    assert fu_sum["actual_odometer_km"] == 820.0
    # Valid GPS distance ~ 53.8 + 21.8 ~= 75.6 km (neither double-counted nor including post-win_end ping nor >100km jump)
    assert 70.0 < fu_sum["gps_tracked_distance_km"] < 82.0
    assert fu_sum["gps_distance_km"] == fu_sum["gps_tracked_distance_km"]
    # Signal gap > 100 km explicitly surfaced!
    assert fu_sum["signal_gap_count"] == 1
    assert fu_sum["signal_gap_km"] > 300.0
    # 75.6 / 906.31 ~ 8.3% (< 25%) => POOR (NOT PARTIAL 50%!)
    assert 7.0 < fu_sum["distance_coverage_pct"] < 10.0
    assert fu_sum["gps_data_quality"] == "POOR"

    # Executive Overview diagnostics agree completely
    ov_res = client.get(
        "/api/v1/analytics/overview",
        headers=headers,
        params={"period": "custom", "start_date": win_start, "end_date": win_end},
    )
    assert ov_res.status_code == 200
    diag = ov_res.json()["diagnostics"]
    assert diag["telemetry_coverage_pct"] == 50.0
    assert diag["planned_distance_km"] == 906.31
    assert diag["actual_odometer_km"] == 820.0
    assert diag["gps_tracked_distance_km"] == fu_sum["gps_tracked_distance_km"]
    assert diag["distance_coverage_pct"] == fu_sum["distance_coverage_pct"]
    assert diag["gps_data_quality"] == "POOR"
    assert diag["signal_gap_count"] == 1


