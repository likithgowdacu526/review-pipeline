"""Phase 2: Safe Source Code Ingestion (never executes uploaded code)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from config import Config


class IngestionError(ValueError):
    """Raised when uploaded or pasted source code fails validation."""


@dataclass
class IngestedSource:
    """Validated, immutable representation of ingested source code."""

    filename: str
    language: str
    source_code: str
    input_method: str  # "upload" or "paste"
    size_bytes: int
    line_count: int
    sha256: str
    numbered_lines: list[dict[str, object]]

    def to_dict(self) -> dict:
        return asdict(self)


def sanitize_source_filename(raw_name: str, default_ext: str = ".py") -> str:
    """Sanitize a user-supplied filename and enforce safe extension."""
    cleaned = secure_filename((raw_name or "").strip())
    if not cleaned:
        cleaned = f"pasted_snippet{default_ext}"
    return cleaned


def detect_language_from_filename(filename: str) -> str:
    """Determine supported language strictly from file extension."""
    ext = Path(filename).suffix.lower()
    if ext not in Config.ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(Config.ALLOWED_EXTENSIONS))
        raise IngestionError(
            f"Unsupported file type '{ext or 'none'}'. Only {allowed} files are accepted."
        )
    return Config.EXTENSION_TO_LANGUAGE[ext]


def format_numbered_lines(source_code: str) -> list[dict[str, object]]:
    """Return 1-based line-numbered structures for safe preview rendering."""
    lines = source_code.splitlines()
    return [{"number": idx + 1, "text": line} for idx, line in enumerate(lines)]


def format_numbered_text(source_code: str) -> str:
    """Return a plain-text line-numbered block for prompt context."""
    lines = source_code.splitlines()
    width = max(3, len(str(len(lines))))
    return "\n".join(f"{idx + 1:>{width}} | {line}" for idx, line in enumerate(lines))


def _validate_raw_text(raw_bytes: bytes, max_bytes: int) -> str:
    """Validate byte size, reject binary content, and decode UTF-8 safely."""
    if len(raw_bytes) == 0:
        raise IngestionError("Source code is empty. Provide non-empty Python or JavaScript code.")
    if len(raw_bytes) > max_bytes:
        raise IngestionError(
            f"Source size ({len(raw_bytes)} bytes) exceeds the {max_bytes} byte limit."
        )
    if b"\x00" in raw_bytes:
        raise IngestionError("Binary content detected. Only plain-text .py or .js files are allowed.")

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IngestionError(f"File must be valid UTF-8 text: {exc}") from exc

    if not text.strip():
        raise IngestionError("Source code contains only whitespace. Nothing to analyze.")

    # Normalize CRLF/CR to LF while preserving original content semantics
    return text.replace("\r\n", "\n").replace("\r", "\n")


def ingest_uploaded_file(
    file_storage: Optional[FileStorage],
    max_bytes: Optional[int] = None,
) -> IngestedSource:
    """Safely read and validate an uploaded .py or .js FileStorage without executing it."""
    limit = max_bytes if max_bytes is not None else Config.MAX_UPLOAD_BYTES

    if file_storage is None or not (file_storage.filename or "").strip():
        raise IngestionError("No file was provided. Please select a .py or .js file.")

    original_name = file_storage.filename.strip()
    ext = Path(original_name).suffix.lower()
    if ext not in Config.ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(Config.ALLOWED_EXTENSIONS))
        raise IngestionError(
            f"Invalid file extension '{ext or 'none'}'. Only {allowed} files are accepted."
        )

    sanitized_name = sanitize_source_filename(original_name, default_ext=ext)
    # Re-verify extension after secure_filename
    if Path(sanitized_name).suffix.lower() not in Config.ALLOWED_EXTENSIONS:
        sanitized_name = f"{Path(sanitized_name).stem or 'uploaded_file'}{ext}"

    language = detect_language_from_filename(sanitized_name)

    # Read up to limit + 1 bytes to fail fast on oversized files
    stream = file_storage.stream
    if hasattr(stream, "seek"):
        stream.seek(0)
    raw_bytes = stream.read(limit + 1)
    if len(raw_bytes) > limit:
        raise IngestionError(
            f"Uploaded file exceeds maximum allowed size of {limit // 1024} KB ({limit} bytes)."
        )

    source_code = _validate_raw_text(raw_bytes, limit)
    sha256 = hashlib.sha256(source_code.encode("utf-8")).hexdigest()
    numbered = format_numbered_lines(source_code)

    return IngestedSource(
        filename=sanitized_name,
        language=language,
        source_code=source_code,
        input_method="upload",
        size_bytes=len(source_code.encode("utf-8")),
        line_count=len(numbered),
        sha256=sha256,
        numbered_lines=numbered,
    )


def ingest_pasted_code(
    source_code: Optional[str],
    language: str,
    filename: Optional[str] = None,
    max_bytes: Optional[int] = None,
) -> IngestedSource:
    """Safely validate pasted source code from the web editor without executing it."""
    limit = max_bytes if max_bytes is not None else Config.MAX_UPLOAD_BYTES
    lang_norm = (language or "").strip().lower()
    if lang_norm not in ("python", "javascript"):
        raise IngestionError("Language must be 'python' or 'javascript'.")

    if source_code is None:
        raise IngestionError("No source code was submitted.")

    raw_bytes = source_code.encode("utf-8", errors="strict")
    validated_code = _validate_raw_text(raw_bytes, limit)

    default_ext = ".py" if lang_norm == "python" else ".js"
    raw_name = (filename or "").strip()
    if raw_name:
        sanitized_name = sanitize_source_filename(raw_name, default_ext=default_ext)
        if Path(sanitized_name).suffix.lower() != default_ext:
            sanitized_name = f"{Path(sanitized_name).stem}{default_ext}"
    else:
        sanitized_name = f"snippet{default_ext}"

    sha256 = hashlib.sha256(validated_code.encode("utf-8")).hexdigest()
    numbered = format_numbered_lines(validated_code)

    return IngestedSource(
        filename=sanitized_name,
        language=lang_norm,
        source_code=validated_code,
        input_method="paste",
        size_bytes=len(validated_code.encode("utf-8")),
        line_count=len(numbered),
        sha256=sha256,
        numbered_lines=numbered,
    )
