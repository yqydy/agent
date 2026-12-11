"""Dual-mode OCR engine: local offline RapidOCR and optional Vision LLM API."""
from __future__ import annotations

import threading
from typing import Any

from ..services import model_client

_OCR_LOCK = threading.Lock()
_RAPID_OCR_INSTANCE = None


def get_rapidocr():
    """Lazy-load singleton RapidOCR instance (CPU ONNX)."""
    global _RAPID_OCR_INSTANCE
    if _RAPID_OCR_INSTANCE is None:
        with _OCR_LOCK:
            if _RAPID_OCR_INSTANCE is None:
                from rapidocr_onnxruntime import RapidOCR

                _RAPID_OCR_INSTANCE = RapidOCR()
    return _RAPID_OCR_INSTANCE


def run_ocr(
    image_bytes: bytes,
    ocr_engine: str = "rapidocr",
    vlm_model_cfg: dict[str, Any] | None = None,
    mime_type: str = "image/png",
) -> str:
    """Extract text from image bytes using RapidOCR or VLM API."""
    if not image_bytes or ocr_engine == "disabled":
        return ""
    if ocr_engine == "vlm":
        if not vlm_model_cfg or not vlm_model_cfg.get("base_url") or not vlm_model_cfg.get("model_name"):
            raise ValueError("已选择视觉大模型 OCR，但未配置可用的 VLM 模型。")
        return model_client.vlm_ocr_image_sync(vlm_model_cfg, image_bytes, mime_type=mime_type)

    # Default: local offline RapidOCR
    engine = get_rapidocr()
    result, _ = engine(image_bytes)
    if not result:
        return ""
    lines: list[str] = []
    for item in result:
        # item = [box, text, score]
        if isinstance(item, (list, tuple)) and len(item) >= 2 and isinstance(item[1], str):
            txt = item[1].strip()
            if txt:
                lines.append(txt)
    return "\n".join(lines)
