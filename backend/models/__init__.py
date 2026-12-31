"""
FleetGuard ORM Models Package.
Import all models here so Base.metadata picks them up for table creation.

Import ORDER matters:
  - Company must be imported before User (FK dependency).
  - Auth models are imported first so tenant FK is always resolvable.
"""

# --- Auth / Tenant Models (import first — other models will FK to these) ---
from models.company import Company
from models.subscription_domain import (
    SubscriptionPlan,
    CompanySubscription,
    SubscriptionHistory,
    SubscriptionRequest,
    SubscriptionStatus,
    SubscriptionRequestStatus,
    GoogleSheetSyncStatus,
)
from models.company_intelligence_config import CompanyIntelligenceConfig
from models.user import User
from models.iam_domain import (
    Department,
    RbacPermission,
    TenantRole,
    TenantRolePermission,
    UserRoleAssignment,
    UserPermissionOverride,
    UserInvitation,
    IamAuditLog,
    SecurityAlert,
    AuditRetentionPolicy,
)
from models.auth_session import AuthSession
from models.password_reset_token import PasswordResetToken
from models.owner_pairing_token import OwnerPairingToken
from models.otp_transaction import OTPTransaction

# --- Fleet Models ---
from models.vehicle_domain import Vehicle
from models.driver_domain import Driver, VerificationStatus, DutyStatus
from models.driver_qualification import DriverQualification, QualificationType, LicenseClass, QualificationVerificationStatus
from models.trip_domain import Trip
from models.route_domain import (
    RouteVersion, RouteDeviationEvent, RouteType, RouteVersionStatus,
    DeviationStatus, DeviationSeverity, ObstructionReason
)
from models.maintenance_domain import (
    MaintenanceRecord, MaintenanceTask, MaintenancePart, MaintenanceLabour,
    MaintenanceDocument, SparePart, SparePartMovement, MaintenanceSchedule,
    BreakdownTicket, MaintenanceAuditLog
)
from models.tyre_domain import Tyre, TyreLifecycleRecord
from models.asset_domain import (
    Asset, AssetHistory, AssetOperationalStatus, AssetHistoryCategory,
    GPSProviderAccount, ConnectionStatus, ConnectionType
)
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.ticket import Ticket
from models.fuel_log import FuelLog
from models.fuel_domain import FuelTransaction, FuelState
from models.operational_event import OperationalEvent
from models.evidence import Evidence
#from models.assignment_domain import DriverAssignment
from models.processing_record import ProcessingRecord
from models.processed_event import ProcessedEvent
from models.outbox_event import OutboxEvent, OutboxStatus

# --- Document Intelligence ---
from models.document import Document, DocumentExpiryConfig, DocumentExpiryAlert
from models.compliance_alert import ComplianceAlert
from models.staged_upload import StagedUpload
from models.permit_entity import PermitEntity

# --- FIE ---
from models.derived_fuel_metrics import DerivedFuelMetric
from models.entity_baseline import EntityBaseline
from models.fuel_anomaly import FuelAnomaly
from models.fuel_financial_impact import FuelFinancialImpact
from models.fuel_root_cause import FuelRootCauseAnalysis, FuelRootCauseEvidence

# --- Driver App Models ---
from models.fleet_invite import FleetInvite
from models.driver_invite import DriverInvite
from models.driver_fleet_transfer import DriverFleetTransfer, TransferStatus
from models.location_tracking import DriverLocation, LocationAlert
from models.geocode_cache import GeocodeCache
from models.vehicle_inspection import VehicleInspection
from models.proof_of_delivery import ProofOfDelivery
from models.emergency import EmergencyAlert
from models.driver_wallet import WalletTransaction
from models.trip_start_selfie import TripStartSelfie

# --- Payments, Settlements, Vendors & Financial Domain ---
from models.payment_domain import (
    Vendor, VendorCategory, VendorKycStatus,
    PaymentTransaction, PaymentTransactionType, RecipientType, PaymentMethod,
    PaymentLifecycleStatus, ReconciliationStatus, ProofVerificationStatus,
    PayoutRequest, DriverAdvance, AdvancePurpose, AdvanceStatus,
    PaymentProofDocument, ReconciliationRecord, FinancialLedgerEntry
)

# --- Owner App ---
from models.notification import Notification, NotificationCategory

# --- Admin & Support (Internal) ---
from models.admin_domain import (
    AdminRole,
    Permission,
    AdminRolePermission,
    AdminUser,
    AdminInvitation,
    AdminAuditLog,
    AdminNotification,
    RevokedAdminToken,
)
from models.support_domain import SupportTicket, SupportTicketMessage, SupportTicketAttachment, PasswordResetRequestAdmin
# --- Copilot History & Memory ---
from models.conversation import Conversation, ConversationMessage
from models.operational_memory import FindingResolution
from models.approval_queue import CopilotApprovalQueueItem
from models.whatsapp_event_log import WhatsAppEventLog
from models.telemetry_dlq import TelemetryDeadLetterItem
from models.ulip import ULIPVerificationRecord, FastagTollTransaction
from models.analytics_reports import (
    SavedReportConfig,
    ScheduledReport,
    GeneratedReport,
    ReportDeliveryLog,
)

__all__ = [
    # Copilot
    "Conversation",
    "ConversationMessage",
    "FindingResolution",
    "CopilotApprovalQueueItem",
    "TelemetryDeadLetterItem",
    "ULIPVerificationRecord",
    "FastagTollTransaction",
    # Auth
    "Company",
    "CompanyIntelligenceConfig",
    "User",
    "IamAuditLog",
    "SecurityAlert",
    "AuditRetentionPolicy",
    "AuthSession",
    "PasswordResetToken",
    "OwnerPairingToken",
    # Fleet
    "Vehicle",
    "Driver",
    "VerificationStatus",
    "DutyStatus",
    "DriverQualification",
    "QualificationType",
    "LicenseClass",
    "QualificationVerificationStatus",
    "Trip",
    "MaintenanceRecord",
    "MaintenanceTask",
    "MaintenancePart",
    "MaintenanceLabour",
    "MaintenanceDocument",
    "SparePart",
    "SparePartMovement",
    "MaintenanceSchedule",
    "BreakdownTicket",
    "MaintenanceAuditLog",
    "Tyre",
    "TyreLifecycleRecord",
    "Asset",
    "AssetHistory",
    "Expense",
    "Ticket",
    "FuelLog",
    # Event-Driven Architecture
    "OperationalEvent",
    "Evidence",
    "ProcessingRecord",
    "ProcessedEvent",
    "OutboxEvent",
    "OutboxStatus",
    # Document Intelligence
    "Document",
    "StagedUpload",
    # FIE
    "DerivedFuelMetric",
    "EntityBaseline",
    "FuelAnomaly",
    "FuelFinancialImpact",
    "FuelRootCauseAnalysis",
    "FuelRootCauseEvidence",
    # Driver App
    "FleetInvite",
    "DriverInvite",
    "DriverFleetTransfer",
    "TransferStatus",
    "DriverLocation",
    "LocationAlert",
    "GeocodeCache",
    "VehicleInspection",
    "ProofOfDelivery",
    "EmergencyAlert",
    "WalletTransaction",
    "TripStartSelfie",
    "RouteVersion",
    "RouteDeviationEvent",
    "RouteType",
    "RouteVersionStatus",
    "DeviationStatus",
    "DeviationSeverity",
    "ObstructionReason",
    "Notification",
    # Document Intelligence
    "Document",
    "ComplianceAlert",
    "StagedUpload",
    "DocumentExpiryConfig",
    "DocumentExpiryAlert",
    "PermitEntity",
    # Admin & Support
    "AdminRole",
    "Permission",
    "AdminRolePermission",
    "AdminUser",
    "AdminAuditLog",
    "AdminNotification",
    "RevokedAdminToken",
    "SupportTicket",
    "SupportTicketMessage",
    "SupportTicketAttachment",
    "PasswordResetRequestAdmin",
    # Reports & Analytics
    "SavedReportConfig",
    "ScheduledReport",
    "GeneratedReport",
    "ReportDeliveryLog",
]
