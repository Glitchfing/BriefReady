from __future__ import annotations

import base64
import mimetypes
import os
from pathlib import Path

import httpx

from .schemas import SourceSegment


def _vision_text(image_bytes: bytes) -> str:
    """Optional OCR. Digital text does not need a separate OCR provider."""
    if not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
        raise RuntimeError("Google Cloud Vision credentials are not configured.")
    from google.cloud import vision

    client = vision.ImageAnnotatorClient()
    response = client.text_detection(image=vision.Image(content=image_bytes))
    if response.error.message:
        raise RuntimeError(response.error.message)
    return response.text_annotations[0].description or "" if response.text_annotations else ""


def _gemini_ocr(image_bytes: bytes, mime_type: str) -> str:
    """Transcribe readable text from scans/screenshots when Vision OCR is not configured."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("No OCR provider is configured.")
    model = os.getenv("GEMINI_VISION_MODEL", os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    if model == "gemini-2.5-flash":
        model = "gemini-3.5-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = (
        "Transcribe all readable text exactly as visible. Preserve headings, labels, "
        "numbers and line breaks where practical. Do not summarise, infer missing text "
        "or invent content. If no text is readable, return an empty string."
    )
    response = httpx.post(
        url, params={"key": api_key},
        json={"contents": [{"role": "user", "parts": [
            {"text": prompt},
            {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image_bytes).decode("ascii")}},
        ]}], "generationConfig": {"temperature": 0.0}},
        timeout=45.0,
    )
    response.raise_for_status()
    parts = response.json()["candidates"][0]["content"]["parts"]
    return " ".join(part.get("text", "") for part in parts).strip()


def _gemini_visual_observation(image_bytes: bytes, mime_type: str) -> str:
    """Describe visible reference cues as suggestions, never as client-approved scope."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Gemini vision is not configured.")
    model = os.getenv("GEMINI_VISION_MODEL", os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    if model == "gemini-2.5-flash":
        model = "gemini-3.5-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = (
        "Describe only visible interface, product, diagram or layout observations. "
        "Separate directly visible facts from uncertain interpretation. Do not invent "
        "business requirements or claim the client requested a feature. Phrase the "
        "result as reference-derived suggestions that require client confirmation."
    )
    response = httpx.post(
        url,
        params={"key": api_key},
        json={
            "contents": [{"role": "user", "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image_bytes).decode("ascii")}},
            ]}],
            "generationConfig": {"temperature": 0.1},
        },
        timeout=45.0,
    )
    response.raise_for_status()
    parts = response.json()["candidates"][0]["content"]["parts"]
    return " ".join(part.get("text", "") for part in parts).strip()


def _image_segments(image_bytes: bytes, source_id: str, mime_type: str,
                    page_number: int | None = None) -> tuple[list[SourceSegment], list[str]]:
    segments: list[SourceSegment] = []
    warnings: list[str] = []
    # OCR is useful for text embedded in screenshots/scans, not for interpreting
    # visual style. It is optional and only runs when Vision credentials exist.
    ocr_text = ""
    if os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
        try:
            ocr_text = _vision_text(image_bytes).strip()
            if ocr_text:
                segments.append(SourceSegment(
                    source_id=source_id + "-ocr", source_type="image_ocr", text=ocr_text,
                    page_number=page_number, extraction_method="google_cloud_vision",
                ))
        except Exception as exc:
            warnings.append(f"{source_id}: Cloud Vision OCR unavailable ({type(exc).__name__}).")
    if not ocr_text and os.getenv("GEMINI_API_KEY"):
        try:
            ocr_text = _gemini_ocr(image_bytes, mime_type)
            if ocr_text:
                segments.append(SourceSegment(
                    source_id=source_id + "-ocr", source_type="image_ocr", text=ocr_text,
                    page_number=page_number, extraction_method="gemini_multimodal_ocr",
                ))
        except Exception as exc:
            warnings.append(f"{source_id}: Gemini OCR unavailable ({type(exc).__name__}).")
    # Multimodal analysis adds layout/diagram observations; those remain suggestions.
    if os.getenv("GEMINI_API_KEY"):
        try:
            visual = _gemini_visual_observation(image_bytes, mime_type)
            if visual:
                segments.append(SourceSegment(
                    source_id=source_id + "-visual",
                    source_type="visual_reference_suggestion",
                    text=visual,
                    page_number=page_number,
                    extraction_method="gemini_multimodal",
                    extraction_status="suggestion",
                ))
        except Exception as exc:
            warnings.append(f"{source_id}: visual interpretation unavailable ({type(exc).__name__}).")
    return segments, warnings


def extract_source_file(path: Path, source_id: str,
                        content_type: str | None = None) -> tuple[list[SourceSegment], list[str]]:
    """Extract selectable PDF text first, OCR scans when needed, and inspect embedded images."""
    path = Path(path)
    suffix = path.suffix.lower()
    segments: list[SourceSegment] = []
    warnings: list[str] = []

    if suffix == ".pdf" or content_type == "application/pdf":
        try:
            import fitz
        except ImportError:
            return [], ["PyMuPDF is not installed; PDF text extraction was skipped."]
        try:
            with fitz.open(path) as document:
                max_pages = int(os.getenv("BRIEFREADY_MAX_PDF_PAGES", "100"))
                embedded_images_processed = 0
                max_embedded_images = int(os.getenv("BRIEFREADY_MAX_EMBEDDED_IMAGES", "8"))
                for page_index, page in enumerate(document[:max_pages]):
                    text = page.get_text("text").strip()
                    method, status = "pymupdf", "success"
                    # OCR only when selectable text is absent or nearly absent.
                    if len(text) < 20:
                        try:
                            pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                            page_image = pixmap.tobytes("png")
                            try:
                                ocr_text = _vision_text(page_image).strip()
                                method = "google_cloud_vision"
                            except Exception:
                                ocr_text = _gemini_ocr(page_image, "image/png")
                                method = "gemini_multimodal_ocr"
                            if ocr_text:
                                text = ocr_text
                        except Exception as exc:
                            status = "ocr_unavailable"
                            warnings.append(
                                f"{path.name} page {page_index + 1}: scanned-page OCR unavailable ({type(exc).__name__})."
                            )
                    if text:
                        segments.append(SourceSegment(
                            source_id=f"{source_id}-page-{page_index + 1}",
                            source_type="pdf", text=text, page_number=page_index + 1,
                            extraction_method=method, extraction_status=status,
                        ))

                    # Mixed PDFs may have a selectable text layer and embedded
                    # screenshots/mockups. Inspect at most four meaningful images
                    # per page to keep multimodal cost bounded.
                    try:
                        for image_index, info in enumerate(page.get_images(full=True), start=1):
                            if embedded_images_processed >= max_embedded_images:
                                break
                            extracted = document.extract_image(info[0])
                            image_bytes = extracted.get("image", b"")
                            if len(image_bytes) < 2048:
                                continue
                            embedded_images_processed += 1
                            ext = extracted.get("ext", "png").lower()
                            mime = mimetypes.types_map.get("." + ext, "image/png")
                            image_segments, image_warnings = _image_segments(
                                image_bytes,
                                f"{source_id}-page-{page_index + 1}-image-{image_index}",
                                mime, page_index + 1,
                            )
                            segments.extend(image_segments)
                            warnings.extend(image_warnings)
                    except Exception as exc:
                        warnings.append(
                            f"{path.name} page {page_index + 1}: embedded-image extraction failed ({type(exc).__name__})."
                        )
                if len(document) > max_pages:
                    warnings.append(f"{path.name}: processing limited to the first {max_pages} pages.")
        except Exception as exc:
            warnings.append(f"{path.name}: PDF extraction failed ({type(exc).__name__}).")
        return segments, warnings

    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"} or (content_type or "").startswith("image/"):
        try:
            image_bytes = path.read_bytes()
            mime = content_type or mimetypes.guess_type(path.name)[0] or "image/png"
            image_segments, image_warnings = _image_segments(image_bytes, source_id, mime)
            segments.extend(image_segments)
            warnings.extend(image_warnings)
            if not segments:
                warnings.append(f"{path.name}: no OCR text or visual interpretation was available.")
        except Exception as exc:
            warnings.append(f"{path.name}: image processing failed ({type(exc).__name__}).")
        return segments, warnings

    if suffix in {".txt", ".md", ".csv"}:
        try:
            text = path.read_text(encoding="utf-8").strip()
            if text:
                segments.append(SourceSegment(
                    source_id=source_id, source_type="text_file", text=text,
                    extraction_method="utf8",
                ))
        except Exception as exc:
            warnings.append(f"{path.name}: text extraction failed ({type(exc).__name__}).")
        return segments, warnings

    warnings.append(f"{path.name}: unsupported file type for text extraction.")
    return segments, warnings
