import uuid
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import text
from models.company import Company
from models.user import User, UserRole
from models.auth_session import AuthSession
from models.driver_domain import Driver, DriverStatus
from utils.security import create_access_token, hash_password


async def _seed_company_and_admin(db_session, company_name: str, email: str, role: UserRole = UserRole.COMPANY_ADMIN):
    mobile = f"+9198{uuid.uuid4().int % 100000000:08d}"
    comp = Company(
        company_name=company_name,
        owner_name=f"{company_name} Owner",
        mobile_number=mobile,
    )
    db_session.add(comp)
    await db_session.flush()

    user = User(
        company_id=comp.id,
        full_name=f"{company_name} User",
        mobile_number=f"+9199{uuid.uuid4().int % 100000000:08d}",
        email=email,
        password_hash=hash_password("Password123!"),
        role=role,
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    jti = f"jti_{uuid.uuid4().hex}"
    session_row = AuthSession(
        user_id=user.id,
        company_id=comp.id,
        session_jti=jti,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
    )
    db_session.add(session_row)
    await db_session.commit()
    await db_session.refresh(user)

    token = create_access_token(
        data={
            "sub": str(user.id),
            "company_id": comp.id,
            "role": role.value,
            "jti": jti,
        }
    )
    return comp, user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_vendor_lifecycle_validation_encryption_and_isolation(client, db_session):
    comp_a, _, headers_a = await _seed_company_and_admin(
        db_session, "Alpha Logistics", f"alpha_{uuid.uuid4().hex[:6]}@test.com"
    )
    comp_b, _, headers_b = await _seed_company_and_admin(
        db_session, "Beta Carriers", f"beta_{uuid.uuid4().hex[:6]}@test.com"
    )
    _, _, driver_headers_a = await _seed_company_and_admin(
        db_session, "Alpha Driver Org", f"drv_{uuid.uuid4().hex[:6]}@test.com", role=UserRole.DRIVER
    )

    valid_payload = {
        "legal_name": "Shri Balaji Fuel Station Pvt Ltd",
        "display_name": "Shri Balaji Fuels",
        "category": "FUEL_STATION",
        "contact_person": "Mahesh Sharma",
        "mobile_number": "+919876543210",
        "gstin": "07AAAAA0000A1Z5",
        "pan": "ABCDE1234F",
        "bank_account_holder": "Shri Balaji Fuel Station Pvt Ltd",
        "bank_account_number": "123456789012",
        "bank_name": "HDFC Bank",
        "bank_ifsc": "HDFC0001234",
        "upi_id": "balajifuels@hdfcbank",
    }

    # 1. RBAC Check: Driver cannot register vendor
    rbac_res = client.post("/api/v1/payments/vendors", json=valid_payload, headers=driver_headers_a)
    assert rbac_res.status_code == 403

    # 2. Validation Checks: GSTIN, PAN, IFSC, Bank Account, UPI, Mobile
    bad_gstin = {**valid_payload, "gstin": "INVALID"}
    assert client.post("/api/v1/payments/vendors", json=bad_gstin, headers=headers_a).status_code == 422

    bad_pan = {**valid_payload, "pan": "12345"}
    assert client.post("/api/v1/payments/vendors", json=bad_pan, headers=headers_a).status_code == 422

    bad_ifsc = {**valid_payload, "bank_ifsc": "BADIFSC"}
    assert client.post("/api/v1/payments/vendors", json=bad_ifsc, headers=headers_a).status_code == 422

    bad_acc = {**valid_payload, "bank_account_number": "123"}
    assert client.post("/api/v1/payments/vendors", json=bad_acc, headers=headers_a).status_code == 422

    bad_upi = {**valid_payload, "upi_id": "invalid-upi"}
    assert client.post("/api/v1/payments/vendors", json=bad_upi, headers=headers_a).status_code == 422

    bad_phone = {**valid_payload, "mobile_number": "12345"}
    assert client.post("/api/v1/payments/vendors", json=bad_phone, headers=headers_a).status_code == 422

    # 3. Successful Registration (POST /api/v1/payments/vendors)
    create_res = client.post("/api/v1/payments/vendors", json=valid_payload, headers=headers_a)
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    vendor_id = created["id"]

    # Check primitive enum serialization (no EnumClass prefix)
    assert created["category"] == "FUEL_STATION"
    assert created["kyc_status"] == "PENDING_VERIFICATION"

    # Never expose full bank account number; only masked
    assert "bank_account_number" not in created
    assert created["bank_account_masked"] == "••••9012"
    assert created["bank_account_holder"] == "Shri Balaji Fuel Station Pvt Ltd"

    # 4. Verify encrypted banking at rest in DB
    raw_row = (
        await db_session.execute(
            text("SELECT bank_account_number FROM vendors WHERE id = :vid"),
            {"vid": vendor_id},
        )
    ).first()
    assert raw_row is not None
    assert raw_row[0].startswith("enc:v1:")
    assert "123456789012" not in raw_row[0]

    # 5. Prevent duplicate registration within same company (GSTIN / PAN / Bank Account / Name)
    dup_res = client.post("/api/v1/payments/vendors", json=valid_payload, headers=headers_a)
    assert dup_res.status_code == 409

    # Different display_name & tax IDs, SAME bank account -> still blocked (decrypted duplicate check!)
    dup_acc_payload = {
        **valid_payload,
        "display_name": "Other Pump Name",
        "gstin": "08BBBBB1111B1Z2",
        "pan": "BBBBB1111B",
    }
    dup_acc_res = client.post("/api/v1/payments/vendors", json=dup_acc_payload, headers=headers_a)
    assert dup_acc_res.status_code == 409

    # 6. Tenant Isolation: Company B cannot see or mutate Company A's vendor, and CAN use same GSTIN independently
    list_b = client.get("/api/v1/payments/vendors", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json()["total"] == 0

    get_b = client.get(f"/api/v1/payments/vendors/{vendor_id}", headers=headers_b)
    assert get_b.status_code == 404

    patch_b = client.patch(f"/api/v1/payments/vendors/{vendor_id}", json={"city": "Jaipur"}, headers=headers_b)
    assert patch_b.status_code == 404

    # 7. GET list & detail
    list_a = client.get("/api/v1/payments/vendors", headers=headers_a)
    assert list_a.status_code == 200
    assert list_a.json()["total"] == 1

    get_a = client.get(f"/api/v1/payments/vendors/{vendor_id}", headers=headers_a)
    assert get_a.status_code == 200
    assert get_a.json()["id"] == vendor_id

    # 8. PATCH /api/v1/payments/vendors/{vendor_id}
    patch_a = client.patch(
        f"/api/v1/payments/vendors/{vendor_id}",
        json={"city": "Delhi", "contact_person": "Rakesh Verma"},
        headers=headers_a,
    )
    assert patch_a.status_code == 200
    assert patch_a.json()["city"] == "Delhi"
    assert patch_a.json()["contact_person"] == "Rakesh Verma"

    # 9. POST /api/v1/payments/vendors/{vendor_id}/verify
    verify_a = client.post(
        f"/api/v1/payments/vendors/{vendor_id}/verify",
        json={"status": "VERIFIED", "notes": "GSTIN verified"},
        headers=headers_a,
    )
    assert verify_a.status_code == 200
    assert verify_a.json()["kyc_status"] == "VERIFIED"

    # 10. POST /api/v1/payments/vendors/{vendor_id}/suspend
    suspend_a = client.post(
        f"/api/v1/payments/vendors/{vendor_id}/suspend?reason=Compliance+check",
        headers=headers_a,
    )
    assert suspend_a.status_code == 200
    assert suspend_a.json()["kyc_status"] == "SUSPENDED"
    assert suspend_a.json()["is_active"] is False


@pytest.mark.asyncio
async def test_payments_transactions_approvals_advances_and_analytics(client, db_session):
    comp, _, headers = await _seed_company_and_admin(
        db_session, "Vahan Fleet Co", f"vahan_{uuid.uuid4().hex[:6]}@test.com"
    )
    driver = Driver(
        name="Joginder Singh",
        phone_number=f"+9197{uuid.uuid4().int % 100000000:08d}",
        company_id=comp.id,
        status=DriverStatus.ACTIVE,
    )
    db_session.add(driver)
    await db_session.flush()

    # 1. Create Transaction
    tx_res = client.post(
        "/api/v1/payments/transactions",
        json={
            "transaction_type": "FUEL_PAYMENT",
            "recipient_type": "VENDOR",
            "recipient_name": "Indian Oil NH48",
            "gross_amount": 5000.0,
            "deductions": 100.0,
            "adjustments": 0.0,
            "payment_method": "UPI",
            "payment_reference": "UTR1122334455",
        },
        headers=headers,
    )
    assert tx_res.status_code == 201, tx_res.text
    tx = tx_res.json()
    assert tx["net_amount"] == 4900.0
    assert tx["transaction_type"] == "FUEL_PAYMENT"
    assert tx["payment_method"] == "UPI"
    assert tx["status"] == "COMPLETED"

    # 2. Get Transaction by ID
    tx_detail = client.get(f"/api/v1/payments/transactions/{tx['id']}", headers=headers)
    assert tx_detail.status_code == 200
    assert tx_detail.json()["business_id"] == tx["business_id"]

    # 3. Upload Proof
    proof_res = client.post(
        f"/api/v1/payments/transactions/{tx['id']}/proof",
        data={"proof_url": "https://cdn.example.com/receipt.pdf"},
        headers=headers,
    )
    assert proof_res.status_code == 200, proof_res.text
    assert proof_res.json()["verification_status"] == "UPLOADED"

    # 4. Payout Request -> Approve / Reject
    req_res = client.post(
        "/api/v1/payments/payouts",
        json={
            "request_type": "VENDOR_SETTLEMENT",
            "recipient_type": "VENDOR",
            "recipient_name": "Highway Tyres",
            "amount": 2500.0,
            "proposed_payment_method": "NEFT",
            "priority": "HIGH",
        },
        headers=headers,
    )
    assert req_res.status_code == 201
    req_id = req_res.json()["id"]

    appr_list = client.get("/api/v1/payments/approvals", headers=headers)
    assert appr_list.status_code == 200
    assert appr_list.json()["total"] == 1

    approve_res = client.post(f"/api/v1/payments/payouts/{req_id}/approve?payment_reference=NEFT999", headers=headers)
    assert approve_res.status_code == 200
    assert approve_res.json()["status"] == "EXECUTED"

    # 5. Driver Advance Issue & Settle
    adv_res = client.post(
        "/api/v1/payments/advances",
        json={"driver_id": driver.id, "amount": 3000.0, "purpose": "FUEL", "payment_method": "CASH"},
        headers=headers,
    )
    assert adv_res.status_code == 201, adv_res.text
    adv = adv_res.json()
    assert adv["remaining_balance"] == 3000.0
    assert adv["purpose"] == "FUEL"

    settle_res = client.post(
        f"/api/v1/payments/advances/{adv['id']}/settle",
        json={"settle_amount": 3000.0, "remarks": "Settled with bills"},
        headers=headers,
    )
    assert settle_res.status_code == 200
    assert settle_res.json()["status"] == "SETTLED"
    assert settle_res.json()["remaining_balance"] == 0.0

    # 6. Analytics check
    analytics_res = client.get("/api/v1/payments/analytics", headers=headers)
    assert analytics_res.status_code == 200
    analytics = analytics_res.json()
    assert analytics["disbursed_today"] >= 4900.0 + 2500.0 + 3000.0
    assert "UPI" in analytics["method_distribution"]
