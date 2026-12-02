# AP Invoice Agent — container for Hugging Face Spaces (Docker SDK). Also works on Render, Railway, Fly, Cloud Run.
# The React UI is pre-built in frontend/dist, so no Node step is needed. No apt-get step either: OCR uses the
# headless OpenCV build, which ships everything it needs inside the Python wheel.
FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=7860 \
    FORWARDED_ALLOW_IPS=*

# Hugging Face runs containers as user 1000; the app writes its SQLite ledger and uploads, so it must own /app
RUN useradd -m -u 1000 user
WORKDIR /app

COPY --chown=user requirements-docker.txt .
RUN pip install -r requirements-docker.txt \
 && pip install --no-deps rapidocr-onnxruntime==1.4.4 \
 && python -c "import cv2, rapidocr_onnxruntime, pypdfium2, pdfplumber; print('OCR stack OK, OpenCV', cv2.__version__)"

COPY --chown=user . .
RUN mkdir -p data uploads/previews && chown -R user:user /app

USER user
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"7860\")}/api/health', timeout=4)" || exit 1

CMD ["python", "run.py"]
