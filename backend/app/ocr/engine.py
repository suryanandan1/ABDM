"""OCR engines: OCR.space when OCR_SPACE_API_KEY is set, otherwise Mistral OCR."""
import base64
from io import BytesIO

import httpx
from PIL import Image, ImageOps

from app.ai import AIError, client, provider_errors
from app.config import settings


OCR_SPACE_FILETYPES = {"application/pdf": "PDF", "image/png": "PNG", "image/jpeg": "JPG", "image/gif": "GIF"}


def fit_image(data: bytes, content_type: str, max_bytes: int) -> tuple[bytes, str]:
    """Shrink a photo/scan to a JPEG under max_bytes (OCR.space free keys reject files over ~1 MB).

    Phone photos of handwritten notes are often 2-5 MB; without this they fail with "File too large".
    Long side is kept at >= 1600 px where possible so handwriting stays legible.
    """
    if content_type in OCR_SPACE_FILETYPES and content_type != "application/pdf" and len(data) <= max_bytes:
        return data, content_type
    try:
        img = ImageOps.exif_transpose(Image.open(BytesIO(data)))
    except Exception as exc:
        raise AIError("The image could not be opened; upload a PDF, PNG or JPG") from exc
    if img.mode not in ("RGB", "L"):
        background = Image.new("RGB", img.size, "white")
        background.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[-1])
        img = background
    for side in (2600, 2200, 1800, 1600, 1300, 1000):
        candidate = img.copy()
        candidate.thumbnail((side, side), Image.LANCZOS)
        for quality in (90, 80, 70):
            out = BytesIO()
            candidate.save(out, "JPEG", quality=quality, optimize=True)
            if out.tell() <= max_bytes:
                return out.getvalue(), "image/jpeg"
    raise AIError("The image is too large for OCR.space even after compression; upload a smaller scan")


def _ocr_space_call(data: bytes, content_type: str, engine: int) -> str:
    filetype = OCR_SPACE_FILETYPES[content_type]
    try:
        response = httpx.post(
            settings.ocr_space_url, headers={"apikey": settings.ocr_space_api_key}, timeout=180,
            files={"file": (f"document.{filetype.lower()}", data, content_type)},
            data={"language": "auto" if engine >= 2 else "eng", "OCREngine": str(engine),
                  "filetype": filetype, "detectOrientation": "true", "scale": "true", "isTable": "true"})
    except httpx.RequestError as exc:
        raise AIError("Could not reach OCR.space") from exc
    if response.status_code in (401, 403):
        raise AIError("OCR.space API key is invalid (check OCR_SPACE_API_KEY)")
    try:
        result = response.json()
    except ValueError:  # OCR.space answers some errors (e.g. rate limit) with plain text
        raise AIError(f"OCR.space error {response.status_code}: {response.text[:200]}") from None
    if not isinstance(result, dict):
        raise AIError(f"OCR.space error: {str(result)[:200]}")
    if result.get("error"):  # e.g. HTTP 413 {"error": "E556: File too large. Max 1.5 MB for Free Plan ..."}
        raise AIError(f"OCR.space error: {str(result['error'])[:200]}")
    pages = result.get("ParsedResults") or []
    text = "\n\n".join((p.get("ParsedText") or "").strip() for p in pages if p.get("FileParseExitCode") == 1).strip()
    if not text and (result.get("IsErroredOnProcessing") or response.status_code >= 400):
        message = result.get("ErrorMessage") or [p.get("ErrorMessage") for p in pages if p.get("ErrorMessage")]
        message = "; ".join(map(str, message)) if isinstance(message, list) else message
        raise AIError(f"OCR.space could not read the document: {message or f'HTTP {response.status_code}'}")
    return text


def ocr_space(data: bytes, content_type: str) -> str:
    """Read the text of a PDF or image with OCR.space (https://ocr.space/ocrapi).

    Engine 3 reads handwriting and marks ticked boxes with a check mark, so it is tried first; if it fails
    (it is slower and has its own quota) the call is repeated with engine 2.
    """
    if content_type == "application/pdf":
        if len(data) > settings.ocr_space_max_kb * 1024:
            raise AIError(f"PDF is larger than {settings.ocr_space_max_kb} KB, the OCR.space limit for this key; "
                          "upload the pages as images or a smaller PDF")
    elif content_type.startswith("image/"):
        data, content_type = fit_image(data, content_type, settings.ocr_space_max_kb * 1024)
    else:
        raise AIError(f"OCR.space cannot read {content_type} files; upload a PDF, PNG, JPG or GIF")
    engine = settings.ocr_space_engine
    try:
        return _ocr_space_call(data, content_type, engine)
    except AIError:
        if engine == 2:
            raise
        return _ocr_space_call(data, content_type, 2)


def ocr(data: bytes, content_type: str) -> str:
    if settings.ocr_space_api_key:
        return ocr_space(data, content_type)
    uri = f"data:{content_type};base64,{base64.standard_b64encode(data).decode()}"
    document = ({"type": "document_url", "document_url": uri} if content_type == "application/pdf"
                else {"type": "image_url", "image_url": uri})
    with provider_errors():
        response = client().ocr.process(model=settings.ai_ocr_model, document=document)
    return "\n\n".join(page.markdown for page in response.pages if page.markdown).strip()
