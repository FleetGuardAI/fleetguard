"""
FleetGuard â€” File Upload Service
FG-SEC-007: Deep structural file validation, metadata sanitization,
decompression bomb prevention, and server-controlled storage paths.
"""

import io
import os
import re
import time
import uuid
import hashlib
import logging
import threading
import urllib.parse
from typing import Dict, Iterable, List, Optional, Tuple, Union, Any
from fastapi import UploadFile, HTTPException, status
try:
    from PIL import Image, UnidentifiedImageError
except ImportError:
    Image = None
    UnidentifiedImageError = Exception

try:
    import pypdf
    from pypdf.errors import PdfReadError
except ImportError:
    pypdf = None
    PdfReadError = Exception

from config import settings

try:
    from supabase import create_client, Client
except ImportError:
    Client = None
    create_client = None

logger = logging.getLogger("fleetguard.storage")

# Configure Pillow decompression bomb protection
MAX_IMAGE_PIXELS = 25_000_000  # Max 25 megapixels
if Image is not None:
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
MAX_DIMENSION = 8192                 # Max width or height

ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp"
}

MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}

UNTRUSTED_DOCUMENT_EXTENSIONS = {
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "html", "htm", "xml", "svg", "txt", "csv", "json", "rtf", "odt"
}

SAFE_RASTER_IMAGE_EXTENSIONS = {
    "png", "jpg", "jpeg", "webp"
}

MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_OCR_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


async def read_bounded_file(file: UploadFile, max_bytes: int = MAX_FILE_SIZE_BYTES) -> bytes:
    """
    FG-SEC-029: Safely stream and read uploaded file with hard memory bounding.
    Prevents unbounded memory consumption and OOM DoS attacks.
    """
    chunk_size = 64 * 1024  # 64 KB chunks
    buffer = bytearray()
    
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {max_mb}MB."
            )
    return bytes(buffer)

DANGEROUS_CONTENT_SIGNATURES = (
    b"<html", b"<!doctype", b"<script", b"<svg", b"<?php", b"<xml", b"javascript:",
    b"vbscript:", b"onload=", b"onerror=", b"system(", b"passthru(", b"exec(", b"eval("
)

DANGEROUS_PDF_ACTIVE_TAGS = (
    b"/JavaScript", b"/JS", b"/Launch", b"/OpenAction", b"/EmbeddedFiles", b"/RichMedia"
)


def validate_and_sanitize_image(content: bytes) -> Tuple[bytes, str]:
    """
    FG-SEC-007: Deep structural validation of raster images using Pillow.
    Verifies actual image structure, enforces resolution limits against decompression bombs,
    and strips dangerous metadata (EXIF, scripts, embedded payloads) by re-encoding.
    """
    try:
        with Image.open(io.BytesIO(content)) as img:
            img.verify()
            img_format = img.format
    except (UnidentifiedImageError, SyntaxError, Exception) as e:
        logger.warning(f"Image structural verification failed: {e}")
        raise HTTPException(status_code=400, detail="Invalid, corrupted, or unsupported image structure.")

    format_to_mime = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp"
    }
    detected_mime = format_to_mime.get(img_format)
    if not detected_mime:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image format: '{img_format}'. Allowed formats: JPEG, PNG, WEBP."
        )

    # Decompression bomb prevention and sanitization
    try:
        with Image.open(io.BytesIO(content)) as img:
            width, height = img.size
            if width > MAX_DIMENSION or height > MAX_DIMENSION:
                raise HTTPException(
                    status_code=400,
                    detail=f"Image dimensions ({width}x{height}) exceed maximum allowed dimension ({MAX_DIMENSION}px)."
                )
            if width * height > MAX_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=400,
                    detail="Image exceeds maximum pixel limit (decompression bomb protection)."
                )

            # Re-encode to clean byte stream (stripping EXIF metadata and polyglots)
            out_buf = io.BytesIO()
            if detected_mime == "image/jpeg":
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                img.save(out_buf, format="JPEG", quality=92, optimize=True)
            elif detected_mime == "image/png":
                if img.mode in ("CMYK", "YCbCr", "LAB", "HSV"):
                    img = img.convert("RGB")
                elif img.mode in ("I", "I;16", "F", "1"):
                    img = img.convert("L")
                img.save(out_buf, format="PNG", optimize=True)
            elif detected_mime == "image/webp":
                if img.mode in ("CMYK", "I", "I;16", "F", "1"):
                    img = img.convert("RGBA")
                img.save(out_buf, format="WEBP", quality=92)
            else:
                out_buf.write(content)

            sanitized_bytes = out_buf.getvalue()
            return sanitized_bytes, detected_mime
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Image sanitization failed: {e}")
        raise HTTPException(status_code=400, detail="Failed to process image structure safely.")


MAX_PDF_PAGES = 50
MAX_ACTION_DEPTH = 10
MAX_ACTION_VISITS = 100
ALLOWED_URI_SCHEMES = frozenset({"http", "https"})


def _inspect_pdf_action(
    action_obj: Any,
    location: str,
    depth: int = 0,
    visited: Optional[set] = None,
    budget: Optional[list] = None
) -> None:
    """
    FG-SEC-007 Hardening: Recursively inspects PDF Action dictionaries with cycle detection,
    recursion depth limits, and object-visit budgets. Enforces strict URI scheme allowlist.
    Permits only safe HTTP/HTTPS hyperlinks and rejects active execution, scripts, or unsafe schemes.
    """
    if visited is None:
        visited = set()
    if budget is None:
        budget = [MAX_ACTION_VISITS]

    if not action_obj:
        return

    budget[0] -= 1
    if budget[0] <= 0:
        raise HTTPException(
            status_code=400,
            detail=f"PDF {location} exceeded maximum action inspection budget (possible complexity attack)."
        )

    if depth > MAX_ACTION_DEPTH:
        raise HTTPException(
            status_code=400,
            detail=f"PDF {location} exceeds maximum action recursion depth."
        )

    # Cycle detection for indirect object references or python objects
    obj_key = None
    if hasattr(action_obj, "indirect_reference") and action_obj.indirect_reference:
        ref = action_obj.indirect_reference
        obj_key = (getattr(ref, "idnum", id(action_obj)), getattr(ref, "generation", 0))
    else:
        obj_key = id(action_obj)

    if obj_key in visited:
        raise HTTPException(
            status_code=400,
            detail=f"PDF {location} contains circular action reference."
        )
    visited.add(obj_key)

    # Dereference indirect object if applicable
    resolved = action_obj.get_object() if hasattr(action_obj, "get_object") else action_obj
    if resolved is None:
        return

    # If resolved object is distinct, check cycles for resolved reference/identity
    if resolved is not action_obj:
        if hasattr(resolved, "indirect_reference") and resolved.indirect_reference:
            res_ref = resolved.indirect_reference
            res_key = (getattr(res_ref, "idnum", id(resolved)), getattr(res_ref, "generation", 0))
            if res_key in visited:
                raise HTTPException(
                    status_code=400,
                    detail=f"PDF {location} contains circular action reference."
                )
            visited.add(res_key)
        else:
            resolved_id = id(resolved)
            if resolved_id in visited:
                raise HTTPException(
                    status_code=400,
                    detail=f"PDF {location} contains circular action reference."
                )
            visited.add(resolved_id)

    # Handle arrays of actions (list, tuple, ArrayObject)
    if isinstance(resolved, (list, tuple)):
        for sub_a in resolved:
            _inspect_pdf_action(sub_a, location, depth + 1, visited, budget)
        return

    # Handle action dictionaries (dict, DictionaryObject)
    if isinstance(resolved, dict):
        s_type = str(resolved.get("/S", "")).lower()
        if any(bad in s_type for bad in ("javascript", "launch", "importdata", "gotor", "submitform", "richmedia", "rendition")):
            raise HTTPException(
                status_code=400,
                detail=f"PDF {location} contains disallowed action: {s_type}."
            )

        # Validate URI if action specifies /URI or if /URI key is present
        if "/URI" in resolved or s_type == "/uri":
            raw_uri = resolved.get("/URI")
            if raw_uri is not None:
                # Ensure URI values and scheme values use consistent string types
                if isinstance(raw_uri, bytes):
                    uri_str = raw_uri.decode("utf-8", errors="replace")
                else:
                    uri_str = str(raw_uri)
                uri_str = uri_str.strip()

                # Validate schemes using a robust URI parsing approach
                try:
                    parsed = urllib.parse.urlsplit(uri_str)
                    scheme = parsed.scheme.lower() if parsed.scheme else ""
                except Exception:
                    raise HTTPException(
                        status_code=400,
                        detail=f"PDF {location} contains malformed or unparseable URI."
                    )

                # Permit only explicitly approved URI schemes (http, https)
                if scheme not in ALLOWED_URI_SCHEMES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"PDF {location} contains disallowed URI scheme '{scheme}'. Only HTTP and HTTPS are permitted."
                    )

        # Check nested /Next action chains (arrays or dictionaries)
        if "/Next" in resolved:
            next_action = resolved.get("/Next")
            _inspect_pdf_action(next_action, f"{location} -> /Next", depth + 1, visited, budget)


def validate_pdf_structure(content: bytes) -> str:
    """
    FG-SEC-007 Hardening: Deep structural and active-content validation for PDF documents.
    1. Header and EOF trailer verification.
    2. Parsing PDF object tree and cross-reference table via pypdf.
    3. Rejection of encrypted/password-protected PDFs.
    4. Enforcement of maximum page count (<= 50 pages).
    5. Deep AST inspection of Document Catalog (/Root):
       - /OpenAction (Launch, JavaScript, URI actions)
       - /Names (/JavaScript, /EmbeddedFiles name trees)
       - /AA (Document-level additional actions)
       - /AcroForm (Form field script actions & dynamic XFA)
    6. Page-level inspection:
       - Page /AA (Page-level actions on open/close)
       - /Annots (Annotation actions: /Launch, /JavaScript, dangerous URIs, /Next chains)
    7. Raw stream inspection for active markers.

    NOTE: Structural inspection is defense-in-depth and eliminates active executable features,
    macros, and origin bypasses. It does not replace operational antivirus scanning.
    """
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF document: missing %PDF- header.")

    tail = content[-2048:] if len(content) > 2048 else content
    if b"%%EOF" not in tail:
        raise HTTPException(status_code=400, detail="Invalid or truncated PDF document: missing %%EOF marker.")

    # 1. Raw signature check for active dictionary markers (exclude compressed/ASCII85 stream payloads to avoid false positives)
    content_without_streams = re.sub(rb"stream\r?\n.*?endstream", b"stream\nendstream", content, flags=re.DOTALL)
    for tag in DANGEROUS_PDF_ACTIVE_TAGS:
        if tag in content_without_streams:
            logger.warning(f"PDF upload rejected: contains active feature {tag.decode('latin1', errors='ignore')}")
            raise HTTPException(
                status_code=400,
                detail="PDF document contains disallowed active features (e.g. JavaScript, Launch actions, or EmbeddedFiles)."
            )

    # 2. Structural parsing with pypdf
    if pypdf is not None:
        try:
            reader = pypdf.PdfReader(io.BytesIO(content), strict=False)

            # Policy: Reject encrypted or password-protected PDFs
            if reader.is_encrypted:
                logger.warning("PDF upload rejected: document is encrypted or password-protected.")
                raise HTTPException(
                    status_code=400,
                    detail="Encrypted or password-protected PDF files are not allowed."
                )

            # Policy: Enforce maximum page count limit
            num_pages = len(reader.pages)
            if num_pages > MAX_PDF_PAGES:
                logger.warning(f"PDF upload rejected: exceeds maximum page count ({num_pages} > {MAX_PDF_PAGES}).")
                raise HTTPException(
                    status_code=400,
                    detail=f"PDF exceeds maximum allowed page count of {MAX_PDF_PAGES} pages."
                )

            # Deep inspect Root Catalog
            root = reader.trailer.get("/Root")
            if root and hasattr(root, "get_object"):
                root = root.get_object()
            if root and isinstance(root, dict):
                # Check /OpenAction
                open_action = root.get("/OpenAction")
                if open_action is not None:
                    _inspect_pdf_action(open_action, "Catalog /OpenAction")
                    raise HTTPException(
                        status_code=400,
                        detail="PDF contains disallowed /OpenAction execution payload."
                    )

                # Check /AA (Additional Actions)
                if root.get("/AA"):
                    raise HTTPException(status_code=400, detail="PDF contains disallowed Document /AA actions.")

                # Check /Names for JavaScript or EmbeddedFiles
                names = root.get("/Names")
                if names and hasattr(names, "get_object"):
                    names = names.get_object()
                if names and isinstance(names, dict):
                    if names.get("/JavaScript") or names.get("/EmbeddedFiles"):
                        raise HTTPException(
                            status_code=400,
                            detail="PDF contains disallowed active /Names (JavaScript or EmbeddedFiles)."
                        )

                # Check /AcroForm for dynamic XFA or calculation scripts
                acro_form = root.get("/AcroForm")
                if acro_form and hasattr(acro_form, "get_object"):
                    acro_form = acro_form.get_object()
                if isinstance(acro_form, dict) and acro_form.get("/XFA"):
                    raise HTTPException(status_code=400, detail="PDF contains disallowed dynamic XFA form structure.")

            # Deep inspect Pages and Annotations
            for page_idx, page in enumerate(reader.pages):
                if page.get("/AA"):
                    raise HTTPException(
                        status_code=400,
                        detail=f"PDF page {page_idx + 1} contains disallowed active page actions (/AA)."
                    )

                annots = page.get("/Annots")
                if annots and hasattr(annots, "get_object"):
                    annots = annots.get_object()
                if annots and isinstance(annots, (list, tuple)):
                    for annot in annots:
                        annot_obj = annot.get_object() if hasattr(annot, "get_object") else annot
                        if isinstance(annot_obj, dict):
                            action = annot_obj.get("/A")
                            if action:
                                _inspect_pdf_action(action, f"page {page_idx + 1} annotation")

        except HTTPException:
            raise
        except (PdfReadError, Exception) as e:
            logger.warning(f"pypdf parser failed to parse PDF structure: {e}")
            raise HTTPException(
                status_code=400,
                detail="Invalid, malformed, or corrupted PDF document structure."
            )

    return "application/pdf"


def detect_mime_from_content(content: bytes) -> Optional[str]:
    """Compatibility helper for raw magic byte detection."""
    if not content:
        return None
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"RIFF") and len(content) >= 12 and content[8:12] == b"WEBP":
        return "image/webp"
    return None


class MockSupabaseStorage:
    class StorageMock:
        def __init__(self, store: dict):
            self._store = store
            self._bucket = "default"

        def from_(self, bucket):
            self._bucket = bucket
            return self

        def upload(self, file, path, file_options):
            data = file if isinstance(file, (bytes, bytearray)) else bytes(file)
            self._store[(self._bucket, path)] = bytes(data)

        def download(self, path):
            key = (self._bucket, path)
            if key not in self._store:
                raise FileNotFoundError(f"Mock storage object not found: {path}")
            return self._store[key]

        def create_signed_url(self, path, expires_in, **kwargs):
            return {"signedURL": f"https://mock-supabase.com/storage/v1/object/sign/{path}?token=mock"}

        def create_signed_urls(self, paths, expires_in, options=None, **kwargs):
            return [
                {
                    "path": p,
                    "signedURL": f"https://mock-supabase.com/storage/v1/object/sign/{p}?token=mock",
                    "error": None,
                }
                for p in (paths or [])
            ]

        def remove(self, paths):
            for p in paths or []:
                self._store.pop((self._bucket, p), None)

        def copy(self, from_path, to_path):
            src_key = (self._bucket, from_path)
            if src_key in self._store:
                self._store[(self._bucket, to_path)] = self._store[src_key]
            return {"Key": to_path}

    def __init__(self):
        self._objects: dict[tuple[str, str], bytes] = {}
        self.storage = self.StorageMock(self._objects)


class StorageService:
    """
    Supabase Storage Service
    Secures uploads with deep structural verification, metadata stripping,
    server-controlled filenames, and signed URLs.
    """

    _SIGN_SEMAPHORE = threading.Semaphore(6)
    _SIGNED_URL_CACHE_LOCK = threading.Lock()
    _SIGNED_URL_CACHE: Dict[Tuple[int, str, str, str], Tuple[str, float]] = {}

    def __init__(self):
        self._supabase = None
        self.bucket = settings.SUPABASE_STORAGE_BUCKET or "fleetguard-uploads"

    @property
    def supabase(self):
        if not self._supabase:
            if not (settings.SUPABASE_URL and settings.SUPABASE_KEY and create_client):
                import sys
                if "pytest" in sys.modules:
                    self._supabase = MockSupabaseStorage()
                    logger.info("StorageService initialized with MockSupabaseStorage for testing.")
                    return self._supabase

                raise HTTPException(status_code=503, detail="Storage service is unavailable. Supabase configuration is missing.")

            self._supabase = create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY)
            logger.info(f"StorageService initialized with Supabase (bucket: {self.bucket})")
        return self._supabase

    def _validate_and_sanitize(self, content: bytes, client_content_type: Optional[str] = None) -> Tuple[bytes, str]:
        if not content or len(content) == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty (0 bytes).")

        if len(content) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"File exceeds maximum allowed size of {MAX_FILE_SIZE_BYTES // (1024 * 1024)}MB."
            )

        # Binary/script active content blocking
        head_sample = content[:4096].lower()
        if any(sig in head_sample for sig in DANGEROUS_CONTENT_SIGNATURES):
            raise HTTPException(status_code=400, detail="File contains disallowed active script or HTML content.")
        if content.startswith(b"MZ") or content.startswith(b"\x7fELF"):
            raise HTTPException(status_code=400, detail="Executable files are strictly forbidden.")

        # Structural inspection by format
        if content.startswith(b"%PDF-"):
            detected_mime = validate_pdf_structure(content)
            sanitized_content = content
        elif content.startswith(b"\xff\xd8\xff") or content.startswith(b"\x89PNG\r\n\x1a\n") or (content.startswith(b"RIFF") and len(content) >= 12 and content[8:12] == b"WEBP"):
            sanitized_content, detected_mime = validate_and_sanitize_image(content)
        else:
            raise HTTPException(
                status_code=400,
                detail="Unsupported or invalid file content. Allowed formats: PNG, JPEG, WEBP, and PDF."
            )

        # Correlation with client Content-Type
        if client_content_type and client_content_type != "application/octet-stream":
            normalized_client = client_content_type.strip().lower()
            if normalized_client == "image/jpg":
                normalized_client = "image/jpeg"
            if normalized_client != detected_mime:
                raise HTTPException(
                    status_code=400,
                    detail=f"Content-Type mismatch: header claims '{client_content_type}', but actual content is '{detected_mime}'."
                )

        return sanitized_content, detected_mime

    def _sanitize_folder(self, folder: str, company_id: Optional[int] = None) -> str:
        """Sanitizes folder path against directory traversal and special characters, optionally scoping to tenant."""
        parts = [p for p in folder.strip("/\\").split("/") if p and p not in (".", "..")]
        clean_parts = [re.sub(r"[^a-zA-Z0-9_\-]", "", p) for p in parts]
        if company_id is not None:
            comp_prefix = f"company_{company_id}"
            if not clean_parts or clean_parts[0] != comp_prefix:
                clean_parts.insert(0, comp_prefix)
        sanitized = "/".join(p for p in clean_parts if p)
        return sanitized if sanitized else "general"

    async def upload_file_with_metadata(
        self,
        file: UploadFile,
        folder: str = "general",
        filename: Optional[str] = None,
        company_id: Optional[int] = None,
    ) -> Tuple[str, int, str]:
        """Save uploaded file and return (object_path, size_bytes, sha256_hex)."""
        raw_content = await read_bounded_file(file, MAX_FILE_SIZE_BYTES)
        sanitized_content, detected_mime = self._validate_and_sanitize(raw_content, file.content_type)
        safe_ext = MIME_TO_EXT[detected_mime]
        safe_folder = self._sanitize_folder(folder, company_id=company_id)

        server_filename = f"{uuid.uuid4().hex}{safe_ext}"
        object_path = f"{safe_folder}/{server_filename}"
        sha256_hex = hashlib.sha256(sanitized_content).hexdigest()
        size_bytes = len(sanitized_content)

        try:
            import asyncio
            await asyncio.to_thread(
                self.supabase.storage.from_(self.bucket).upload,
                file=sanitized_content,
                path=object_path,
                file_options={"content-type": detected_mime},
            )
            logger.info(f"File stored in Supabase: {object_path} ({size_bytes} bytes)")
            return object_path, size_bytes, sha256_hex
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to upload to Supabase: {e}")
            raise HTTPException(status_code=503, detail="Document storage temporarily unavailable. Please retry.")

    async def upload_file(
        self,
        file: UploadFile,
        folder: str = "general",
        filename: Optional[str] = None,
        company_id: Optional[int] = None,
    ) -> str:
        """
        Save uploaded file with structural validation and server-controlled filename.
        Returns object path formatted as `{folder}/{uuid}.{ext}`.
        """
        object_path, _size, _digest = await self.upload_file_with_metadata(
            file=file,
            folder=folder,
            filename=filename,
            company_id=company_id,
        )
        return object_path

    async def upload_bytes_with_metadata(
        self,
        data: bytes,
        folder: str,
        filename: Optional[str] = None,
        content_type: str = "application/octet-stream",
        company_id: Optional[int] = None,
    ) -> Tuple[str, int, str]:
        """Save raw bytes and return (object_path, size_bytes, sha256_hex)."""
        sanitized_content, detected_mime = self._validate_and_sanitize(data, content_type)
        safe_ext = MIME_TO_EXT[detected_mime]
        safe_folder = self._sanitize_folder(folder, company_id=company_id)

        server_filename = f"{uuid.uuid4().hex}{safe_ext}"
        object_path = f"{safe_folder}/{server_filename}"
        sha256_hex = hashlib.sha256(sanitized_content).hexdigest()
        size_bytes = len(sanitized_content)

        try:
            import asyncio
            await asyncio.to_thread(
                self.supabase.storage.from_(self.bucket).upload,
                file=sanitized_content,
                path=object_path,
                file_options={"content-type": detected_mime},
            )
            logger.info(f"Bytes stored in Supabase: {object_path} ({size_bytes} bytes)")
            return object_path, size_bytes, sha256_hex
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to upload bytes to Supabase: {e}")
            raise HTTPException(status_code=503, detail="Document storage temporarily unavailable. Please retry.")

    async def upload_bytes(
        self,
        data: bytes,
        folder: str,
        filename: Optional[str] = None,
        content_type: str = "application/octet-stream",
        company_id: Optional[int] = None,
    ) -> str:
        """Save raw bytes with structural validation and server-controlled filename."""
        object_path, _size, _digest = await self.upload_bytes_with_metadata(
            data=data,
            folder=folder,
            filename=filename,
            content_type=content_type,
            company_id=company_id,
        )
        return object_path

    async def upload_bytes_to_exact_path(
        self,
        data: bytes,
        object_path: str,
        content_type: str = "application/octet-stream",
        expected_company_id: Optional[int] = None,
    ) -> Tuple[str, int, str, str]:
        """
        Validate, sanitize, and upload raw bytes to a caller-controlled safe path
        (e.g. `staging/{org_id}/{upload_id}.{ext}`).
        Returns (final_path, size_bytes, detected_mime, sha256_hex).
        """
        if not self._is_valid_storage_path(object_path, expected_company_id=expected_company_id):
            raise HTTPException(status_code=400, detail="Invalid or cross-tenant storage path.")
        sanitized_content, detected_mime = self._validate_and_sanitize(data, content_type)
        safe_ext = MIME_TO_EXT[detected_mime]
        base, cur_ext = os.path.splitext(object_path.strip())
        final_path = f"{base}{safe_ext}" if cur_ext.lower() != safe_ext else object_path.strip()
        sha256_hex = hashlib.sha256(sanitized_content).hexdigest()
        size_bytes = len(sanitized_content)

        try:
            import asyncio
            await asyncio.to_thread(
                self.supabase.storage.from_(self.bucket).upload,
                file=sanitized_content,
                path=final_path,
                file_options={"content-type": detected_mime},
            )
            logger.info(f"Bytes stored in Supabase: {final_path} ({size_bytes} bytes)")
            return final_path, size_bytes, detected_mime, sha256_hex
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to upload bytes to exact path {final_path}: {e}")
            raise HTTPException(status_code=503, detail="Document storage temporarily unavailable. Please retry.")

    async def move_object(
        self,
        source_path: str,
        dest_path: str,
        expected_company_id: Optional[int] = None,
    ) -> str:
        """
        Move an object from `source_path` to `dest_path` in Supabase Storage
        (copy + remove), enforcing safe path and tenant checks.
        """
        if not self._is_valid_storage_path(source_path, expected_company_id=expected_company_id):
            raise HTTPException(status_code=403, detail="Invalid or cross-tenant source storage path.")
        if not self._is_valid_storage_path(dest_path, expected_company_id=expected_company_id):
            raise HTTPException(status_code=403, detail="Invalid or cross-tenant destination storage path.")
        clean_src = source_path.strip()
        clean_dst = dest_path.strip()
        if clean_src == clean_dst:
            return clean_dst

        import asyncio
        try:
            await asyncio.to_thread(
                self.supabase.storage.from_(self.bucket).copy,
                clean_src,
                clean_dst,
            )
        except Exception:
            raw_bytes = await self.download_bytes_async(clean_src, expected_company_id=expected_company_id)
            mime_guess = detect_mime_from_content(raw_bytes) or "application/octet-stream"
            await asyncio.to_thread(
                self.supabase.storage.from_(self.bucket).upload,
                file=raw_bytes,
                path=clean_dst,
                file_options={"content-type": mime_guess},
            )

        await self.delete_file(clean_src)
        return clean_dst

    def download_bytes(
        self,
        object_path: str,
        expected_company_id: Optional[int] = None,
    ) -> bytes:
        """Synchronously download file bytes from storage after tenant/path validation."""
        if not self._is_valid_storage_path(object_path, expected_company_id=expected_company_id):
            raise HTTPException(status_code=403, detail="Access denied to invalid or cross-tenant document path.")
        try:
            data = self.supabase.storage.from_(self.bucket).download(object_path.strip())
            if isinstance(data, bytearray):
                return bytes(data)
            if isinstance(data, bytes):
                return data
            raise HTTPException(status_code=404, detail="Stored document object not found.")
        except HTTPException:
            raise
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Stored document object not found.")
        except Exception as e:
            logger.error(f"Failed to download {object_path} from storage: {e}")
            raise HTTPException(status_code=502, detail="Unable to retrieve document from storage.")

    async def download_bytes_async(
        self,
        object_path: str,
        expected_company_id: Optional[int] = None,
    ) -> bytes:
        """Async wrapper to download stored bytes safely."""
        import asyncio
        return await asyncio.to_thread(self.download_bytes, object_path, expected_company_id)

    async def copy_to_company(
        self,
        source_path: str,
        target_company_id: int,
        folder: str = "driver_transfer_docs",
    ) -> Optional[str]:
        """Copy an existing stored object into target_company_id's namespace."""
        if not self._is_valid_storage_path(source_path):
            logger.warning("Refused to copy invalid storage path during transfer: %s", source_path)
            return None
        clean_src = source_path.strip()
        ext = ""
        if "." in clean_src.rsplit("/", 1)[-1]:
            candidate = "." + clean_src.rsplit(".", 1)[-1].lower()
            if len(candidate) <= 6 and candidate[1:].isalnum():
                ext = candidate
        dest_folder = self._sanitize_folder(folder, company_id=target_company_id)
        dest_path = f"{dest_folder}/{uuid.uuid4().hex}{ext}"
        try:
            import asyncio
            await asyncio.to_thread(
                self.supabase.storage.from_(self.bucket).copy,
                clean_src,
                dest_path,
            )
            return dest_path
        except Exception as e:
            logger.warning(
                "Failed to copy storage object %s into company_%s: %s",
                clean_src,
                target_company_id,
                e,
            )
            return None

    @staticmethod
    def is_safe_raster_image(object_path: str) -> bool:
        """Determines if the object is an approved raster image format safe for inline previews."""
        if not object_path:
            return False
        clean_path = object_path.split("?")[0].strip().lower()
        ext = clean_path.rsplit(".", 1)[-1] if "." in clean_path else ""
        return ext in SAFE_RASTER_IMAGE_EXTENSIONS

    def _is_valid_storage_path(self, object_path: str, expected_company_id: Optional[int] = None) -> bool:
        """Validate object key against path traversal, URL smuggling, and cross-tenant prefix mismatch."""
        if not object_path or not isinstance(object_path, str):
            return False
        raw = object_path.strip()
        if not raw or "\x00" in raw or "\\" in raw or raw.startswith("/") or "://" in raw:
            return False
        lowered = raw.lower()
        if "%2e" in lowered or "%2f" in lowered or "%5c" in lowered:
            return False
        segments = [seg for seg in raw.split("/") if seg]
        if any(seg in (".", "..") for seg in segments):
            return False
        if expected_company_id is not None:
            for seg in segments:
                m = re.fullmatch(r"company_(\d+)", seg)
                if m and int(m.group(1)) != int(expected_company_id):
                    return False
        return True

    def create_signed_url(
        self,
        object_path: str,
        expires_in: int = 3600,
        download: Optional[Union[bool, str]] = None,
        expected_company_id: Optional[int] = None,
    ) -> Optional[str]:
        """
        Generate temporary signed URL with resource-type-specific delivery policy.

        Policy:
        1. Sensitive documents & untrusted active-content formats (PDF, docs, text):
           - ALWAYS forced as attachment downloads (download=True or server-sanitized filename).
           - Inline browser execution in the SaaS origin is strictly prevented.
        2. Safe, validated raster images (PNG, JPEG, WEBP):
           - Delivered inline (download=False) by default to preserve legitimate preview
             workflows in web dashboard and mobile app (driver avatars, vehicle photos, trip selfies).
           - Forced as attachment if explicitly requested with download=True.
        3. Path traversal and cross-tenant ``company_<id>/`` object paths are rejected.
        """
        if not object_path:
            return None

        if not self._is_valid_storage_path(object_path, expected_company_id=expected_company_id):
            logger.warning(
                "Blocked unsafe or cross-tenant signed URL request (expected_company_id=%s)",
                expected_company_id,
            )
            return None

        # FG-SEC-027: Cap maximum lifetime to 3,600s (1 hour) to eliminate prolonged exposure risk
        expires_in = min(max(1, int(expires_in)), 3600)
        options = self._resolve_sign_options(object_path, download)
        cache_key = self._make_signed_cache_key(object_path, options)

        cached_url = self._get_cached_signed_url(cache_key)
        if cached_url:
            return cached_url

        try:
            with self._SIGN_SEMAPHORE:
                res = self.supabase.storage.from_(self.bucket).create_signed_url(
                    path=object_path,
                    expires_in=expires_in,
                    options=options,
                )
            signed = res.get("signedURL") or res.get("signedUrl") if isinstance(res, dict) else None
            if signed:
                self._put_cached_signed_url(cache_key, signed, expires_in)
            return signed
        except Exception as e:
            logger.error(f"Failed to generate signed URL for {object_path}: {e}")
            return None

    def _resolve_sign_options(
        self,
        object_path: str,
        download: Optional[Union[bool, str]],
    ) -> dict:
        clean_path = object_path.split("?")[0].strip().lower()
        ext = clean_path.rsplit(".", 1)[-1] if "." in clean_path else ""
        options: dict = {}
        if ext in UNTRUSTED_DOCUMENT_EXTENSIONS or not self.is_safe_raster_image(object_path):
            if isinstance(download, str) and download.strip():
                safe_name = os.path.basename(download.strip())
                options["download"] = safe_name if safe_name else True
            else:
                options["download"] = True
        else:
            if download is True:
                options["download"] = True
            elif isinstance(download, str) and download.strip():
                options["download"] = os.path.basename(download.strip())
        return options

    def _make_signed_cache_key(
        self,
        object_path: str,
        options: dict,
    ) -> Tuple[int, str, str, str]:
        dl_val = options.get("download")
        dl_key = f"dl:{dl_val}" if dl_val is not None else "inline"
        return (id(self.supabase), self.bucket, object_path, dl_key)

    def _get_cached_signed_url(
        self,
        cache_key: Tuple[int, str, str, str],
    ) -> Optional[str]:
        now_mono = time.monotonic()
        with self._SIGNED_URL_CACHE_LOCK:
            entry = self._SIGNED_URL_CACHE.get(cache_key)
            if not entry:
                return None
            url, expires_at = entry
            if now_mono < expires_at:
                return url
            self._SIGNED_URL_CACHE.pop(cache_key, None)
            return None

    def _put_cached_signed_url(
        self,
        cache_key: Tuple[int, str, str, str],
        signed_url: str,
        expires_in: int,
    ) -> None:
        ttl = min(max(expires_in - 30, 30), 300)
        if expires_in <= 30:
            ttl = max(1, expires_in // 2)
        expires_at = time.monotonic() + ttl
        with self._SIGNED_URL_CACHE_LOCK:
            if len(self._SIGNED_URL_CACHE) > 2500:
                now_mono = time.monotonic()
                expired = [k for k, (_, exp) in self._SIGNED_URL_CACHE.items() if exp <= now_mono]
                for k in expired:
                    self._SIGNED_URL_CACHE.pop(k, None)
                if len(self._SIGNED_URL_CACHE) > 2500:
                    self._SIGNED_URL_CACHE.clear()
            self._SIGNED_URL_CACHE[cache_key] = (signed_url, expires_at)

    def create_signed_urls_batch(
        self,
        object_paths: Iterable[str],
        expires_in: int = 3600,
        download: Optional[Union[bool, str]] = None,
        expected_company_id: Optional[int] = None,
    ) -> Dict[str, Optional[str]]:
        """
        Batch-sign storage paths using in-memory TTL cache + Supabase create_signed_urls,
        preventing unbounded HTTP socket storms under high list volume.
        """
        expires_in = min(max(1, int(expires_in)), 3600)
        results: Dict[str, Optional[str]] = {}
        grouped_misses: Dict[str, Tuple[dict, List[str]]] = {}

        for raw_path in object_paths:
            if not raw_path or raw_path in results:
                if raw_path == "":
                    results[raw_path] = None
                continue
            if not self._is_valid_storage_path(raw_path, expected_company_id=expected_company_id):
                logger.warning(
                    "Blocked unsafe or cross-tenant batch signed URL request (expected_company_id=%s)",
                    expected_company_id,
                )
                results[raw_path] = None
                continue

            options = self._resolve_sign_options(raw_path, download)
            cache_key = self._make_signed_cache_key(raw_path, options)
            cached = self._get_cached_signed_url(cache_key)
            if cached:
                results[raw_path] = cached
                continue

            group_key = f"dl:{options.get('download')}" if "download" in options else "inline"
            if group_key not in grouped_misses:
                grouped_misses[group_key] = (options, [])
            grouped_misses[group_key][1].append(raw_path)

        if not grouped_misses:
            return results

        try:
            bucket_client = self.supabase.storage.from_(self.bucket)
        except Exception as exc:
            logger.error("Failed to acquire Supabase storage client for batch signing: %s", exc)
            for _, miss_paths in grouped_misses.values():
                for p in miss_paths:
                    results[p] = None
            return results

        has_batch_api = callable(getattr(bucket_client, "create_signed_urls", None))
        chunk_size = 50

        for options, miss_paths in grouped_misses.values():
            for i in range(0, len(miss_paths), chunk_size):
                chunk = miss_paths[i : i + chunk_size]
                batch_succeeded = False
                if has_batch_api:
                    try:
                        with self._SIGN_SEMAPHORE:
                            batch_res = bucket_client.create_signed_urls(
                                paths=chunk,
                                expires_in=expires_in,
                                options=options,
                            )
                        if isinstance(batch_res, list):
                            for idx, item in enumerate(batch_res):
                                if not isinstance(item, dict):
                                    continue
                                item_path = item.get("path") or (chunk[idx] if idx < len(chunk) else None)
                                signed = item.get("signedURL") or item.get("signedUrl")
                                if item_path and signed:
                                    results[item_path] = signed
                                    self._put_cached_signed_url(
                                        self._make_signed_cache_key(item_path, options),
                                        signed,
                                        expires_in,
                                    )
                            batch_succeeded = all(p in results for p in chunk)
                    except Exception as exc:
                        logger.warning(
                            "Supabase batch create_signed_urls failed (%d paths), falling back to bounded single calls: %s",
                            len(chunk),
                            exc,
                        )

                if not batch_succeeded:
                    for p in chunk:
                        if p not in results:
                            results[p] = self.create_signed_url(
                                p,
                                expires_in=expires_in,
                                download=download,
                                expected_company_id=expected_company_id,
                            )

        return results

    def create_preview_signed_url(
        self,
        object_path: str,
        expires_in: int = 900,
        expected_company_id: Optional[int] = None,
    ) -> Optional[str]:
        """Generate signed URL specifically for safe raster image preview in <img> tags (default 15m)."""
        return self.create_signed_url(
            object_path,
            expires_in=min(expires_in, 900),
            download=False,
            expected_company_id=expected_company_id,
        )

    def create_attachment_signed_url(
        self,
        object_path: str,
        filename: Optional[str] = None,
        expires_in: int = 3600,
        expected_company_id: Optional[int] = None,
    ) -> Optional[str]:
        """Generate signed URL explicitly forcing attachment download."""
        return self.create_signed_url(
            object_path,
            expires_in=expires_in,
            download=filename or True,
            expected_company_id=expected_company_id,
        )

    async def create_signed_url_async(
        self,
        object_path: str,
        expires_in: int = 3600,
        download: Optional[Union[bool, str]] = None,
        expected_company_id: Optional[int] = None,
    ) -> Optional[str]:
        """Async wrapper for create_signed_url."""
        import asyncio
        return await asyncio.to_thread(
            self.create_signed_url, object_path, expires_in, download, expected_company_id
        )

    async def create_preview_signed_url_async(
        self,
        object_path: str,
        expires_in: int = 900,
        expected_company_id: Optional[int] = None,
    ) -> Optional[str]:
        """Async wrapper for create_preview_signed_url."""
        import asyncio
        return await asyncio.to_thread(
            self.create_preview_signed_url, object_path, expires_in, expected_company_id
        )

    async def create_signed_urls_batch_async(
        self,
        object_paths: Iterable[str],
        expires_in: int = 3600,
        download: Optional[Union[bool, str]] = None,
        expected_company_id: Optional[int] = None,
        timeout_seconds: float = 8.0,
    ) -> Dict[str, Optional[str]]:
        """Async bounded wrapper for create_signed_urls_batch."""
        import asyncio
        paths_list = list(object_paths)
        if not paths_list:
            return {}
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(
                    self.create_signed_urls_batch,
                    paths_list,
                    expires_in,
                    download,
                    expected_company_id,
                ),
                timeout=timeout_seconds,
            )
        except Exception as exc:
            logger.warning("Async batch signed URL generation failed/timed out: %s", exc)
            return {}

    async def create_preview_signed_urls_batch_async(
        self,
        object_paths: Iterable[str],
        expires_in: int = 900,
        expected_company_id: Optional[int] = None,
        timeout_seconds: float = 8.0,
    ) -> Dict[str, Optional[str]]:
        """Async bounded batch wrapper for inline image preview signed URLs."""
        return await self.create_signed_urls_batch_async(
            object_paths,
            expires_in=min(expires_in, 900),
            download=False,
            expected_company_id=expected_company_id,
            timeout_seconds=timeout_seconds,
        )

    async def create_attachment_signed_url_async(
        self,
        object_path: str,
        filename: Optional[str] = None,
        expires_in: int = 3600,
        expected_company_id: Optional[int] = None,
    ) -> Optional[str]:
        """Async wrapper for create_attachment_signed_url."""
        import asyncio
        return await asyncio.to_thread(
            self.create_attachment_signed_url, object_path, filename, expires_in, expected_company_id
        )

    async def delete_file(self, object_path: str) -> bool:
        if not object_path:
            return False
        try:
            self.supabase.storage.from_(self.bucket).remove([object_path])
            logger.info(f"File deleted from Supabase: {object_path}")
            return True
        except Exception as e:
            logger.error("Failed to delete %s from Supabase: %s", object_path, e)
            return False

# Singleton instance
storage_service = StorageService()
