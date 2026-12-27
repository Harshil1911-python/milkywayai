# Milkyway — includes Tesseract OCR for image-to-text on Render
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TESSERACT_CMD=/usr/bin/tesseract \
    PORT=10000

RUN apt-get update -y \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-eng \
        libtesseract-dev \
        libgl1 \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && tesseract --version

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Verify OCR binary is on PATH for pytesseract
RUN which tesseract && test -x /usr/bin/tesseract

CMD uvicorn asgi:app --host 0.0.0.0 --port ${PORT:-10000}
