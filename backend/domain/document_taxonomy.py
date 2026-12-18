"""
FleetGuard — Centralized Document Taxonomy & Classification Rules

Single source of truth for:
1. Document storage/UI groups across trips, drivers, vehicles, and corporate permits.
2. Strict separation between permanent Driver identity/onboarding documents and
   trip-specific artifacts (LR, POD, signatures, delivery photos, invoices, challans).
3. Supported server-side PDF template identifiers and storage path mapping.
"""

from typing import Optional

# Canonical Trip Document Groups matching the Trip Details UI tabs/sections
TRIP_DOCUMENT_GROUPS = (
    "DISPATCH",
    "FINANCIAL",
    "DRIVER",
    "LOADING",
    "DELIVERY",
    "COMPLIANCE",
)

# Permanent driver onboarding / KYC / compliance document categories
PERMANENT_DRIVER_CATEGORIES = frozenset({
    "AADHAAR",
    "AADHAAR_CARD",
    "AADHAAR_FRONT",
    "AADHAAR_BACK",
    "DRIVING_LICENSE",
    "LICENSE_FRONT",
    "LICENSE_BACK",
    "DL",
    "SELFIE",
    "DRIVER_SELFIE",
    "PAN",
    "PAN_CARD",
    "PASSPORT",
    "VOTER_ID",
    "MEDICAL_FITNESS",
    "MEDICAL_FITNESS_CERTIFICATE",
    "POLICE_VERIFICATION",
    "AGREEMENT",
    "DRIVER_AGREEMENT",
    "OTHER",
})

# Categories strictly belonging to a Trip (MUST NEVER appear in permanent Driver Documents)
TRIP_ONLY_CATEGORIES = frozenset({
    "LR",
    "LORRY_RECEIPT",
    "LR_PDF",
    "DISPATCH_CHALLAN",
    "DELIVERY_CHALLAN",
    "CHALLAN",
    "DRIVER_TRIP_SHEET",
    "TRIP_SHEET",
    "FREIGHT_INVOICE",
    "TAX_INVOICE",
    "INVOICE",
    "RECEIPT",
    "EXPENSE_REPORT",
    "TRIP_SELFIE",
    "DRIVER_SIGNATURE",
    "SIGNATURE",
    "RECEIVER_SIGNATURE",
    "CUSTOMER_SIGNATURE",
    "POD",
    "POD_CERTIFICATE",
    "POD_PDF",
    "PROOF_OF_DELIVERY",
    "POD_PHOTO",
    "DELIVERY_PHOTO",
    "DELIVERY_PHOTOS",
    "LOADING_PHOTO",
    "LOADING_PHOTOS",
    "UNLOADING_PHOTO",
    "LOADING_REPORT",
    "LOADING_UNLOADING_REPORT",
    "TRIP_SUMMARY",
    "EWAY_BILL",
    "E_WAY_BILL",
    "TRIP_VEHICLE_ATTACHMENT",
    "VEHICLE_ATTACHMENT",
    "TRIP_COMPLIANCE",
    "TRIP_DOCUMENT",
})

# Canonical PDF template keys supported by PdfGenerationService
PDF_TEMPLATE_ALIASES = {
    "LR": "LORRY_RECEIPT",
    "LORRY_RECEIPT": "LORRY_RECEIPT",
    "LR_PDF": "LORRY_RECEIPT",
    "DELIVERY_CHALLAN": "DELIVERY_CHALLAN",
    "DISPATCH_CHALLAN": "DELIVERY_CHALLAN",
    "CHALLAN": "DELIVERY_CHALLAN",
    "TAX_INVOICE": "FREIGHT_INVOICE",
    "FREIGHT_INVOICE": "FREIGHT_INVOICE",
    "POD": "POD_CERTIFICATE",
    "POD_CERTIFICATE": "POD_CERTIFICATE",
    "POD_PDF": "POD_CERTIFICATE",
    "PROOF_OF_DELIVERY": "POD_CERTIFICATE",
    "TRIP_SUMMARY": "TRIP_SUMMARY",
    "LOADING_REPORT": "LOADING_UNLOADING_REPORT",
    "LOADING_UNLOADING_REPORT": "LOADING_UNLOADING_REPORT",
    "EXPENSE_REPORT": "EXPENSE_REPORT",
    "DRIVER_TRIP_SHEET": "DRIVER_TRIP_SHEET",
    "TRIP_SHEET": "DRIVER_TRIP_SHEET",
}

TEMPLATE_TO_DOCUMENT_CATEGORY = {
    "LORRY_RECEIPT": "LR",
    "DELIVERY_CHALLAN": "DISPATCH_CHALLAN",
    "FREIGHT_INVOICE": "FREIGHT_INVOICE",
    "POD_CERTIFICATE": "POD_CERTIFICATE",
    "TRIP_SUMMARY": "TRIP_SUMMARY",
    "LOADING_UNLOADING_REPORT": "LOADING_UNLOADING_REPORT",
    "EXPENSE_REPORT": "EXPENSE_REPORT",
    "DRIVER_TRIP_SHEET": "DRIVER_TRIP_SHEET",
}

TEMPLATE_DEFAULT_NAMES = {
    "LORRY_RECEIPT": "Lorry Receipt (LR)",
    "DELIVERY_CHALLAN": "Delivery Challan",
    "FREIGHT_INVOICE": "Tax / Freight Invoice",
    "POD_CERTIFICATE": "Proof of Delivery (POD)",
    "TRIP_SUMMARY": "Trip Summary Report",
    "LOADING_UNLOADING_REPORT": "Loading & Unloading Report",
    "EXPENSE_REPORT": "Trip Expense Report",
    "DRIVER_TRIP_SHEET": "Driver Trip Sheet",
}

_CATEGORY_TO_TRIP_GROUP = {
    "LR": "DISPATCH",
    "LORRY_RECEIPT": "DISPATCH",
    "LR_PDF": "DISPATCH",
    "DISPATCH_CHALLAN": "DISPATCH",
    "DELIVERY_CHALLAN": "DISPATCH",
    "CHALLAN": "DISPATCH",
    "DRIVER_TRIP_SHEET": "DISPATCH",
    "TRIP_SHEET": "DISPATCH",
    "FREIGHT_INVOICE": "FINANCIAL",
    "TAX_INVOICE": "FINANCIAL",
    "EXPENSE_REPORT": "FINANCIAL",
    "INVOICE": "FINANCIAL",
    "RECEIPT": "FINANCIAL",
    "TRIP_SELFIE": "DRIVER",
    "DRIVER_SIGNATURE": "DRIVER",
    "LOADING_PHOTO": "LOADING",
    "LOADING_PHOTOS": "LOADING",
    "UNLOADING_PHOTO": "LOADING",
    "LOADING_REPORT": "LOADING",
    "LOADING_UNLOADING_REPORT": "LOADING",
    "POD": "DELIVERY",
    "POD_CERTIFICATE": "DELIVERY",
    "POD_PDF": "DELIVERY",
    "PROOF_OF_DELIVERY": "DELIVERY",
    "RECEIVER_SIGNATURE": "DELIVERY",
    "CUSTOMER_SIGNATURE": "DELIVERY",
    "SIGNATURE": "DELIVERY",
    "POD_PHOTO": "DELIVERY",
    "DELIVERY_PHOTO": "DELIVERY",
    "DELIVERY_PHOTOS": "DELIVERY",
    "TRIP_SUMMARY": "DELIVERY",
    "EWAY_BILL": "COMPLIANCE",
    "E_WAY_BILL": "COMPLIANCE",
    "TRIP_VEHICLE_ATTACHMENT": "COMPLIANCE",
    "VEHICLE_ATTACHMENT": "COMPLIANCE",
    "TRIP_COMPLIANCE": "COMPLIANCE",
    "TRIP_DOCUMENT": "COMPLIANCE",
    "OTHER": "COMPLIANCE",
}

_GROUP_TO_STORAGE_SUBDIR = {
    "DISPATCH": "dispatch",
    "FINANCIAL": "financial",
    "DRIVER": "driver",
    "LOADING": "loading",
    "DELIVERY": "delivery",
    "COMPLIANCE": "compliance",
}


def normalize_category_token(category: Optional[str]) -> str:
    """Normalize arbitrary user/legacy category string into UPPER_SNAKE_CASE."""
    if not category:
        return ""
    cleaned = str(category).strip().upper()
    for ch in ("-", " ", "/", "&"):
        cleaned = cleaned.replace(ch, "_")
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned.strip("_")


def is_trip_specific_category(category: Optional[str]) -> bool:
    """Return True if the category represents a trip-scoped artifact."""
    norm = normalize_category_token(category)
    return norm in TRIP_ONLY_CATEGORIES


def is_permanent_driver_category(category: Optional[str]) -> bool:
    """Return True if category is an allowed permanent driver identity/KYC category."""
    norm = normalize_category_token(category)
    if not norm or norm in TRIP_ONLY_CATEGORIES:
        return False
    return norm in PERMANENT_DRIVER_CATEGORIES or norm not in TRIP_ONLY_CATEGORIES


def resolve_trip_group(category: Optional[str]) -> str:
    """Map a trip document category to one of the 6 UI/storage document groups."""
    norm = normalize_category_token(category)
    if norm in _CATEGORY_TO_TRIP_GROUP:
        return _CATEGORY_TO_TRIP_GROUP[norm]
    if "INVOICE" in norm or "EXPENSE" in norm or "RECEIPT" in norm:
        return "FINANCIAL"
    if "LOAD" in norm or "UNLOAD" in norm:
        return "LOADING"
    if "POD" in norm or "DELIVER" in norm or "RECEIVER" in norm or "SIGNATURE" in norm:
        return "DELIVERY"
    if "LR" in norm or "CHALLAN" in norm or "DISPATCH" in norm or "SHEET" in norm:
        return "DISPATCH"
    if "SELFIE" in norm:
        return "DRIVER"
    return "COMPLIANCE"


def resolve_document_group(target_type: Optional[str], category: Optional[str]) -> str:
    """Determine normalized document_group for any entity type."""
    t = (target_type or "").strip().upper()
    if t == "TRIP":
        return resolve_trip_group(category)
    if t == "DRIVER":
        norm = normalize_category_token(category)
        if norm in ("AADHAAR", "AADHAAR_CARD", "AADHAAR_FRONT", "AADHAAR_BACK", "PAN", "PAN_CARD", "PASSPORT", "VOTER_ID", "DRIVING_LICENSE", "LICENSE_FRONT", "LICENSE_BACK"):
            return "IDENTITY"
        return "ONBOARDING"
    if t == "VEHICLE":
        norm = normalize_category_token(category)
        if "INSURANCE" in norm:
            return "INSURANCE"
        if "PERMIT" in norm:
            return "PERMITS"
        return "REGISTRATION"
    if t in ("PERMIT", "PERMIT_ENTITY", "COMPANY"):
        return "COMPANY_PERMIT"
    return "GENERAL"


def resolve_storage_folder(
    target_type: Optional[str],
    target_id: Optional[str] = None,
    category: Optional[str] = None,
    is_generated: bool = False,
) -> str:
    """
    Build clean tenant-relative logical storage folder (company_<id> prefix added by StorageService).
    Example outputs:
      trips/42/generated-pdfs
      trips/42/delivery
      drivers/15/identity
      vehicles/8/insurance
    """
    t = (target_type or "").strip().upper()
    tid = str(target_id).strip() if target_id else "unassigned"

    if t == "TRIP":
        if is_generated:
            return f"trips/{tid}/generated-pdfs"
        group = resolve_trip_group(category)
        norm = normalize_category_token(category)
        if "SIGNATURE" in norm:
            return f"trips/{tid}/signatures"
        subdir = _GROUP_TO_STORAGE_SUBDIR.get(group, "compliance")
        return f"trips/{tid}/{subdir}"

    if t == "DRIVER":
        group = resolve_document_group("DRIVER", category)
        subdir = "identity" if group == "IDENTITY" else "onboarding"
        return f"drivers/{tid}/{subdir}"

    if t == "VEHICLE":
        norm = normalize_category_token(category)
        if "INSURANCE" in norm:
            subdir = "insurance"
        elif "PERMIT" in norm:
            subdir = "permits"
        else:
            subdir = "registration"
        return f"vehicles/{tid}/{subdir}"

    if t in ("PERMIT", "PERMIT_ENTITY", "COMPANY"):
        return f"permits/{tid}"

    return "documents"


def canonicalize_pdf_template(template_type: str) -> Optional[str]:
    """Resolve user/API template alias to one of the 8 canonical template names."""
    norm = normalize_category_token(template_type)
    return PDF_TEMPLATE_ALIASES.get(norm)
