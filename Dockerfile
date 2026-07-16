# --- Stage 1: fetch processed/ from object storage and build cache/ (build-only) ---
FROM python:3.12-slim AS builder
WORKDIR /app

# Public URL to processed-app.tar.gz (see readme.md "Data" section). Passed as
# a build arg because it's public-read data, not a secret.
ARG DATA_URL
RUN test -n "$DATA_URL" || (echo "ERROR: DATA_URL build arg is required" >&2 && exit 1)

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY preprocess.py graph_data.py ./
RUN curl -fsSL "$DATA_URL" | tar -xz -C /app
RUN python preprocess.py

# --- Stage 2: runtime image, ships only cache/ + the small feature parquets ---
FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py graph_data.py preprocess.py ./
COPY assets ./assets
COPY --from=builder /app/cache ./cache
COPY --from=builder /app/processed/company_features.parquet /app/processed/district_economics_cbp.parquet /app/processed/politician_features.parquet ./processed/

EXPOSE 8050
CMD ["gunicorn", "--bind", "0.0.0.0:8050", "--workers", "2", "--timeout", "120", "app:server"]
