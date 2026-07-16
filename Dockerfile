# --- Stage 1: build cache/ from the raw processed/ data (~1.3GB, build-only) ---
FROM python:3.12-slim AS builder
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY preprocess.py graph_data.py ./
COPY processed ./processed
RUN python preprocess.py

# --- Stage 2: runtime image, ships only cache/ + the small feature parquets ---
FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py graph_data.py preprocess.py ./
COPY assets ./assets
COPY --from=builder /app/cache ./cache
COPY processed/company_features.parquet processed/district_economics_cbp.parquet processed/politician_features.parquet ./processed/

EXPOSE 8050
CMD ["gunicorn", "--bind", "0.0.0.0:8050", "--workers", "2", "--timeout", "120", "app:server"]
