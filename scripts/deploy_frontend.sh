#!/usr/bin/env bash
set -euo pipefail

# Next.js 静的フロントエンドのビルド・S3 同期・CloudFront キャッシュ無効化を一括実行するスクリプト

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AWS_REGION="${AWS_REGION:-ap-northeast-1}"

for var_name in \
  NEXT_PUBLIC_API_BASE_URL \
  NEXT_PUBLIC_COGNITO_DOMAIN \
  NEXT_PUBLIC_COGNITO_CLIENT_ID \
  FRONTEND_S3_BUCKET \
  CLOUDFRONT_DISTRIBUTION_ID; do
  if [[ -z "${!var_name:-}" ]]; then
    echo "Error: 必須環境変数 ${var_name} が未設定です。" >&2
    exit 1
  fi
done

export NEXT_PUBLIC_DEV_AUTH="false"
export NEXT_PUBLIC_API_BASE_URL
export NEXT_PUBLIC_COGNITO_DOMAIN
export NEXT_PUBLIC_COGNITO_CLIENT_ID

cd "${ROOT_DIR}/frontend"

echo "[1/5] Installing frontend dependencies..."
if [[ -f package-lock.json ]]; then
  npm ci --no-audit --no-fund
else
  npm install --no-audit --no-fund
fi

echo "[2/5] Building Next.js static export..."
npm run build

if [[ ! -f out/index.html ]]; then
  echo "Error: frontend/out/index.html が生成されていません。" >&2
  exit 1
fi

echo "[3/5] Uploading versioned Next.js assets..."
aws s3 sync out/_next/static/ "s3://${FRONTEND_S3_BUCKET}/_next/static/" --region "${AWS_REGION}"

echo "[4/5] Syncing site files to s3://${FRONTEND_S3_BUCKET}/ ..."
aws s3 sync out/ "s3://${FRONTEND_S3_BUCKET}/" \
  --delete \
  --exclude "_next/static/*" \
  --region "${AWS_REGION}"

echo "[5/5] Invalidating CloudFront cache (${CLOUDFRONT_DISTRIBUTION_ID})..."
aws cloudfront create-invalidation \
  --distribution-id "${CLOUDFRONT_DISTRIBUTION_ID}" \
  --paths "/*" >/dev/null

python3 "${ROOT_DIR}/scripts/prune_frontend_assets.py" \
  --bucket "${FRONTEND_S3_BUCKET}" \
  --current-dir out/_next/static \
  --region "${AWS_REGION}" \
  --retention-days 30

echo "Done: Deployed portal to ${NEXT_PUBLIC_API_BASE_URL}"
