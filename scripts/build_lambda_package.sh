#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${ROOT_DIR}/infrastructure/build"
PKG_DIR="${BUILD_DIR}/package"
RAW_OUT="${1:-${BUILD_DIR}/lambda.zip}"

mkdir -p "$(dirname "${RAW_OUT}")"
ZIP_PATH="$(cd "$(dirname "${RAW_OUT}")" && pwd)/$(basename "${RAW_OUT}")"

rm -rf "${PKG_DIR}" "${ZIP_PATH}"
if [[ -d "${BUILD_DIR}" ]]; then
  for old_zip in "${BUILD_DIR}"/lambda-*.zip; do
    if [[ -e "${old_zip}" && "${old_zip}" != "${ZIP_PATH}" ]]; then
      rm -f "${old_zip}"
    fi
  done
fi
mkdir -p "${PKG_DIR}/config"

echo "[1/3] Installing Python dependencies for AWS Lambda (linux/aarch64, Python 3.12)..."
python3 -m pip install \
  --platform manylinux2014_aarch64 \
  --implementation cp \
  --python-version 3.12 \
  --only-binary=:all: \
  --target "${PKG_DIR}" \
  -r "${ROOT_DIR}/backend/requirements.txt"

echo "[2/3] Copying application source and category definitions..."
cp -R "${ROOT_DIR}/backend/app" "${PKG_DIR}/app"
find "${PKG_DIR}/app" -type d -name "__pycache__" -exec rm -rf {} +
find "${PKG_DIR}/app" -type f -name "*.pyc" -delete
cp -R "${ROOT_DIR}/config/." "${PKG_DIR}/config/"

echo "[3/3] Creating deployment archive ${ZIP_PATH}..."
(
  cd "${PKG_DIR}"
  python3 -m zipfile -c "${ZIP_PATH}" .
)

echo "Done: ${ZIP_PATH}"
