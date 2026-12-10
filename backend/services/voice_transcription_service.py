"""
FleetGuard — Ephemeral Hinglish Voice Transcription Service

Validates uploaded audio in memory (<= 5 MB, allowed MIME types + magic bytes),
primes Speech-to-Text with Indian fleet terminology and up to 30 tenant-scoped active
vehicle registration numbers (zero PII/phone numbers), normalizes Devanagari digits
and vehicle plate spacing, and discards audio immediately without persisting to disk
or object storage.
"""

from __future__ import annotations

import os
import re
from typing import Any, Optional

from fastapi import HTTPException, UploadFile
from sqlalchemy import select

from infrastructure.llm.openai_provider import OpenAIProvider
from infrastructure.llm.provider import LLMProvider
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import VoiceTranscribeResponse

MAX_AUDIO_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_AUDIO_MIMES = frozenset({
    "audio/webm",
    "audio/mp4",
    "audio/mpeg",
    "audio/ogg",
    "audio/wav",
})
_AUDIO_MIME_ALIASES = {
    "audio/mp3": "audio/mpeg",
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "video/webm": "audio/webm",
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
}
_DEFAULT_EXT_BY_MIME = {
    "audio/webm": ".webm",
    "audio/mp4": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
}
_FLEET_VOCAB = "diesel, FASTag, bhatta, odometer, khata, challan, kanta parchi, receipt"
_DEVANAGARI_TO_ASCII = str.maketrans("०१२३४५६७८९", "0123456789")
_INDIAN_PLATE_RE = re.compile(
    r"\b([A-Za-z]{2})[\s-]+(\d{1,2})[\s-]+([A-Za-z]{1,3})[\s-]+(\d{1,4})\b"
)


def _normalize_audio_mime(content_type: Optional[str]) -> str:
    base = (content_type or "").split(";", 1)[0].strip().lower()
    return _AUDIO_MIME_ALIASES.get(base, base)


def _validate_audio_magic(raw_bytes: bytes, mime_type: str) -> bool:
    if len(raw_bytes) < 4:
        return False
    if mime_type == "audio/webm":
        return raw_bytes.startswith(b"\x1a\x45\xdf\xa3")
    if mime_type == "audio/mp4":
        return len(raw_bytes) >= 8 and raw_bytes[4:8] == b"ftyp"
    if mime_type == "audio/mpeg":
        return raw_bytes.startswith(b"ID3") or (
            len(raw_bytes) >= 2 and raw_bytes[0] == 0xFF and (raw_bytes[1] & 0xE0) == 0xE0
        )
    if mime_type == "audio/ogg":
        return raw_bytes.startswith(b"OggS")
    if mime_type == "audio/wav":
        return raw_bytes.startswith(b"RIFF") and len(raw_bytes) >= 12 and raw_bytes[8:12] == b"WAVE"
    return False


def normalize_hinglish_transcript(text: str) -> str:
    """Convert Devanagari digits to ASCII and standardize Indian plate spacing."""
    if not text:
        return ""
    ascii_digits = text.translate(_DEVANAGARI_TO_ASCII)
    normalized = _INDIAN_PLATE_RE.sub(
        lambda m: f"{m.group(1).upper()}-{m.group(2)}-{m.group(3).upper()}-{m.group(4)}",
        ascii_digits,
    )
    return re.sub(r"\s+", " ", normalized).strip()


class VoiceTranscriptionService:
    """
    Processes ephemeral in-memory fleet audio and returns normalized Hinglish/English text.
    """

    def __init__(
        self,
        db: Any,
        company_id: int,
        llm_provider: Optional[LLMProvider] = None,
    ):
        session = getattr(db, "session", None) or getattr(db, "_session", None)
        self.db = session if session is not None else db
        self.company_id = int(company_id)
        self.llm_provider = llm_provider or OpenAIProvider()

    async def _read_ephemeral_audio(self, file: UploadFile) -> bytes:
        buf = bytearray()
        while True:
            chunk = await file.read(64 * 1024)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > MAX_AUDIO_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail="Audio file exceeds maximum allowed size of 5MB.",
                )
        return bytes(buf)

    async def _build_priming_prompt(self) -> str:
        plates = (
            await self.db.execute(
                select(Vehicle.registration_number)
                .where(
                    Vehicle.company_id == self.company_id,
                    Vehicle.status == VehicleStatus.ACTIVE,
                )
                .order_by(Vehicle.id.asc())
                .limit(30)
            )
        ).scalars().all()
        cleaned_plates = [str(p).strip() for p in plates if p and str(p).strip()]
        if cleaned_plates:
            return f"Indian fleet voice command ({_FLEET_VOCAB}). Vehicles: {', '.join(cleaned_plates)}"
        return f"Indian fleet voice command ({_FLEET_VOCAB})."

    async def transcribe(self, file: UploadFile) -> VoiceTranscribeResponse:
        mime_type = _normalize_audio_mime(file.content_type)
        if mime_type not in ALLOWED_AUDIO_MIMES:
            raise HTTPException(
                status_code=400,
                detail="Unsupported audio format. Allowed types: webm, mp4, mpeg, ogg, wav.",
            )

        audio_bytes = await self._read_ephemeral_audio(file)
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

        if not _validate_audio_magic(audio_bytes, mime_type):
            raise HTTPException(
                status_code=400,
                detail="Invalid audio file header for declared audio format.",
            )

        prompt = await self._build_priming_prompt()
        safe_ext = _DEFAULT_EXT_BY_MIME.get(mime_type, ".webm")
        raw_name = os.path.basename((file.filename or "").strip()) or f"voice{safe_ext}"
        if "." not in raw_name:
            raw_name = f"{raw_name}{safe_ext}"

        stt_res = await self.llm_provider.transcribe_audio(
            audio_bytes=audio_bytes,
            filename=raw_name[:120],
            mime_type=mime_type,
            prompt=prompt,
        )
        # Drop strong reference to ephemeral audio buffer as soon as STT returns
        del audio_bytes

        transcript = normalize_hinglish_transcript(str(stt_res.get("transcript") or ""))
        detected_language = str(stt_res.get("detected_language") or "hi-IN")
        duration_sec = stt_res.get("duration_sec")

        return VoiceTranscribeResponse(
            transcript=transcript,
            detected_language=detected_language,
            duration_sec=float(duration_sec) if duration_sec is not None else None,
        )
