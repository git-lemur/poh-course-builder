# --- version stage: derive a per-build version from the build context's git metadata ---
# Runs on the build machine's native platform (output is a plain text file), so no QEMU cost for arm64.
FROM --platform=$BUILDPLATFORM alpine:3.20 AS version
ARG APP_VERSION=
RUN apk add --no-cache git
COPY . /src
RUN git config --global --add safe.directory '*' \
 && APP_VERSION="$APP_VERSION" sh /src/deploy/version.sh /src > /VERSION \
 && echo "Build version: $(cat /VERSION)"

# --- runtime image (no .git inside) ---
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr curl && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
COPY --from=version /VERSION /srv/VERSION
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
