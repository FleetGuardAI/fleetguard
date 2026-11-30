"""
Enterprise Expense Management System Tests
Validates unified authoritative expense lifecycle, multi-category dynamic models,
review approval/rejection workflows, zero double-counting, and analytics aggregation.
"""

import pytest
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession

from models.company import Company
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import (
    Expense, ExpenseCategory, ExpenseStatus, PaymentStatus, VerificationStatus
)
from repositories.expense_repository import ExpenseRepository
from schemas.expense_domain import (
    ExpenseCreateRequest, ExpenseApproveRequest, ExpenseRejectRequest,
    ExpensePaymentRecordRequest, ExpenseCorrectionRequest
)


@pytest.mark.asyncio
async def test_expense_lifecycle_and_authoritative_columns(db_session: AsyncSession):
    """
    Test full lifecycle of an expense claim:
    Creation -> Pending Review -> Partial Approval -> Payment Settlement.
    """
    now = datetime.now(timezone.utc)

    # 1. Setup Company, Vehicle, Driver
    company = Company(id=910, company_name="Navratan Logistics", owner_name="Navratan", mobile_number="+919876543210")
    db_session.add(company)
    await db_session.flush()

    vehicle = Vehicle(id=9101, registration_number="RJ14UF0089", company_id=910, status=VehicleStatus.ACTIVE)
    driver = Driver(id=9102, name="Joginder Singh", company_id=910, status=DriverStatus.ACTIVE)
    db_session.add_all([vehicle, driver])
    await db_session.flush()

    repo = ExpenseRepository(db_session)

    # 2. Create Fuel Expense Claim
    create_dto = ExpenseCreateRequest(
        title="Highway Fuel Refill at Indian Oil",
        category=ExpenseCategory.FUEL,
        amount=3500.0,
        description="Filled 35 Liters diesel on NH-48",
        vehicle_id=9101,
        driver_id=9102,
        expense_date=now,
        receipt_reference="https://storage.fleetguard.com/receipts/fuel_9101.jpg",
        expense_metadata={
            "liters": 35.0,
            "rate_per_liter": 100.0,
            "station": "IOCL NH-48",
            "is_full_tank": True
        }
    )

    created = await repo.create(
        create_dto,
        company_id=910,
        submitted_by=9102,
        initial_status=ExpenseStatus.SUBMITTED,
        initial_verify=VerificationStatus.AI_VERIFIED
    )

    assert created.id is not None
    assert created.business_id.startswith("exp_")
    assert created.status == ExpenseStatus.SUBMITTED
    assert created.payment_status == PaymentStatus.UNPAID
    assert created.verification_status == VerificationStatus.AI_VERIFIED
    assert created.amount == 3500.0
    assert created.approved_amount is None

    # 3. Search and Verify Joined Relations
    results, total_count = await repo.search(
        company_id=910,
        category="FUEL",
        query="Highway",
        limit=10,
        offset=0
    )

    assert total_count == 1
    assert len(results) == 1
    assert results[0].vehicle_plate == "RJ14UF0089"
    assert results[0].driver_name == "Joginder Singh"

    # 4. Partial Approval by Manager
    approve_dto = ExpenseApproveRequest(
        approved_amount=3200.0,
        reviewer_notes="Approved with ₹300 deduction for unauthorized toll snack bill included in receipt."
    )

    approved = await repo.approve(created.id, 910, reviewer_user_id=1, dto=approve_dto)

    assert approved is not None
    assert approved.status == ExpenseStatus.APPROVED
    assert approved.approved_amount == 3200.0
    assert approved.reviewer_notes == approve_dto.reviewer_notes
    assert approved.reviewed_by == 1
    assert approved.reviewed_at is not None
    # Payment status must remain UNPAID until explicitly paid
    assert approved.payment_status == PaymentStatus.UNPAID

    # 5. Record Payment
    pay_dto = ExpensePaymentRecordRequest(
        payment_reference="UTR-9988776655",
        payment_status=PaymentStatus.PAID,
        payment_method="BANK_TRANSFER",
        payment_notes="Paid via company HDFC current account."
    )

    paid = await repo.record_payment(created.id, 910, payer_user_id=1, dto=pay_dto)

    assert paid is not None
    assert paid.payment_status == PaymentStatus.PAID
    assert paid.payment_reference == "UTR-9988776655"
    assert paid.paid_by == 1
    assert paid.paid_at is not None

    # 6. Verify Analytics Aggregation
    analytics = await repo.get_analytics(company_id=910)

    assert analytics.total_claims_count == 1
    assert analytics.total_claimed_amount == 3500.0
    assert analytics.total_approved_amount == 3200.0
    assert analytics.total_paid_amount == 3200.0
    assert analytics.total_outstanding_amount == 0.0
    assert len(analytics.category_breakdowns) == 1
    assert analytics.category_breakdowns[0].category == "FUEL"
    assert analytics.category_breakdowns[0].total_claimed == 3500.0
    assert analytics.category_breakdowns[0].total_approved == 3200.0


@pytest.mark.asyncio
async def test_expense_rejection_workflow(db_session: AsyncSession):
    """
    Test rejection workflow requiring mandatory reason and preserving audit trail.
    """
    company = Company(id=920, company_name="Beta Freight", owner_name="Beta", mobile_number="+919876543220")
    db_session.add(company)
    await db_session.flush()

    repo = ExpenseRepository(db_session)

    create_dto = ExpenseCreateRequest(
        title="Unverified Toll Payment",
        category=ExpenseCategory.TOLL,
        amount=500.0,
        description="Toll paid at bypass",
    )

    created = await repo.create(create_dto, company_id=920, submitted_by=101)

    # Reject with reason
    reject_dto = ExpenseRejectRequest(
        rejection_reason="Receipt unreadable and no FASTag tag transaction found on portal."
    )

    rejected = await repo.reject(created.id, company_id=920, reviewer_user_id=1, dto=reject_dto)

    assert rejected is not None
    assert rejected.status == ExpenseStatus.REJECTED
    assert rejected.rejection_reason == reject_dto.rejection_reason
    assert rejected.reviewed_by == 1
    assert rejected.reviewed_at is not None
    assert rejected.approved_amount is None


@pytest.mark.asyncio
async def test_category_normalization_robustness(db_session: AsyncSession):
    """
    Verify that lowercase, mixed-case, and alias categories normalize cleanly to canonical enum.
    """
    assert ExpenseCategory.normalize("fuel") == ExpenseCategory.FUEL
    assert ExpenseCategory.normalize("Fuel") == ExpenseCategory.FUEL
    assert ExpenseCategory.normalize("repair") == ExpenseCategory.MAINTENANCE
    assert ExpenseCategory.normalize("maintenance") == ExpenseCategory.MAINTENANCE
    assert ExpenseCategory.normalize("fastag") == ExpenseCategory.TOLL
    assert ExpenseCategory.normalize("challan") == ExpenseCategory.FINE
    assert ExpenseCategory.normalize("driver_allowance") == ExpenseCategory.FOOD
    assert ExpenseCategory.normalize("food") == ExpenseCategory.FOOD
    assert ExpenseCategory.normalize("lodging") == ExpenseCategory.ACCOMMODATION
    assert ExpenseCategory.normalize("unknown_random_cat") == ExpenseCategory.MISCELLANEOUS
