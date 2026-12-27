"""Extract text from uploaded files: PDF, images (OCR), code, plain text."""
from __future__ import annotations

import io
import os
from typing import Any, Dict, List


def extract_uploaded_file(filename: str, data: bytes) -> Dict[str, Any]:
    """Return {ok, filename, kind, content, chunks, ...}."""
    name = filename or "upload"
    ext = (name.rsplit(".", 1)[-1] if "." in name else "").lower()
    if not data:
        return {"ok": False, "error": "Empty file", "filename": name}
    text = ""
    errors: List[str] = []
    chunks: List[str] = []
    kind = "text"

    def extract_pdf(blob: bytes) -> str:
        parts = []
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(blob))
            for page in reader.pages:
                parts.append(page.extract_text() or "")
            out = "\n\n".join(parts).strip()
            if out:
                return out
        except Exception as e:
            errors.append("pypdf: %s" % e)
        try:
            from PyPDF2 import PdfReader as R2
            reader = R2(io.BytesIO(blob))
            parts = [(pg.extract_text() or "") for pg in reader.pages]
            out = "\n\n".join(parts).strip()
            if out:
                return out
        except Exception as e:
            errors.append("PyPDF2: %s" % e)
        try:
            from pdfminer.high_level import extract_text as pdfminer_extract
            out = (pdfminer_extract(io.BytesIO(blob)) or "").strip()
            if out:
                return out
        except Exception as e:
            errors.append("pdfminer: %s" % e)
        return ""

    def extract_image_ocr(blob: bytes) -> str:
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(blob))
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
        except Exception as e:
            print("[milkyway] image open skip:", e)
            errors.append("image: %s" % e)
            return ""
        try:
            import pytesseract
            possible_paths = [
                os.environ.get("TESSERACT_CMD") or "",
                r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                "/usr/bin/tesseract",
                "/usr/local/bin/tesseract",
                "/opt/homebrew/bin/tesseract",
            ]
            for path in possible_paths:
                if path and os.path.isfile(path):
                    pytesseract.pytesseract.tesseract_cmd = path
                    break
            return (pytesseract.image_to_string(img) or "").strip()
        except ImportError:
            errors.append("pytesseract not installed")
            print("[milkyway] pytesseract not installed")
            return ""
        except Exception as e:
            print("[milkyway] OCR skip:", e)
            errors.append("ocr: %s" % e)
            return ""

    CODE_EXTS = {
        "py", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "mts", "cts",
        "go", "rs", "java", "c", "h", "cpp", "cc", "cxx", "hpp", "cs",
        "rb", "php", "swift", "kt", "kts", "scala", "sh", "bash", "zsh",
        "sql", "r", "lua", "dart",
    }
    IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff"}
    TEXT_EXTS = {
        "txt", "md", "markdown", "rst", "csv", "tsv", "json", "yaml", "yml",
        "toml", "xml", "html", "htm", "css", "scss", "log", "ini", "cfg", "conf", "env",
    }

    if ext == "pdf":
        kind = "pdf"
        text = extract_pdf(data)
        if not text:
            return {
                "ok": False,
                "error": "Could not extract text from PDF. " + ("; ".join(errors) or "Empty or image-only PDF."),
                "filename": name,
                "kind": kind,
            }
        try:
            from core.chunking import semantic_chunks
            chunks = semantic_chunks(text)
        except Exception as e:
            print("[milkyway] pdf semantic chunk skip:", e)
            chunks = []
    elif ext in IMAGE_EXTS:
        kind = "image"
        text = extract_image_ocr(data)
        if not text:
            return {
                "ok": False,
                "error": "OCR failed or returned empty text. Ensure Tesseract is installed. " + ("; ".join(errors) or ""),
                "filename": name,
                "kind": kind,
            }
        try:
            from core.chunking import semantic_chunks
            chunks = semantic_chunks(text)
        except Exception:
            chunks = []
    elif ext in CODE_EXTS:
        kind = "code"
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", errors="replace")
        try:
            from core.code_chunking import chunk_code
            chunks = chunk_code(name, text)
        except Exception as e:
            print("[milkyway] code chunk fallback:", e)
            try:
                from core.chunking import semantic_chunks
                chunks = semantic_chunks(text)
            except Exception:
                chunks = []
    elif ext in TEXT_EXTS or not ext:
        kind = "text"
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", errors="replace")
        try:
            from core.chunking import semantic_chunks
            chunks = semantic_chunks(text)
        except Exception:
            chunks = []
    else:
        try:
            text = data.decode("utf-8")
            kind = "text"
            from core.chunking import semantic_chunks
            chunks = semantic_chunks(text)
        except Exception:
            kind = "image"
            text = extract_image_ocr(data)
            if not text:
                return {
                    "ok": False,
                    "error": "Unsupported file type: .%s" % (ext or "?"),
                    "filename": name,
                }

    text = (text or "").strip()
    if not text:
        return {
            "ok": False,
            "error": "No extractable text",
            "filename": name,
            "kind": kind,
            "errors": errors,
        }

    preview = text if len(text) <= 120000 else text[:120000] + "\n\n[...truncated]"
    return {
        "ok": True,
        "filename": name,
        "kind": kind,
        "ext": ext,
        "content": preview,
        "chars": len(text),
        "chunks": chunks[:80],
        "chunk_count": len(chunks),
        "errors": errors,
    }
