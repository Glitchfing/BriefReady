from __future__ import annotations

import os
from pathlib import Path

from .schemas import SourceSegment


def _vision_text(image_bytes: bytes) -> str:
    """Optional Google Cloud Vision OCR; credentials are supplied by the environment."""
    if not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
        raise RuntimeError("Google Cloud Vision credentials are not configured.")
    from google.cloud import vision

    client = vision.ImageAnnotatorClient()
    image = vision.Image(content=image_bytes)
    response = client.text_detection(image=image)
    if response.error.message:
        raise RuntimeError(response.error.message)
    if not response.text_annotations:
        return ""
    return response.text_annotations[0].description or ""


def extract_source_file(path: Path, source_id: str, content_type: str | None = None) -> tuple[list[SourceSegment], list[str]]:
    """Extract page-aware text from PDFs and OCR text from images without losing provenance."""
    path = Path(path)
    suffix = path.suffix.lower()
    segments: list[SourceSegment] = []
    warnings: list[str] = []

    if suffix == ".pdf" or content_type == "application/pdf":
        try:
            import fitz
        except ImportError as exc:
            return [], ["PyMuPDF is not installed; PDF text extraction was skipped."]
        try:
            with fitz.open(path) as document:
                max_pages = int(os.getenv("BRIEFREADY_MAX_PDF_PAGES", "100"))
                for page_index, page in enumerate(document[:max_pages]):
                    text = page.get_text("text").strip()
                    method = "pymupdf"
                    status = "success"
                    if len(text) < 20:
                        try:
                            pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                            text = _vision_text(pixmap.tobytes("png")).strip()
                            method = "google_cloud_vision"
                        except Exception as exc:
                            status = "ocr_unavailable"
                            warnings.append(
                                f"{path.name} page {page_index + 1}: OCR fallback unavailable ({type(exc).__name__})."
                            )
                    if text:
                        segments.append(SourceSegment(
                            source_id=source_id,
                            source_type="pdf",
                            text=text,
                            page_number=page_index + 1,
                            extraction_method=method,
                            extraction_status=status,
                        ))
                if len(document) > max_pages:
                    warnings.append(f"{path.name}: processing limited to the first {max_pages} pages.")
        except Exception as exc:
            warnings.append(f"{path.name}: PDF extraction failed ({type(exc).__name__}).")
        return segments, warnings

    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"} or (content_type or "").startswith("image/"):
        try:
            text = _vision_text(path.read_bytes()).strip()
            if text:
                segments.append(SourceSegment(
                    source_id=source_id,
                    source_type="image",
                    text=text,
                    extraction_method="google_cloud_vision",
                ))
            else:
                warnings.append(f"{path.name}: OCR returned no readable text.")
        except Exception as exc:
            warnings.append(f"{path.name}: image OCR unavailable ({type(exc).__name__}).")
        return segments, warnings

    if suffix in {".txt", ".md", ".csv"}:
        try:
            text = path.read_text(encoding="utf-8").strip()
            if text:
                segments.append(SourceSegment(
                    source_id=source_id,
                    source_type="text_file",
                    text=text,
                    extraction_method="utf8",
                ))
        except Exception as exc:
            warnings.append(f"{path.name}: text extraction failed ({type(exc).__name__}).")
        return segments, warnings

    warnings.append(f"{path.name}: unsupported file type for text extraction.")
    return segments, warnings
