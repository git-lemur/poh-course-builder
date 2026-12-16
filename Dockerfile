# --- sha stage: record the git commit SHA as internal build metadata (never shown in the UI) ---
# Runs on the build machine's native platform (output is a plain text file), so no QEMU cost for arm64.
FROM --platform=$BUILDPLATFORM alpine:3.20 AS sha
ARG GIT_SHA=
RUN apk add --no-cache git
COPY . /src
RUN git config --global --add safe.directory '*' \
 && GIT_SHA="$GIT_SHA" sh /src/deploy/version.sh /src > /GIT_SHA \
 && echo "Version: $(cat /src/VERSION) sha: $(cat /GIT_SHA)"

# --- runtime image (no .git inside) ---
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr curl && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt requirements-docling.txt ./
RUN pip install -r requirements.txt
# Optional Docling converter (PDF -> Markdown with layout + TableFormer tables). Adds ~1.5-2 GB to the image
# (CPU-only torch). Build with:  docker build --build-arg WITH_DOCLING=1 .
# Models are downloaded at BUILD time so the container never needs Hugging Face at runtime.
# Without it, CONVERTER=docling falls back automatically to PyMuPDF + tesseract.
ARG WITH_DOCLING=0
ENV DOCLING_ARTIFACTS_PATH=/opt/docling-models
RUN if [ "$WITH_DOCLING" = "1" ]; then \
      pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-docling.txt \
      && docling-tools models download -o /opt/docling-models layout tableformer \
      && echo "Docling installed"; \
    else mkdir -p /opt/docling-models && echo "Docling not installed (WITH_DOCLING=0): PyMuPDF fallback"; fi
ENV HF_HUB_OFFLINE=1
COPY app ./app
COPY update-inputs/cj4_full_course.json ./update-inputs/cj4_full_course.json
COPY VERSION /srv/VERSION
COPY --from=sha /GIT_SHA /srv/GIT_SHA
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
