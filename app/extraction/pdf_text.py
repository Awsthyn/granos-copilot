"""Text of an uploaded PDF. The PDF itself is never stored (Neon free tier, Render ephemeral
disk): only this text is kept, as the evidence the reviewer checks against."""

import io

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_PDF_PAGES = 10


class PdfTextError(ValueError):
    """The PDF cannot be read as text (corrupt, encrypted, scanned, too long)."""


def pdf_to_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfTextError("el PDF está protegido con contraseña")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise PdfTextError(f"el PDF tiene más de {MAX_PDF_PAGES} páginas")
        pages = [page.extract_text() or "" for page in reader.pages]
    except PdfReadError as exc:
        raise PdfTextError(f"no se pudo leer el PDF ({exc})") from None
    text = "\n".join(p.strip() for p in pages if p.strip())
    if not text:
        raise PdfTextError(
            "el PDF no tiene texto extraíble (¿es un escaneo?); cargá la operación a mano"
        )
    return text
