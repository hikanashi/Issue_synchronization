#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${ROOT_DIR}/infrastructure/build"
PKG_DIR="${BUILD_DIR}/package"
ZIP_PATH="${BUILD_DIR}/lambda.zip"

rm -rf "${PKG_DIR}" "${ZIP_PATH}"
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
cp -R "${ROOT_DIR}/config/." "${PKG_DIR}/config/"

echo "[3/3] Creating deployment archive ${ZIP_PATH}..."
(
  cd "${PKG_DIR}"
  python3 -m zipfile -c "${ZIP_PATH}" .
)

echo "Done: ${ZIP_PATH}"
