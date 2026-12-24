# ---- stage 1: build the React + TypeScript UI ------------------------------------------
FROM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- stage 2: API + OCR engine, serving the built UI ------------------------------------
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 CABINETSIGHT_DATA=/data EASYOCR_MODULE_PATH=/opt/easyocr
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
# Current packaging tools (older wheel/setuptools carry known HIGH CVEs that the image scan blocks on)
RUN pip install --upgrade pip "setuptools>=80" "wheel>=0.46.2"
# CPU-only torch keeps the image small and needs no GPU (NFR-05)
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu torch torchvision \
    && pip install -r requirements.txt
# Bake OCR model weights into the image so the running container needs no internet (NFR-07/08)
RUN python -c "import easyocr; easyocr.Reader(['en'], gpu=False)"
COPY backend backend
COPY assets assets
COPY run.py ./
COPY --from=ui /ui/dist frontend/dist
RUN useradd -r -u 10001 app && mkdir /data && chown app /data /opt/easyocr
USER app
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
