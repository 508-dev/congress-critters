#!/usr/bin/env bash
# One-time (or as-needed) upload of the local data tarballs to your MinIO
# bucket on Coolify. Not run in CI/Docker builds -- this is for you to run
# by hand after regenerating processed-app.tar.gz / processed-full-backup.tar.gz.
#
# Requires the AWS CLI (works against any S3-compatible endpoint, including
# MinIO, via --endpoint-url) and these env vars:
#   MINIO_ENDPOINT        e.g. https://minio.yourdomain.com
#   MINIO_BUCKET          e.g. congresscritters-data
#   AWS_ACCESS_KEY_ID     MinIO access key
#   AWS_SECRET_ACCESS_KEY MinIO secret key
#
# Usage: ./scripts/upload_data.sh /path/to/processed-app.tar.gz /path/to/processed-full-backup.tar.gz
set -euo pipefail

: "${MINIO_ENDPOINT:?Set MINIO_ENDPOINT to your MinIO instance URL}"
: "${MINIO_BUCKET:?Set MINIO_BUCKET to the target bucket name}"
: "${AWS_ACCESS_KEY_ID:?Set AWS_ACCESS_KEY_ID to your MinIO access key}"
: "${AWS_SECRET_ACCESS_KEY:?Set AWS_SECRET_ACCESS_KEY to your MinIO secret key}"

if [ "$#" -eq 0 ]; then
  echo "Usage: $0 <file> [file...]" >&2
  exit 1
fi

for f in "$@"; do
  name="$(basename "$f")"
  echo "Uploading $f -> s3://$MINIO_BUCKET/$name ..."
  aws --endpoint-url "$MINIO_ENDPOINT" s3 cp "$f" "s3://$MINIO_BUCKET/$name" --acl public-read
done

echo "Done. Public URLs (assuming the bucket policy allows anonymous GET):"
for f in "$@"; do
  echo "  $MINIO_ENDPOINT/$MINIO_BUCKET/$(basename "$f")"
done
