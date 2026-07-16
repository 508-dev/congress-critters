#!/usr/bin/env bash
# One-time (or as-needed) upload of the local data tarballs to the R2 bucket.
# Not run in CI/Docker builds -- this is for you to run by hand after
# regenerating processed-app.tar.gz / processed-full-backup.tar.gz.
#
# Requires the AWS CLI (R2 is S3-compatible via --endpoint-url) and these env
# vars, either exported or set in a .env file at the repo root (auto-loaded):
#   R2_ENDPOINT           https://<account-id>.r2.cloudflarestorage.com
#   R2_BUCKET             e.g. congresscritters-data
#   AWS_ACCESS_KEY_ID     R2 API token access key
#   AWS_SECRET_ACCESS_KEY R2 API token secret
#
# Note: unlike MinIO/S3, R2 doesn't support per-object ACLs -- public read
# access is a bucket-wide toggle in the Cloudflare dashboard (R2 -> bucket ->
# Settings -> Public access), not something set per-upload.
#
# Note: R2 requires SigV4 requests to be signed with region "auto" --a wrong
# region (e.g. inherited from an unrelated ~/.aws/config default profile)
# produces a SignatureDoesNotMatch error even with a correct secret key, so
# --region auto is passed explicitly below rather than relying on ambient
# AWS CLI config.
#
# Usage: ./scripts/upload_data.sh /path/to/processed-app.tar.gz /path/to/processed-full-backup.tar.gz
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
[ -f .env ] && { set -a; source .env; set +a; }

: "${R2_ENDPOINT:?Set R2_ENDPOINT to https://<account-id>.r2.cloudflarestorage.com}"
: "${R2_BUCKET:?Set R2_BUCKET to the target bucket name}"
: "${AWS_ACCESS_KEY_ID:?Set AWS_ACCESS_KEY_ID to your R2 API token access key}"
: "${AWS_SECRET_ACCESS_KEY:?Set AWS_SECRET_ACCESS_KEY to your R2 API token secret}"

if [ "$#" -eq 0 ]; then
  echo "Usage: $0 <file> [file...]" >&2
  exit 1
fi

for f in "$@"; do
  name="$(basename "$f")"
  echo "Uploading $f -> s3://$R2_BUCKET/$name ..."
  aws --endpoint-url "$R2_ENDPOINT" --region auto s3 cp "$f" "s3://$R2_BUCKET/$name"
done

echo "Done. If the bucket has public access enabled, files are reachable at its"
echo "public dev URL (Cloudflare dashboard -> R2 -> bucket -> Public access):"
for f in "$@"; do
  echo "  https://pub-<your-bucket-hash>.r2.dev/$(basename "$f")"
done
