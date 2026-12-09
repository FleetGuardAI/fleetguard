"""
Enterprise Expense Management System Tests
Validates unified authoritative expense lifecycle, multi-category dynamic models,
review approval/rejection workflows, zero double-counting, and analytics aggregation.
"""

import uuid
import pytest
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession

from models.company import Company
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import (
    ExpenseCategory, ExpenseStatus, PaymentStatus
)
from repositories.expense_repository import ExpenseRepository
from routers.expense_domain import (
    create_expense_claim,
    approve_expense_claim,
    record_expense_payment,
    reject_expense_claim,
    get_expense_analytics,
)
from schemas.expense_domain import (
    ExpenseCreateRequest, ExpenseApproveRequest, ExpenseRejectRequest,
    ExpensePaymentRecordRequest,
)


@pytest.mark.asyncio
async def test_expense_lifecycle_and_authoritative_columns(db_session: AsyncSession):
    """
    Test full lifecycle of an expense claim:
    Creation -> Pending Review -> Partial Approval -> Payment Settlement -> Analytics.
    """
    now = datetime.now(timezone.utc)
    suffix = uuid.uuid4().hex[:6]

    # 1. Setup Company, Manager User, Vehicle, Driver
    company = Company(
        company_name=f"Navratan Logistics {suffix}",
        owner_name="Navratan",
        mobile_number=f"+919876{uuid.uuid4().int % 1000000:06d}",
    )
    db_session.add(company)
    await db_session.flush()

    submitter = User(
        company_id=company.id,
        full_name="Navratan Dispatcher",
        mobile_number=f"+919873{uuid.uuid4().int % 1000000:06d}",
        email=f"disp_{suffix}@navratan.test",
        password_hash="hashed_test_password",
        role=UserRole.DISPATCHER,
    )
    manager = User(
        company_id=company.id,
        full_name="Navratan Manager",
        mobile_number=f"+919875{uuid.uuid4().int % 1000000:06d}",
        email=f"mgr_{suffix}@navratan.test",
        password_hash="hashed_test_password",
        role=UserRole.FLEET_MANAGER,
    )
    vehicle = Vehicle(
        registration_number=f"RJ14UF{suffix.upper()}",
        company_id=company.id,
        status=VehicleStatus.ACTIVE,
    )
    driver = Driver(
        name="Joginder Singh",
        phone_number=f"+919811{uuid.uuid4().int % 1000000:06d}",
        company_id=company.id,
        status=DriverStatus.ACTIVE,
    )
    db_session.add_all([submitter, manager, vehicle, driver])
    await db_session.flush()

    repo = ExpenseRepository(db_session)

    # 2. Create Fuel Expense Claim via Authoritative Endpoint
    create_dto = ExpenseCreateRequest(
        title="Highway Fuel Refill at Indian Oil",
        category="FUEL",
        amount=3500.0,
        description="Filled 35 Liters diesel on NH-48",
        vehicle_id=vehicle.id,
        driver_id=driver.id,
        expense_date=now,
        fuel_liters=35.0,
        price_per_liter=100.0,
        fuel_station="IOCL NH-48",
        is_full_tank=True,
        receipt_reference="https://storage.fleetguard.com/receipts/fuel_9101.jpg",
        expense_metadata={
            "liters": 35.0,
            "rate_per_liter": 100.0,
            "station": "IOCL NH-48",
            "is_full_tank": True,
        },
    )

    created = await create_expense_claim(payload=create_dto, db=db_session, current_user=submitter)

    assert created.id is not None
    assert created.business_id.startswith("EXP-")
    assert created.status == ExpenseStatus.PENDING.value
    assert created.payment_status == PaymentStatus.UNPAID.value
    assert created.amount == 3500.0
    assert created.approved_amount is None

    # 3. Search and Verify Joined Relations via ExpenseRepository
    rows, total_count = await repo.search_expenses_with_details(
        company_id=company.id,
        category="FUEL",
        search="Highway",
        limit=10,
        offset=0,
    )

    assert total_count == 1
    assert len(rows) == 1
    exp_row, vehicle_plate, driver_name = rows[0]
    assert exp_row.operational_event_id is not None
    assert vehicle_plate == vehicle.registration_number
    assert driver_name == "Joginder Singh"

    # 4. Partial Approval by Manager
    approve_dto = ExpenseApproveRequest(
        approved_amount=3200.0,
        reviewer_notes="Approved with ₹300 deduction for unauthorized toll snack bill included in receipt.",
    )

    approved = await approve_expense_claim(
        expense_id=created.id,
        payload=approve_dto,
        db=db_session,
        current_user=manager,
    )

    assert approved is not None
    assert approved.status == ExpenseStatus.APPROVED.value
    assert approved.approved_amount == 3200.0
    assert approved.reviewer_notes == approve_dto.reviewer_notes
    assert approved.reviewed_by == str(manager.id)
    assert approved.reviewed_at is not None
    # Payment status advances to PAYMENT_PENDING (queued for payout, not yet PAID)
    assert approved.payment_status == PaymentStatus.PAYMENT_PENDING.value

    # 5. Record Payment
    pay_dto = ExpensePaymentRecordRequest(
        payment_reference="UTR-9988776655",
        payment_status="PAID",
        paid_amount=3200.0,
    )

    paid = await record_expense_payment(
        expense_id=created.id,
        payload=pay_dto,
        db=db_session,
        current_user=manager,
    )

    assert paid is not None
    assert paid.payment_status == PaymentStatus.PAID.value
    assert paid.payment_reference == "UTR-9988776655"
    assert paid.paid_by == str(manager.id)
    assert paid.paid_at is not None

    # 6. Verify Analytics Aggregation
    analytics = await get_expense_analytics(
        start_date=None,
        end_date=None,
        status=None,
        db=db_session,
        current_user=manager,
    )

    assert analytics.total_claims_count == 1
    assert analytics.total_claimed == 3500.0
    assert analytics.total_approved == 3200.0
    assert analytics.total_paid == 3200.0
    assert analytics.total_outstanding_payments == 0.0
    assert len(analytics.category_breakdown) == 1
    assert analytics.category_breakdown[0].category == "FUEL"
    assert analytics.category_breakdown[0].total_amount == 3200.0


@pytest.mark.asyncio
async def test_expense_rejection_workflow(db_session: AsyncSession):
    """
    Test rejection workflow requiring mandatory reason and preserving audit trail.
    """
    suffix = uuid.uuid4().hex[:6]
    company = Company(
        company_name=f"Beta Freight {suffix}",
        owner_name="Beta",
        mobile_number=f"+919877{uuid.uuid4().int % 1000000:06d}",
    )
    db_session.add(company)
    await db_session.flush()

    manager = User(
        company_id=company.id,
        full_name="Beta Manager",
        mobile_number=f"+919874{uuid.uuid4().int % 1000000:06d}",
        email=f"mgr_{suffix}@beta.test",
        password_hash="hashed_test_password",
        role=UserRole.FLEET_MANAGER,
    )
    db_session.add(manager)
    await db_session.flush()

    create_dto = ExpenseCreateRequest(
        title="Unverified Toll Payment",
        category="TOLL",
        amount=500.0,
        description="Toll paid at bypass",
    )

    created = await create_expense_claim(payload=create_dto, db=db_session, current_user=manager)

    # Reject with reason
    reject_dto = ExpenseRejectRequest(
        rejection_reason="Receipt unreadable and no FASTag tag transaction found on portal."
    )

    rejected = await reject_expense_claim(
        expense_id=created.id,
        payload=reject_dto,
        db=db_session,
        current_user=manager,
    )

    assert rejected is not None
    assert rejected.status == ExpenseStatus.REJECTED.value
    assert rejected.rejection_reason == reject_dto.rejection_reason
    assert rejected.reviewed_by == str(manager.id)
    assert rejected.reviewed_at is not None
    assert rejected.approved_amount is None


@pytest.mark.asyncio
async def test_category_normalization_robustness(db_session: AsyncSession):
    """
    Verify that lowercase, mixed-case, and alias categories normalize cleanly to canonical enum.
    """
    assert ExpenseCategory.normalize("fuel") == ExpenseCategory.FUEL
    assert ExpenseCategory.normalize("Fuel") == ExpenseCategory.FUEL
    assert ExpenseCategory.normalize("repair") == ExpenseCategory.REPAIR
    assert ExpenseCategory.normalize("repairs") == ExpenseCategory.REPAIR
    assert ExpenseCategory.normalize("maintenance") == ExpenseCategory.MAINTENANCE
    assert ExpenseCategory.normalize("fastag") == ExpenseCategory.TOLL
    assert ExpenseCategory.normalize("challan") == ExpenseCategory.FINE
    assert ExpenseCategory.normalize("allowance") == ExpenseCategory.ALLOWANCE
    assert ExpenseCategory.normalize("food") == ExpenseCategory.FOOD_ALLOWANCE
    assert ExpenseCategory.normalize("misc") == ExpenseCategory.MISCELLANEOUS
    assert ExpenseCategory.normalize("unknown_random_cat") == ExpenseCategory.OTHER
