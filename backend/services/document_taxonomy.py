"""
FleetGuard — Document Taxonomy Service Compatibility Facade.

Canonical pure taxonomy rules live in `domain.document_taxonomy` so lower-level
layers (repositories, infrastructure) can depend on them without importing the
`services` package. Re-exported here for backward compatibility.
"""

from domain.document_taxonomy import (
    PDF_TEMPLATE_ALIASES,
    PERMANENT_DRIVER_CATEGORIES,
    TEMPLATE_DEFAULT_NAMES,
    TEMPLATE_TO_DOCUMENT_CATEGORY,
    TRIP_DOCUMENT_GROUPS,
    TRIP_ONLY_CATEGORIES,
    _CATEGORY_TO_TRIP_GROUP,
    _GROUP_TO_STORAGE_SUBDIR,
    canonicalize_pdf_template,
    is_permanent_driver_category,
    is_trip_specific_category,
    normalize_category_token,
    resolve_document_group,
    resolve_storage_folder,
    resolve_trip_group,
)

__all__ = [
    "TRIP_DOCUMENT_GROUPS",
    "PERMANENT_DRIVER_CATEGORIES",
    "TRIP_ONLY_CATEGORIES",
    "PDF_TEMPLATE_ALIASES",
    "TEMPLATE_TO_DOCUMENT_CATEGORY",
    "TEMPLATE_DEFAULT_NAMES",
    "normalize_category_token",
    "is_trip_specific_category",
    "is_permanent_driver_category",
    "resolve_trip_group",
    "resolve_document_group",
    "resolve_storage_folder",
    "canonicalize_pdf_template",
]
