"""Offline OCR for scanned PDFs and photos (RapidOCR / ONNX Runtime, runs on the laptop)."""
from __future__ import annotations

import io
import logging

log = logging.getLogger("ropa.ocr")


class OCR:
    def __init__(self, max_pages: int = 25):
        self.max_pages = max_pages
        self._engine = None
        self.error = ""

    def _get(self):
        if self._engine is None and not self.error:
            try:
                from rapidocr_onnxruntime import RapidOCR
                self._engine = RapidOCR()
            except Exception as e:  # missing model/runtime must not break scanning
                self.error = f"OCR unavailable: {e}"
                log.warning(self.error)
        return self._engine

    def image_bytes(self, data: bytes) -> str:
        eng = self._get()
        if eng is None:
            return ""
        try:
            import numpy as np
            from PIL import Image
            img = Image.open(io.BytesIO(data)).convert("RGB")
            # keep big photos manageable
            if max(img.size) > 2400:
                img.thumbnail((2400, 2400))
            arr = np.array(img)[:, :, ::-1]  # RGB->BGR for OpenCV-based engine
            result, _ = eng(arr)
            if not result:
                return ""
            # sort top-to-bottom, left-to-right
            lines = sorted(result, key=lambda r: (round(r[0][0][1] / 12), r[0][0][0]))
            return "\n".join(r[1] for r in lines if float(r[2]) >= 0.5)
        except Exception as e:
            log.warning("OCR failed: %s", e)
            return ""
