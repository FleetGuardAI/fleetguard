"""
FleetGuard — Reusable Server-Side PDF Generation Engine

Generates genuine, multi-page capable A4 corporate PDFs directly from authoritative
PostgreSQL records using ReportLab (no browser screenshots, no fake placeholder data).

Supported templates:
  1. LORRY_RECEIPT (LR)
  2. DELIVERY_CHALLAN
  3. FREIGHT_INVOICE (Tax / Freight Invoice)
  4. POD_CERTIFICATE (Proof of Delivery)
  5. TRIP_SUMMARY
  6. LOADING_UNLOADING_REPORT
  7. EXPENSE_REPORT
  8. DRIVER_TRIP_SHEET
"""

import io
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.company import Company
from models.document import Document
from models.driver_domain import Driver
from models.expense_domain import Expense
from models.permit_entity import PermitEntity
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip
from models.trip_start_selfie import TripStartSelfie
from models.vehicle_domain import Vehicle
from models.vehicle_inspection import VehicleInspection
from services.document_taxonomy import (
    TEMPLATE_DEFAULT_NAMES,
    TEMPLATE_TO_DOCUMENT_CATEGORY,
    canonicalize_pdf_template,
)


# --- Brand Palette (White + Emerald Corporate Identity) ---
BRAND_DARK = colors.HexColor("#064E3B")
BRAND_PRIMARY = colors.HexColor("#059669")
BRAND_TINT = colors.HexColor("#ECFDF5")
SLATE_900 = colors.HexColor("#0F172A")
SLATE_700 = colors.HexColor("#334155")
SLATE_500 = colors.HexColor("#64748B")
BORDER_GRAY = colors.HexColor("#CBD5E1")
SURFACE_ALT = colors.HexColor("#F8FAFC")


class PdfValidationError(Exception):
    """Raised when required real trip/entity data is missing to generate a PDF."""

    def __init__(self, missing_fields: Sequence[str], template_type: str) -> None:
        self.missing_fields = list(missing_fields)
        self.template_type = template_type
        fields_str = ", ".join(self.missing_fields)
        super().__init__(
            f"Cannot generate {template_type.replace('_', ' ').title()}: missing required trip data ({fields_str})."
        )


@dataclass
class PdfBuildContext:
    trip: Trip
    company: Company
    corporate_entity: Optional[PermitEntity]
    vehicle: Optional[Vehicle]
    driver: Optional[Driver]
    pod: Optional[ProofOfDelivery]
    start_selfie: Optional[TripStartSelfie]
    expenses: List[Expense]
    inspections: List[VehicleInspection]
    trip_documents: List[Document]
    template_type: str
    document_number: str
    version: int
    verification_code: str
    generated_at: datetime
    generated_by_name: str
    options: Dict[str, Any]


@dataclass
class GeneratedPdfResult:
    pdf_bytes: bytes
    filename: str
    title: str
    category: str
    document_number: str
    verification_code: str
    template_type: str


class _VahanNumberedCanvas(pdf_canvas.Canvas):
    """Canvas adding consistent footer metadata and 'Page X of Y' across multi-page PDFs."""

    def __init__(self, *args, footer_meta: Optional[Dict[str, str]] = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict] = []
        self._footer_meta = footer_meta or {}

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, page_count: int):
        page_w, _page_h = A4
        self.saveState()
        self.setStrokeColor(BORDER_GRAY)
        self.setLineWidth(0.5)
        self.line(14 * mm, 13 * mm, page_w - 14 * mm, 13 * mm)

        self.setFont("Helvetica", 7.5)
        self.setFillColor(SLATE_500)
        doc_no = self._footer_meta.get("doc_no", "")
        ver_code = self._footer_meta.get("verification_code", "")
        gen_ts = self._footer_meta.get("generated_at", "")
        left_txt = f"The Vahan Fleet Management  |  {doc_no}  |  Verify Code: {ver_code}  |  Generated: {gen_ts}"
        self.drawString(14 * mm, 9 * mm, left_txt[:115])
        self.drawRightString(page_w - 14 * mm, 9 * mm, f"Page {self._pageNumber} of {page_count}")
        self.restoreState()


def _styles() -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "company_name": ParagraphStyle(
            "CompanyName",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=17,
            textColor=BRAND_DARK,
        ),
        "company_sub": ParagraphStyle(
            "CompanySub",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11.5,
            textColor=SLATE_700,
        ),
        "doc_title": ParagraphStyle(
            "DocTitle",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=12.5,
            leading=15,
            alignment=TA_RIGHT,
            textColor=BRAND_DARK,
        ),
        "doc_meta_right": ParagraphStyle(
            "DocMetaRight",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11.5,
            alignment=TA_RIGHT,
            textColor=SLATE_700,
        ),
        "section_hdr": ParagraphStyle(
            "SectionHdr",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            leading=12,
            textColor=colors.white,
        ),
        "label": ParagraphStyle(
            "Label",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10.5,
            textColor=SLATE_500,
        ),
        "value": ParagraphStyle(
            "Value",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=SLATE_900,
        ),
        "value_bold": ParagraphStyle(
            "ValueBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            leading=12.5,
            textColor=SLATE_900,
        ),
        "small": ParagraphStyle(
            "Small",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.8,
            leading=10.5,
            textColor=SLATE_700,
        ),
        "tbl_hdr": ParagraphStyle(
            "TblHdr",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.2,
            leading=10.5,
            textColor=BRAND_DARK,
        ),
        "tbl_hdr_right": ParagraphStyle(
            "TblHdrRight",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.2,
            leading=10.5,
            alignment=TA_RIGHT,
            textColor=BRAND_DARK,
        ),
        "tbl_cell": ParagraphStyle(
            "TblCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11.5,
            textColor=SLATE_900,
        ),
        "tbl_cell_right": ParagraphStyle(
            "TblCellRight",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11.5,
            alignment=TA_RIGHT,
            textColor=SLATE_900,
        ),
    }


def _p(text: Any, style: ParagraphStyle, fallback: str = "-") -> Paragraph:
    raw = str(text).strip() if text is not None else ""
    safe = escape(raw if raw else fallback).replace("\n", "<br/>")
    return Paragraph(safe, style)


def _fmt_dt(dt: Optional[datetime], include_time: bool = True) -> str:
    if not dt:
        return "Not Recorded"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if include_time:
        return dt.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    return dt.astimezone(timezone.utc).strftime("%d %b %Y")


def _fmt_money(val: Optional[float]) -> str:
    if val is None:
        return "Not Specified"
    return f"INR {val:,.2f}"


def _make_qr_drawing(payload: dict, size_pt: float = 56) -> Drawing:
    qr_widget = QrCodeWidget(json.dumps(payload, separators=(",", ":")))
    bounds = qr_widget.getBounds()
    w = bounds[2] - bounds[0]
    h = bounds[3] - bounds[1]
    d = Drawing(size_pt, size_pt, transform=[size_pt / max(w, 1), 0, 0, size_pt / max(h, 1), 0, 0])
    d.add(qr_widget)
    return d


def _try_load_storage_image(
    storage_path: Optional[str],
    company_id: int,
    max_width_pt: float,
    max_height_pt: float,
) -> Optional[RLImage]:
    """Load raster PNG/JPEG bytes safely from StorageService for embedding in PDFs."""
    if not storage_path or "://" in storage_path:
        return None
    try:
        from services.file_upload_service import storage_service

        if not storage_service.is_safe_raster_image(storage_path):
            return None
        raw = storage_service.download_bytes(storage_path, expected_company_id=company_id)
        if not raw:
            return None
        with PILImage.open(io.BytesIO(raw)) as im:
            im = im.convert("RGB")
            w_px, h_px = im.size
            if w_px <= 0 or h_px <= 0:
                return None
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=88)
            buf.seek(0)
        scale = min(max_width_pt / float(w_px), max_height_pt / float(h_px))
        return RLImage(buf, width=w_px * scale, height=h_px * scale)
    except Exception:
        return None


def _build_corporate_header(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle], doc_title: str) -> list:
    company = ctx.company
    entity = ctx.corporate_entity
    usable_w = A4[0] - 28 * mm

    company_lines = [f"<b>{escape(company.company_name)}</b>"]
    sub_parts = []
    if entity and entity.address:
        sub_parts.append(escape(entity.address))
    if entity and entity.registration_number:
        sub_parts.append(f"GSTIN / Reg: {escape(entity.registration_number)}")
    contact_bits = []
    if company.mobile_number:
        contact_bits.append(f"Tel: {escape(company.mobile_number)}")
    if company.email:
        contact_bits.append(f"Email: {escape(company.email)}")
    if contact_bits:
        sub_parts.append(" | ".join(contact_bits))

    left_flow = [
        Paragraph(company_lines[0], st["company_name"]),
        Spacer(1, 2),
        Paragraph("<br/>".join(sub_parts) if sub_parts else f"Carrier ID: #{company.id}", st["company_sub"]),
    ]

    qr_payload = {
        "v": 1,
        "code": ctx.verification_code,
        "type": ctx.template_type,
        "doc_no": ctx.document_number,
        "trip_id": ctx.trip.trip_id,
        "company_id": company.id,
        "version": ctx.version,
    }
    qr_drawing = _make_qr_drawing(qr_payload, size_pt=54)

    right_text = [
        Paragraph(escape(doc_title.upper()), st["doc_title"]),
        Spacer(1, 2),
        Paragraph(
            f"<b>Doc No:</b> {escape(ctx.document_number)} &nbsp;|&nbsp; <b>Ver:</b> v{ctx.version}<br/>"
            f"<b>Trip Ref:</b> {escape(ctx.trip.trip_id)}<br/>"
            f"<b>Generated:</b> {_fmt_dt(ctx.generated_at)}",
            st["doc_meta_right"],
        ),
    ]

    right_inner = Table(
        [[right_text, qr_drawing]],
        colWidths=[usable_w * 0.40 - 60, 60],
    )
    right_inner.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))

    header_tbl = Table(
        [[left_flow, right_inner]],
        colWidths=[usable_w * 0.52, usable_w * 0.48],
    )
    header_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BRAND_TINT),
        ("BOX", (0, 0), (-1, -1), 0.8, BRAND_PRIMARY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))

    return [header_tbl, Spacer(1, 8)]


def _section_banner(title: str, st: Dict[str, ParagraphStyle]) -> Table:
    usable_w = A4[0] - 28 * mm
    tbl = Table([[Paragraph(escape(title.upper()), st["section_hdr"])]], colWidths=[usable_w])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BRAND_DARK),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return tbl


def _kv_grid(pairs: List[Tuple[str, str]], st: Dict[str, ParagraphStyle], cols: int = 2) -> Table:
    usable_w = A4[0] - 28 * mm
    rows: list[list[Any]] = []
    current_row: list[Any] = []
    for k, v in pairs:
        cell = [Paragraph(escape(k.upper()), st["label"]), _p(v, st["value"], fallback="Not Specified")]
        current_row.append(cell)
        if len(current_row) == cols:
            rows.append(current_row)
            current_row = []
    if current_row:
        while len(current_row) < cols:
            current_row.append("")
        rows.append(current_row)

    col_w = [usable_w / cols] * cols
    tbl = Table(rows, colWidths=col_w)
    tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return tbl


def _format_location(location: Optional[str], address: Optional[str]) -> str:
    loc = (location or "").strip()
    addr = (address or "").strip()
    if loc and addr:
        return addr if loc.lower() in addr.lower() else f"{loc}\n{addr}"
    return addr or loc or "Not Specified"


def _format_consignor_block(trip: Trip) -> str:
    lines = []
    if trip.customer_name:
        lines.append(trip.customer_name)
    if trip.customer_contact_person:
        lines.append(f"Attn: {trip.customer_contact_person}")
    if trip.customer_phone:
        lines.append(f"Phone: {trip.customer_phone}")
    if trip.origin_address:
        lines.append(trip.origin_address)
    elif trip.origin_location:
        lines.append(trip.origin_location)
    return "\n".join(lines) if lines else "Not Specified"


def _format_consignee_block(trip: Trip) -> str:
    lines = []
    if trip.receiver_company:
        lines.append(trip.receiver_company)
    if trip.receiver_name:
        lines.append(f"Receiver: {trip.receiver_name}")
    if trip.receiver_phone:
        lines.append(f"Phone: {trip.receiver_phone}")
    addr_parts = [
        p for p in (
            trip.receiver_address,
            trip.receiver_city,
            trip.receiver_state,
            trip.receiver_pincode,
        )
        if p
    ]
    if addr_parts:
        lines.append(", ".join(addr_parts))
    elif trip.destination_address:
        lines.append(trip.destination_address)
    elif trip.destination_location:
        lines.append(trip.destination_location)
    return "\n".join(lines) if lines else "Not Specified"


def _build_signature_section(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle], include_driver_and_receiver: bool = True) -> Table:
    usable_w = A4[0] - 28 * mm

    driver_sig_doc = next(
        (d for d in ctx.trip_documents if (d.category or "").upper() == "DRIVER_SIGNATURE"),
        None,
    )
    driver_sig_img = (
        _try_load_storage_image(driver_sig_doc.storage_path, ctx.company.id, 110, 42)
        if driver_sig_doc
        else None
    )
    recv_sig_img = (
        _try_load_storage_image(ctx.pod.signature_url, ctx.company.id, 110, 42)
        if ctx.pod and ctx.pod.signature_url
        else None
    )

    auth_cell: list[Any] = [
        Paragraph("AUTHORIZED CARRIER SIGNATORY", st["label"]),
        Spacer(1, 24),
        HRFlowable(width="85%", thickness=0.6, color=SLATE_500),
        Spacer(1, 2),
        _p(f"For {ctx.company.company_name}", st["small"]),
        _p(f"Issued by: {ctx.generated_by_name}", st["small"]),
    ]

    if not include_driver_and_receiver:
        tbl = Table([[auth_cell]], colWidths=[usable_w])
        tbl.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        return tbl

    driver_cell: list[Any] = [Paragraph("DRIVER ACKNOWLEDGMENT", st["label"])]
    if driver_sig_img:
        driver_cell.extend([Spacer(1, 3), driver_sig_img, Spacer(1, 2)])
    else:
        driver_cell.extend([Spacer(1, 24), HRFlowable(width="85%", thickness=0.6, color=SLATE_500), Spacer(1, 2)])
    driver_cell.append(_p(ctx.driver.name if ctx.driver else "Assigned Driver", st["small"]))

    recv_cell: list[Any] = [Paragraph("CONSIGNEE / RECEIVER SIGNATURE", st["label"])]
    if recv_sig_img:
        recv_cell.extend([Spacer(1, 3), recv_sig_img, Spacer(1, 2)])
    else:
        recv_cell.extend([Spacer(1, 24), HRFlowable(width="85%", thickness=0.6, color=SLATE_500), Spacer(1, 2)])
    recv_name = (ctx.pod.receiver_name if ctx.pod and ctx.pod.receiver_name else None) or ctx.trip.receiver_name or "Authorized Receiver"
    recv_cell.append(_p(recv_name, st["small"]))

    tbl = Table([[driver_cell, recv_cell, auth_cell]], colWidths=[usable_w / 3.0] * 3)
    tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return tbl


# ===========================================================================
# 8 Template Builders
# ===========================================================================

def _build_lorry_receipt(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    usable_w = A4[0] - 28 * mm
    opts = ctx.options
    flow: list = []

    flow.extend(_build_corporate_header(ctx, st, "Lorry Receipt (LR) / Consignment Note"))

    flow.append(_section_banner("Consignment & Dispatch Metadata", st))
    flow.append(_kv_grid([
        ("LR Number", ctx.document_number),
        ("Booking Date", _fmt_dt(getattr(trip, "created_at", None) or trip.planned_start_time or ctx.generated_at)),
        ("Dispatch Date", _fmt_dt(trip.actual_start_time or trip.planned_start_time)),
        ("Expected Delivery", _fmt_dt(trip.planned_end_time)),
        ("Pickup Location", _format_location(trip.origin_location, trip.origin_address)),
        ("Delivery Destination", _format_location(trip.destination_location, trip.destination_address)),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Consignor & Consignee Details", st))
    party_tbl = Table(
        [[
            [Paragraph("CONSIGNOR (SHIPPER)", st["label"]), Spacer(1, 2), _p(_format_consignor_block(trip), st["value"])],
            [Paragraph("CONSIGNEE (RECEIVER)", st["label"]), Spacer(1, 2), _p(_format_consignee_block(trip), st["value"])],
        ]],
        colWidths=[usable_w * 0.5, usable_w * 0.5],
    )
    party_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    flow.append(party_tbl)
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Fleet & Driver Assignment", st))
    veh_desc = (
        f"{ctx.vehicle.registration_number}"
        + (f" ({ctx.vehicle.make or ''} {ctx.vehicle.model or ''})".strip() if (ctx.vehicle.make or ctx.vehicle.model) else "")
        if ctx.vehicle else "Unassigned"
    )
    drv_desc = (
        f"{ctx.driver.name} ({ctx.driver.phone_number})"
        if ctx.driver else "Unassigned"
    )
    flow.append(_kv_grid([
        ("Vehicle Registration No.", veh_desc),
        ("Assigned Driver & Contact", drv_desc),
        ("Required Vehicle Class", trip.required_vehicle_class or (ctx.vehicle.vehicle_class if ctx.vehicle else None) or "Standard Commercial"),
        ("Planned Route Distance", f"{trip.planned_distance:.1f} km" if trip.planned_distance else "Not Specified"),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Cargo, Weight & Freight Terms", st))
    goods_desc = opts.get("goods_description") or (
        f"{trip.cargo_category or 'GENERAL'} Freight"
        + (" (Temperature Controlled)" if trip.cargo_temperature_required else "")
    )
    pkg_qty = str(opts["package_quantity"]) if opts.get("package_quantity") else "As per packing list"
    weight_unit = opts.get("weight_unit") or "MT"
    weight_str = f"{trip.cargo_weight} {weight_unit}" if trip.cargo_weight is not None else "Not Specified"
    pay_terms = opts.get("payment_terms") or "To Be Billed"

    cargo_tbl = Table(
        [
            [
                Paragraph("GOODS DESCRIPTION", st["tbl_hdr"]),
                Paragraph("PACKAGES", st["tbl_hdr_right"]),
                Paragraph("WEIGHT", st["tbl_hdr_right"]),
                Paragraph("FREIGHT CHARGES", st["tbl_hdr_right"]),
                Paragraph("PAYMENT TERMS", st["tbl_hdr_right"]),
            ],
            [
                _p(goods_desc, st["tbl_cell"]),
                _p(pkg_qty, st["tbl_cell_right"]),
                _p(weight_str, st["tbl_cell_right"]),
                _p(_fmt_money(trip.revenue), st["tbl_cell_right"]),
                _p(pay_terms, st["tbl_cell_right"]),
            ],
        ],
        colWidths=[usable_w * 0.34, usable_w * 0.13, usable_w * 0.15, usable_w * 0.20, usable_w * 0.18],
        repeatRows=1,
    )
    cargo_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BRAND_TINT),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(cargo_tbl)
    flow.append(Spacer(1, 6))

    special_notes = "\n".join(
        n for n in (trip.instructions, trip.receiver_notes, opts.get("notes")) if n
    )
    if special_notes or trip.waypoints:
        flow.append(_section_banner("Special Instructions & Intermediate Stops", st))
        extra_pairs = []
        if special_notes:
            extra_pairs.append(("Handling / Dispatch Instructions", special_notes))
        if trip.waypoints:
            wp_text = "; ".join(
                f"{idx}. {w.get('name', 'Stop')} ({w.get('stop_type', 'STOP')})"
                for idx, w in enumerate(trip.waypoints, start=1)
                if isinstance(w, dict)
            )
            if wp_text:
                extra_pairs.append(("Planned Waypoints", wp_text))
        if extra_pairs:
            flow.append(_kv_grid(extra_pairs, st, cols=1))
            flow.append(Spacer(1, 6))

    flow.append(KeepTogether([
        _section_banner("Signatures & Verification", st),
        _build_signature_section(ctx, st, include_driver_and_receiver=True),
        Spacer(1, 6),
        _section_banner("Standard Terms & Conditions", st),
        _kv_grid([
            (
                "Carrier Conditions of Carriage",
                "1. Consignment accepted for carriage subject to accurate shipper declaration of contents, weight, and E-Way Bill compliance.\n"
                "2. Carrier liability for transit loss or damage is governed by applicable provisions of the Carriage by Road Act, 2007.\n"
                "3. Any shortage or damage must be recorded on the Proof of Delivery (POD) at the time of unloading.\n"
                f"4. Verify authenticity online using QR Verification Code {ctx.verification_code}.",
            )
        ], st, cols=1),
    ]))
    return flow


def _build_delivery_challan(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    usable_w = A4[0] - 28 * mm
    flow: list = []
    flow.extend(_build_corporate_header(ctx, st, "Delivery / Dispatch Challan"))

    flow.append(_section_banner("Challan Details", st))
    flow.append(_kv_grid([
        ("Challan Number", ctx.document_number),
        ("Linked LR Number", trip.lr_number or "Pending LR"),
        ("Dispatch Timestamp", _fmt_dt(trip.actual_start_time or trip.planned_start_time)),
        ("Trip Status", trip.status.value if hasattr(trip.status, "value") else str(trip.status)),
        ("Origin Point", _format_location(trip.origin_location, trip.origin_address)),
        ("Destination Point", _format_location(trip.destination_location, trip.destination_address)),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Parties & Transit Vehicle", st))
    flow.append(_kv_grid([
        ("Consignor", _format_consignor_block(trip)),
        ("Consignee", _format_consignee_block(trip)),
        ("Vehicle", ctx.vehicle.registration_number if ctx.vehicle else "Unassigned"),
        ("Driver", f"{ctx.driver.name} ({ctx.driver.phone_number})" if ctx.driver else "Unassigned"),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Goods Handover Checklist", st))
    weight_str = f"{trip.cargo_weight} {ctx.options.get('weight_unit', 'MT')}" if trip.cargo_weight else "Not Specified"
    qty_str = str(ctx.options.get("package_quantity") or "As per manifest")
    tbl = Table(
        [
            [
                Paragraph("ITEM / CARGO CATEGORY", st["tbl_hdr"]),
                Paragraph("QTY / PACKAGES", st["tbl_hdr_right"]),
                Paragraph("DECLARED WEIGHT", st["tbl_hdr_right"]),
                Paragraph("HANDLING", st["tbl_hdr_right"]),
            ],
            [
                _p(ctx.options.get("goods_description") or (trip.cargo_category or "GENERAL"), st["tbl_cell"]),
                _p(qty_str, st["tbl_cell_right"]),
                _p(weight_str, st["tbl_cell_right"]),
                _p("REEFER" if trip.cargo_temperature_required else "AMBIENT", st["tbl_cell_right"]),
            ],
        ],
        colWidths=[usable_w * 0.42, usable_w * 0.18, usable_w * 0.22, usable_w * 0.18],
    )
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BRAND_TINT),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(tbl)
    flow.append(Spacer(1, 8))
    flow.append(KeepTogether([_build_signature_section(ctx, st, include_driver_and_receiver=True)]))
    return flow


def _build_freight_invoice(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    usable_w = A4[0] - 28 * mm
    flow: list = []
    flow.extend(_build_corporate_header(ctx, st, "Tax / Freight Invoice"))

    base_freight = float(trip.revenue or 0.0)
    gst_rate = float(ctx.options.get("gst_rate") or 0.0)
    gst_amount = round(base_freight * (gst_rate / 100.0), 2)
    total_amount = round(base_freight + gst_amount, 2)

    flow.append(_section_banner("Billing & Reference Metadata", st))
    flow.append(_kv_grid([
        ("Invoice Number", ctx.document_number),
        ("Invoice Date", _fmt_dt(ctx.generated_at, include_time=False)),
        ("LR Reference", trip.lr_number or trip.trip_id),
        ("Payment Terms", ctx.options.get("payment_terms") or "Net 15 Days"),
        ("Bill To (Consignor / Customer)", _format_consignor_block(trip)),
        ("Delivery To (Consignee)", _format_consignee_block(trip)),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Freight Charges Breakdown", st))
    rows = [
        [
            Paragraph("#", st["tbl_hdr"]),
            Paragraph("SERVICE DESCRIPTION", st["tbl_hdr"]),
            Paragraph("ROUTE / VEHICLE", st["tbl_hdr"]),
            Paragraph("AMOUNT (INR)", st["tbl_hdr_right"]),
        ],
        [
            _p("1", st["tbl_cell"]),
            _p(
                ctx.options.get("goods_description")
                or f"Road Freight Transportation ({trip.cargo_category or 'GENERAL'})",
                st["tbl_cell"],
            ),
            _p(
                f"{trip.origin_location} -> {trip.destination_location}\nVehicle: {ctx.vehicle.registration_number if ctx.vehicle else 'N/A'}",
                st["tbl_cell"],
            ),
            _p(f"{base_freight:,.2f}", st["tbl_cell_right"]),
        ],
    ]
    if gst_rate > 0:
        rows.append([
            _p("2", st["tbl_cell"]),
            _p(f"GST @ {gst_rate:.1f}%", st["tbl_cell"]),
            _p("SAC 996511 (Goods Transport)", st["tbl_cell"]),
            _p(f"{gst_amount:,.2f}", st["tbl_cell_right"]),
        ])
    rows.append([
        _p("", st["tbl_cell"]),
        _p("", st["tbl_cell"]),
        Paragraph("<b>TOTAL PAYABLE</b>", st["tbl_hdr_right"]),
        Paragraph(f"<b>INR {total_amount:,.2f}</b>", st["tbl_hdr_right"]),
    ])

    inv_tbl = Table(
        rows,
        colWidths=[usable_w * 0.08, usable_w * 0.38, usable_w * 0.34, usable_w * 0.20],
        repeatRows=1,
    )
    inv_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BRAND_TINT),
        ("BACKGROUND", (0, -1), (-1, -1), SURFACE_ALT),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(inv_tbl)
    flow.append(Spacer(1, 8))
    flow.append(KeepTogether([_build_signature_section(ctx, st, include_driver_and_receiver=False)]))
    return flow


def _build_pod_certificate(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    pod = ctx.pod
    usable_w = A4[0] - 28 * mm
    flow: list = []
    flow.extend(_build_corporate_header(ctx, st, "Proof of Delivery (POD) Certificate"))

    flow.append(_section_banner("Delivery Confirmation Summary", st))
    flow.append(_kv_grid([
        ("Trip / LR Reference", f"{trip.trip_id} / {trip.lr_number or 'N/A'}"),
        ("POD Recorded At", _fmt_dt(pod.created_at if pod else None)),
        ("Receiver Name", (pod.receiver_name if pod and pod.receiver_name else None) or trip.receiver_name or "Not Specified"),
        ("Receiver Phone", trip.receiver_phone or "Not Specified"),
        ("Delivery Location", trip.destination_address or trip.destination_location or "Not Specified"),
        ("Completed Vehicle & Driver", f"{ctx.vehicle.registration_number if ctx.vehicle else 'N/A'} / {ctx.driver.name if ctx.driver else 'N/A'}"),
        ("Driver Remarks", (pod.remarks if pod and pod.remarks else None) or "No exceptions reported"),
        ("Consignor", trip.customer_name or "Not Specified"),
    ], st, cols=2))
    flow.append(Spacer(1, 8))

    flow.append(_section_banner("Customer Signature & Delivery Evidence", st))
    flow.append(_build_signature_section(ctx, st, include_driver_and_receiver=True))

    photo_paths: list[str] = []
    if pod and isinstance(pod.photos, list):
        photo_paths.extend([str(p) for p in pod.photos if p])
    for d in ctx.trip_documents:
        if (d.category or "").upper() in ("DELIVERY_PHOTO", "POD_PHOTO") and d.storage_path not in photo_paths:
            photo_paths.append(d.storage_path)

    loaded_imgs = []
    for p in photo_paths[:6]:
        img = _try_load_storage_image(p, ctx.company.id, usable_w * 0.45, 160)
        if img:
            loaded_imgs.append(img)

    if loaded_imgs:
        flow.append(Spacer(1, 8))
        flow.append(_section_banner(f"Attached Delivery Photographs ({len(loaded_imgs)})", st))
        img_rows = []
        for i in range(0, len(loaded_imgs), 2):
            pair = [loaded_imgs[i], loaded_imgs[i + 1] if i + 1 < len(loaded_imgs) else ""]
            img_rows.append(pair)
        pic_tbl = Table(img_rows, colWidths=[usable_w * 0.5, usable_w * 0.5])
        pic_tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        flow.append(pic_tbl)
    elif photo_paths:
        flow.append(Spacer(1, 6))
        flow.append(_kv_grid([("Delivery Photo Attachments", f"{len(photo_paths)} photo file(s) stored in trip record.")], st, cols=1))

    return flow


def _build_trip_summary(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    usable_w = A4[0] - 28 * mm
    flow: list = []
    flow.extend(_build_corporate_header(ctx, st, "Operational Trip Summary"))

    total_exp = sum(float(e.amount or 0) for e in ctx.expenses)
    approved_exp = sum(float(e.amount or 0) for e in ctx.expenses if str(getattr(e.status, "value", e.status)).upper() == "APPROVED")
    rev = float(trip.revenue or 0.0)

    flow.append(_section_banner("Execution & Telemetry Summary", st))
    flow.append(_kv_grid([
        ("Trip / LR Number", f"{trip.trip_id} / {trip.lr_number or 'Not Generated'}"),
        ("Current Status", trip.status.value if hasattr(trip.status, "value") else str(trip.status)),
        ("Route", f"{trip.origin_location or '-'} -> {trip.destination_location or '-'}"),
        ("Distance (Planned / Actual)", f"{trip.planned_distance or '-'} km / {trip.actual_distance or '-'} km"),
        ("Started At", _fmt_dt(trip.actual_start_time or trip.planned_start_time)),
        ("Completed At", _fmt_dt(trip.actual_end_time or trip.planned_end_time)),
        ("Vehicle", ctx.vehicle.registration_number if ctx.vehicle else "Unassigned"),
        ("Driver", f"{ctx.driver.name} ({ctx.driver.phone_number})" if ctx.driver else "Unassigned"),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Financial & Document Readiness", st))
    flow.append(_kv_grid([
        ("Contracted Revenue", _fmt_money(trip.revenue)),
        ("Planned Cost", _fmt_money(trip.planned_cost)),
        ("Total Recorded Expenses", f"INR {total_exp:,.2f} ({len(ctx.expenses)} entries)"),
        ("Approved Expenses / Est. Margin", f"INR {approved_exp:,.2f} / INR {rev - approved_exp:,.2f}"),
        ("POD Status", "Submitted" if ctx.pod else "Pending"),
        ("Attached Current Documents", f"{len(ctx.trip_documents)} active document(s)"),
    ], st, cols=2))

    if ctx.trip_documents:
        flow.append(Spacer(1, 6))
        flow.append(_section_banner("Document Index", st))
        doc_rows = [[
            Paragraph("DOCUMENT NAME", st["tbl_hdr"]),
            Paragraph("CATEGORY", st["tbl_hdr"]),
            Paragraph("VERSION", st["tbl_hdr_right"]),
            Paragraph("STATUS", st["tbl_hdr_right"]),
        ]]
        for d in ctx.trip_documents:
            doc_rows.append([
                _p(d.name or d.original_filename, st["tbl_cell"]),
                _p(d.category or "-", st["tbl_cell"]),
                _p(f"v{d.version or 1}", st["tbl_cell_right"]),
                _p(d.document_status or d.verification_status.value, st["tbl_cell_right"]),
            ])
        t = Table(doc_rows, colWidths=[usable_w * 0.44, usable_w * 0.24, usable_w * 0.12, usable_w * 0.20], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), BRAND_TINT),
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        flow.append(t)

    return flow


def _build_loading_unloading_report(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    usable_w = A4[0] - 28 * mm
    flow: list = []
    flow.extend(_build_corporate_header(ctx, st, "Loading & Unloading Report"))

    loading_docs = [d for d in ctx.trip_documents if (d.document_group or "").upper() == "LOADING" or "LOADING" in (d.category or "").upper()]
    delivery_docs = [d for d in ctx.trip_documents if (d.category or "").upper() in ("DELIVERY_PHOTO", "POD_PHOTO", "POD_CERTIFICATE")]

    flow.append(_section_banner("Cargo & Handling Overview", st))
    flow.append(_kv_grid([
        ("Trip / LR Reference", f"{trip.trip_id} / {trip.lr_number or 'N/A'}"),
        ("Cargo Category & Weight", f"{trip.cargo_category or 'GENERAL'} | {trip.cargo_weight or 'Not Specified'} MT"),
        ("Loading Origin", _format_location(trip.origin_location, trip.origin_address)),
        ("Unloading Destination", _format_location(trip.destination_location, trip.destination_address)),
        ("Dispatch Start Time", _fmt_dt(trip.actual_start_time or trip.planned_start_time)),
        ("Unloading / Arrival Time", _fmt_dt(ctx.pod.created_at if ctx.pod else trip.actual_end_time)),
        ("Loading Evidence Files", str(len(loading_docs))),
        ("Delivery / Unloading Files", str(len(delivery_docs))),
    ], st, cols=2))

    if ctx.inspections:
        flow.append(Spacer(1, 6))
        flow.append(_section_banner("Pre/Post-Trip Vehicle Inspection Checklists", st))
        ins_rows = [[
            Paragraph("INSPECTION TYPE", st["tbl_hdr"]),
            Paragraph("OVERALL STATUS", st["tbl_hdr"]),
            Paragraph("RECORDED AT", st["tbl_hdr"]),
            Paragraph("NOTES", st["tbl_hdr"]),
        ]]
        for ins in ctx.inspections:
            ins_rows.append([
                _p(getattr(ins.inspection_type, "value", ins.inspection_type), st["tbl_cell"]),
                _p(getattr(ins.overall_status, "value", ins.overall_status), st["tbl_cell"]),
                _p(_fmt_dt(ins.created_at), st["tbl_cell"]),
                _p(ins.notes or "-", st["tbl_cell"]),
            ])
        it = Table(ins_rows, colWidths=[usable_w * 0.22, usable_w * 0.18, usable_w * 0.26, usable_w * 0.34], repeatRows=1)
        it.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), BRAND_TINT),
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        flow.append(it)

    flow.append(Spacer(1, 8))
    flow.append(KeepTogether([_build_signature_section(ctx, st, include_driver_and_receiver=True)]))
    return flow


def _build_expense_report(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    usable_w = A4[0] - 28 * mm
    flow: list = []
    flow.extend(_build_corporate_header(ctx, st, "Trip Expense & Settlement Report"))

    total_amt = sum(float(e.amount or 0) for e in ctx.expenses)
    approved_amt = sum(float(e.amount or 0) for e in ctx.expenses if str(getattr(e.status, "value", e.status)).upper() == "APPROVED")
    pending_amt = sum(float(e.amount or 0) for e in ctx.expenses if str(getattr(e.status, "value", e.status)).upper() in ("PENDING", "SUBMITTED", "UNDER_REVIEW", "PENDING_REVIEW"))
    rejected_amt = sum(float(e.amount or 0) for e in ctx.expenses if str(getattr(e.status, "value", e.status)).upper() == "REJECTED")

    flow.append(_section_banner("Expense Summary", st))
    flow.append(_kv_grid([
        ("Trip / Vehicle", f"{trip.trip_id} | {ctx.vehicle.registration_number if ctx.vehicle else 'N/A'}"),
        ("Driver", ctx.driver.name if ctx.driver else "Unassigned"),
        ("Total Claimed", f"INR {total_amt:,.2f} ({len(ctx.expenses)} items)"),
        ("Approved Total", f"INR {approved_amt:,.2f}"),
        ("Pending Review", f"INR {pending_amt:,.2f}"),
        ("Rejected Total", f"INR {rejected_amt:,.2f}"),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Itemized Expenses", st))
    rows = [[
        Paragraph("#", st["tbl_hdr"]),
        Paragraph("CATEGORY", st["tbl_hdr"]),
        Paragraph("DESCRIPTION", st["tbl_hdr"]),
        Paragraph("DATE", st["tbl_hdr"]),
        Paragraph("STATUS", st["tbl_hdr"]),
        Paragraph("AMOUNT (INR)", st["tbl_hdr_right"]),
    ]]
    for idx, exp in enumerate(ctx.expenses, start=1):
        cat_val = getattr(exp.category, "value", exp.category)
        st_val = getattr(exp.status, "value", exp.status)
        desc_val = getattr(exp, "title", None) or getattr(exp, "description", None) or str(cat_val)
        rows.append([
            _p(str(idx), st["tbl_cell"]),
            _p(str(cat_val), st["tbl_cell"]),
            _p(desc_val, st["tbl_cell"]),
            _p(_fmt_dt(getattr(exp, "expense_date", None) or exp.created_at, include_time=False), st["tbl_cell"]),
            _p(str(st_val), st["tbl_cell"]),
            _p(f"{float(exp.amount or 0):,.2f}", st["tbl_cell_right"]),
        ])
    rows.append([
        _p("", st["tbl_cell"]),
        _p("", st["tbl_cell"]),
        _p("", st["tbl_cell"]),
        _p("", st["tbl_cell"]),
        Paragraph("<b>TOTAL</b>", st["tbl_hdr_right"]),
        Paragraph(f"<b>INR {total_amt:,.2f}</b>", st["tbl_hdr_right"]),
    ])

    etbl = Table(
        rows,
        colWidths=[usable_w * 0.06, usable_w * 0.16, usable_w * 0.30, usable_w * 0.16, usable_w * 0.15, usable_w * 0.17],
        repeatRows=1,
    )
    etbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BRAND_TINT),
        ("BACKGROUND", (0, -1), (-1, -1), SURFACE_ALT),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    flow.append(etbl)
    flow.append(Spacer(1, 8))
    flow.append(KeepTogether([_build_signature_section(ctx, st, include_driver_and_receiver=False)]))
    return flow


def _build_driver_trip_sheet(ctx: PdfBuildContext, st: Dict[str, ParagraphStyle]) -> list:
    trip = ctx.trip
    flow: list = []
    flow.extend(_build_corporate_header(ctx, st, "Driver Dispatch Trip Sheet"))

    flow.append(_section_banner("Driver & Vehicle Briefing", st))
    flow.append(_kv_grid([
        ("Driver Name", ctx.driver.name if ctx.driver else "Unassigned"),
        ("Driver Mobile", ctx.driver.phone_number if ctx.driver else "Not Specified"),
        ("Vehicle Registration", ctx.vehicle.registration_number if ctx.vehicle else "Unassigned"),
        ("Vehicle Make / Model", f"{ctx.vehicle.make or ''} {ctx.vehicle.model or ''}".strip() or "Commercial Vehicle" if ctx.vehicle else "N/A"),
        ("LR Reference", trip.lr_number or "Pending"),
        ("Planned Dispatch", _fmt_dt(trip.planned_start_time or trip.created_at)),
    ], st, cols=2))
    flow.append(Spacer(1, 6))

    flow.append(_section_banner("Pickup, Route & Drop Instructions", st))
    flow.append(_kv_grid([
        ("Pickup Point", f"{trip.origin_location or ''}\n{trip.origin_address or ''}".strip()),
        ("Drop Destination", f"{trip.destination_location or ''}\n{trip.destination_address or ''}".strip()),
        ("Shipper Contact", f"{trip.customer_name or '-'} | {trip.customer_phone or '-'}"),
        ("Consignee Contact", f"{trip.receiver_name or '-'} | {trip.receiver_phone or '-'}"),
        ("Planned Distance / Fuel", f"{trip.planned_distance or '-'} km | {trip.planned_fuel_liters or '-'} L"),
        ("Special Driver Instructions", trip.instructions or trip.receiver_notes or "Standard transit SOP"),
    ], st, cols=2))

    if trip.waypoints:
        flow.append(Spacer(1, 6))
        flow.append(_section_banner("En-Route Waypoints", st))
        wp_rows = [[
            Paragraph("#", st["tbl_hdr"]),
            Paragraph("STOP NAME", st["tbl_hdr"]),
            Paragraph("TYPE", st["tbl_hdr"]),
            Paragraph("NOTES", st["tbl_hdr"]),
        ]]
        usable_w = A4[0] - 28 * mm
        for i, wp in enumerate(trip.waypoints, start=1):
            if isinstance(wp, dict):
                wp_rows.append([
                    _p(str(i), st["tbl_cell"]),
                    _p(wp.get("name") or "-", st["tbl_cell"]),
                    _p(wp.get("stop_type") or "STOP", st["tbl_cell"]),
                    _p(wp.get("notes") or "-", st["tbl_cell"]),
                ])
        wt = Table(wp_rows, colWidths=[usable_w * 0.08, usable_w * 0.36, usable_w * 0.18, usable_w * 0.38], repeatRows=1)
        wt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), BRAND_TINT),
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        flow.append(wt)

    flow.append(Spacer(1, 8))
    flow.append(KeepTogether([_build_signature_section(ctx, st, include_driver_and_receiver=True)]))
    return flow


_BUILDERS = {
    "LORRY_RECEIPT": _build_lorry_receipt,
    "DELIVERY_CHALLAN": _build_delivery_challan,
    "FREIGHT_INVOICE": _build_freight_invoice,
    "POD_CERTIFICATE": _build_pod_certificate,
    "TRIP_SUMMARY": _build_trip_summary,
    "LOADING_UNLOADING_REPORT": _build_loading_unloading_report,
    "EXPENSE_REPORT": _build_expense_report,
    "DRIVER_TRIP_SHEET": _build_driver_trip_sheet,
}


def _validate_required_data(template_type: str, ctx: PdfBuildContext) -> None:
    missing: list[str] = []
    t = ctx.trip
    if not ctx.company or not ctx.company.company_name:
        missing.append("company profile")
    if not (t.origin_location or t.origin_address):
        missing.append("pickup location")
    if not (t.destination_location or t.destination_address):
        missing.append("delivery destination")

    if template_type == "LORRY_RECEIPT":
        if not ctx.vehicle:
            missing.append("assigned vehicle")
        if not ctx.driver:
            missing.append("assigned driver")
        if not (t.customer_name or t.receiver_name or t.receiver_company):
            missing.append("consignor or consignee details")
    elif template_type == "DELIVERY_CHALLAN":
        if not ctx.vehicle:
            missing.append("assigned vehicle")
        if not (t.customer_name or t.receiver_name or t.receiver_company):
            missing.append("consignor or consignee details")
    elif template_type == "FREIGHT_INVOICE":
        if not (t.customer_name or t.receiver_company or t.receiver_name):
            missing.append("billing party (customer or consignee)")
        if t.revenue is None or float(t.revenue) <= 0:
            missing.append("freight revenue amount")
    elif template_type == "POD_CERTIFICATE":
        if not ctx.pod:
            missing.append("submitted Proof of Delivery (POD)")
    elif template_type == "EXPENSE_REPORT":
        if not ctx.expenses:
            missing.append("at least one recorded trip expense")
    elif template_type == "DRIVER_TRIP_SHEET":
        if not ctx.driver:
            missing.append("assigned driver")
        if not ctx.vehicle:
            missing.append("assigned vehicle")

    if missing:
        raise PdfValidationError(missing, template_type)


class PdfGenerationService:
    """Assembles real trip domain state and renders A4 PDF bytes via ReportLab."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def generate_trip_pdf(
        self,
        *,
        trip_id: int,
        company_id: int,
        template_type: str,
        generated_by_name: str,
        version: int = 1,
        options: Optional[Dict[str, Any]] = None,
    ) -> GeneratedPdfResult:
        canon = canonicalize_pdf_template(template_type)
        if not canon or canon not in _BUILDERS:
            raise ValueError(f"Unsupported PDF template: {template_type}")

        trip = (
            await self._db.execute(
                select(Trip).where(Trip.id == trip_id, Trip.company_id == company_id)
            )
        ).scalars().first()
        if not trip:
            raise ValueError(f"Trip {trip_id} not found")

        company = await self._db.get(Company, company_id)
        if not company:
            raise ValueError(f"Company {company_id} not found")

        corporate_entity = (
            await self._db.execute(
                select(PermitEntity)
                .where(PermitEntity.company_id == company_id, PermitEntity.status == "ACTIVE")
                .order_by(PermitEntity.id.asc())
                .limit(1)
            )
        ).scalars().first()

        vehicle = await self._db.get(Vehicle, trip.vehicle_id) if trip.vehicle_id else None
        if vehicle and vehicle.company_id != company_id:
            vehicle = None

        driver = await self._db.get(Driver, trip.driver_id) if trip.driver_id else None
        if driver and driver.company_id != company_id:
            driver = None

        pod = (
            await self._db.execute(
                select(ProofOfDelivery)
                .where(ProofOfDelivery.trip_id == trip.id, ProofOfDelivery.company_id == company_id)
                .order_by(desc(ProofOfDelivery.id))
                .limit(1)
            )
        ).scalars().first()

        start_selfie = (
            await self._db.execute(
                select(TripStartSelfie)
                .where(TripStartSelfie.trip_id == trip.id, TripStartSelfie.company_id == company_id)
                .order_by(desc(TripStartSelfie.captured_at))
                .limit(1)
            )
        ).scalars().first()

        expenses = list(
            (
                await self._db.execute(
                    select(Expense)
                    .where(Expense.trip_id == trip.id, Expense.company_id == company_id)
                    .order_by(Expense.created_at.asc())
                )
            ).scalars().all()
        )

        inspections = []
        if trip.vehicle_id:
            inspections = list(
                (
                    await self._db.execute(
                        select(VehicleInspection)
                        .where(
                            VehicleInspection.vehicle_id == trip.vehicle_id,
                            VehicleInspection.company_id == company_id,
                        )
                        .order_by(desc(VehicleInspection.created_at))
                        .limit(5)
                    )
                ).scalars().all()
            )

        trip_docs = list(
            (
                await self._db.execute(
                    select(Document)
                    .where(
                        Document.trip_id == trip.id,
                        Document.company_id == company_id,
                        Document.is_current == True,
                    )
                    .order_by(Document.created_at.desc())
                )
            ).scalars().all()
        )

        now_utc = datetime.now(timezone.utc)
        # Ensure authoritative LR number exists on Trip when LR/Challan/Invoice are generated
        if not trip.lr_number and canon in ("LORRY_RECEIPT", "DELIVERY_CHALLAN", "FREIGHT_INVOICE"):
            trip.lr_number = f"LR-{company.id:03d}-{now_utc.year}-{trip.id:05d}"
            self._db.add(trip)
            await self._db.flush()

        doc_num_prefixes = {
            "LORRY_RECEIPT": trip.lr_number or f"LR-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
            "DELIVERY_CHALLAN": f"DC-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
            "FREIGHT_INVOICE": f"INV-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
            "POD_CERTIFICATE": f"POD-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
            "TRIP_SUMMARY": f"SUM-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
            "LOADING_UNLOADING_REPORT": f"LUR-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
            "EXPENSE_REPORT": f"EXP-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
            "DRIVER_TRIP_SHEET": f"DTS-{company.id:03d}-{now_utc.year}-{trip.id:05d}",
        }
        document_number = doc_num_prefixes[canon]
        verification_code = f"VHN-{secrets.token_hex(6).upper()}"

        ctx = PdfBuildContext(
            trip=trip,
            company=company,
            corporate_entity=corporate_entity,
            vehicle=vehicle,
            driver=driver,
            pod=pod,
            start_selfie=start_selfie,
            expenses=expenses,
            inspections=inspections,
            trip_documents=trip_docs,
            template_type=canon,
            document_number=document_number,
            version=version,
            verification_code=verification_code,
            generated_at=now_utc,
            generated_by_name=generated_by_name,
            options=options or {},
        )

        _validate_required_data(canon, ctx)

        buf = io.BytesIO()
        st = _styles()
        title = TEMPLATE_DEFAULT_NAMES[canon]
        doc = SimpleDocTemplate(
            buf,
            pagesize=A4,
            leftMargin=14 * mm,
            rightMargin=14 * mm,
            topMargin=14 * mm,
            bottomMargin=18 * mm,
            title=f"{title} - {document_number}",
            author=company.company_name,
        )
        flowables = _BUILDERS[canon](ctx, st)

        footer_meta = {
            "doc_no": f"{document_number} (v{version})",
            "verification_code": verification_code,
            "generated_at": _fmt_dt(now_utc),
        }
        doc.build(
            flowables,
            canvasmaker=lambda *args, **kwargs: _VahanNumberedCanvas(*args, footer_meta=footer_meta, **kwargs),
        )
        pdf_bytes = buf.getvalue()
        safe_trip = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (trip.trip_id or str(trip.id)))
        filename = f"{canon.lower()}_{safe_trip}_v{version}.pdf"

        return GeneratedPdfResult(
            pdf_bytes=pdf_bytes,
            filename=filename,
            title=f"{title} — {document_number}",
            category=TEMPLATE_TO_DOCUMENT_CATEGORY[canon],
            document_number=document_number,
            verification_code=verification_code,
            template_type=canon,
        )
