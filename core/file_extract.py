"""Extract text from uploaded files: PDF, images (OCR), code, plain text."""
from __future__ import annotations

import io
import os
import shutil
from typing import Any, Dict, List


def _configure_tesseract() -> str:
    """Locate tesseract binary and point pytesseract at it. Returns path or ''."""
    import pytesseract

    env_cmd = (os.environ.get("TESSERACT_CMD") or "").strip()
    candidates = [
        env_cmd,
        shutil.which("tesseract") or "",
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
        "/opt/homebrew/bin/tesseract",
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for path in candidates:
        if not path:
            continue
        if os.path.isfile(path) or (os.name != "nt" and os.path.exists(path)):
            pytesseract.pytesseract.tesseract_cmd = path
            return path
    found = shutil.which("tesseract") or ""
    if found:
        pytesseract.pytesseract.tesseract_cmd = found
    return found


def ocr_health() -> Dict[str, Any]:
    """Diagnostic for /api/ocr-health."""
    info: Dict[str, Any] = {"ok": False, "tesseract_cmd": None, "pytesseract": False, "pillow": False, "version": None, "error": None}
    try:
        from PIL import Image  # noqa: F401
        info["pillow"] = True
    except Exception as e:
        info["error"] = "Pillow: %s" % e
        return info
    try:
        import pytesseract
        info["pytesseract"] = True
        cmd = _configure_tesseract()
        info["tesseract_cmd"] = cmd or None
        if not cmd:
            info["error"] = "tesseract binary not found (set TESSERACT_CMD or use Docker image)"
            return info
        try:
            info["version"] = str(pytesseract.get_tesseract_version())
        except Exception as e:
            info["error"] = "tesseract version check failed: %s" % e
            return info
        img = Image.new("RGB", (120, 40), color=(255, 255, 255))
        from PIL import ImageDraw
        d = ImageDraw.Draw(img)
        d.text((10, 10), "OCR", fill=(0, 0, 0))
        text = (pytesseract.image_to_string(img, lang="eng") or "").strip()
        info["smoke_text"] = text
        info["ok"] = True
    except Exception as e:
        info["error"] = str(e)
    return info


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
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(blob))
            parts = [(page.extract_text() or "") for page in reader.pages]
            out = "\n\n".join(parts).strip()
            if out:
                return out
            errors.append("pypdf: no text on pages (scanned/image PDF?)")
        except Exception as e:
            errors.append("pypdf: %s" % e)
        try:
            from pdfminer.high_level import extract_text as pdfminer_extract
            out = (pdfminer_extract(io.BytesIO(blob)) or "").strip()
            if out:
                return out
            errors.append("pdfminer: no text extracted")
        except Exception as e:
            errors.append("pdfminer: %s" % e)
        try:
            from PyPDF2 import PdfReader as R2  # type: ignore
            reader = R2(io.BytesIO(blob))
            parts = [(pg.extract_text() or "") for pg in reader.pages]
            out = "\n\n".join(parts).strip()
            if out:
                return out
        except ImportError:
            pass
        except Exception as e:
            errors.append("PyPDF2: %s" % e)
        return ""

    def extract_image_ocr(blob: bytes) -> str:
        try:
            from PIL import Image, ImageOps, ImageEnhance
            img = Image.open(io.BytesIO(blob))
            img = img.convert("RGB")
            try:
                img = ImageOps.exif_transpose(img)
            except Exception:
                pass
            w, h = img.size
            if max(w, h) < 900:
                scale = max(2, int(900 / max(w, h)))
                img = img.resize((w * scale, h * scale), Image.Resampling.LANCZOS)
            try:
                img = ImageOps.autocontrast(img)
                img = ImageEnhance.Sharpness(img).enhance(1.2)
            except Exception:
                pass
        except Exception as e:
            print("[milkyway] image open skip:", e)
            errors.append("image: %s" % e)
            return ""

        try:
            import pytesseract
            cmd = _configure_tesseract()
            if not cmd:
                errors.append(
                    "ocr: tesseract binary not found. "
                    "Deploy with Docker (Dockerfile installs tesseract) "
                    "and set TESSERACT_CMD=/usr/bin/tesseract"
                )
                return ""
            out = (pytesseract.image_to_string(img, lang="eng") or "").strip()
            if not out:
                try:
                    out = (pytesseract.image_to_string(img, lang="eng", config="--psm 6") or "").strip()
                except Exception:
                    pass
            if not out:
                errors.append("ocr: tesseract returned empty text")
            return out
        except ImportError:
            errors.append("ocr: pytesseract not installed")
            return ""
        except Exception as e:
            print("[milkyway] OCR skip:", e)
            errors.append("ocr: %s" % e)
            return ""

    CODE_EXTS = {
        "py", "js", "ts", "tsx", "jsx", "java", "go", "rs", "cpp", "c", "h",
        "hpp", "cs", "rb", "php", "swift", "kt", "scala", "m", "mm",
    }
    TEXT_EXTS = {
        "txt", "md", "markdown", "csv", "json", "yaml", "yml", "toml",
        "xml", "html", "htm", "css", "log", "rst", "ini", "cfg",
    }
    IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"}

    if ext == "pdf":
        kind = "pdf"
        text = extract_pdf(data)
        if not text:
            return {
                "ok": False,
                "error": (
                    "Could not extract text from PDF. "
                    + ("; ".join(errors) or "Empty or scanned PDF.")
                    + " Tip: text-based PDFs work best; for scans, convert pages to PNG and OCR."
                ),
                "filename": name,
                "kind": kind,
                "errors": errors,
            }
        try:
            from core.chunking import semantic_chunks
            chunks = semantic_chunks(text)
        except Exception:
            chunks = []
    elif ext in IMAGE_EXTS:
        kind = "image"
        text = extract_image_ocr(data)
        if not text:
            return {
                "ok": False,
                "error": (
                    "OCR failed or returned empty text. "
                    + ("; ".join(errors) or "Ensure Tesseract is installed (Docker on Render).")
                ),
                "filename": name,
                "kind": kind,
                "errors": errors,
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
                    "errors": errors,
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
