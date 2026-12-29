#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHECK_ONLY=false
FORCE=false

usage() {
  cat <<'EOF'
Usage: ./scripts/install_tools.sh [OPTIONS]

Docker と Docker Compose v2 を確認し、ツールコンテナをビルドします。
Docker 自体は事前にインストールして起動してください。

Options:
  --check        Docker の確認のみ行う
  --force        キャッシュを使わずにイメージをビルドする
  --without-gh   互換性のため受け付けます（gh はコンテナに含まれます）
  --with-docker  互換性のため受け付けます（Docker は常に必須です）
  -h, --help     このヘルプを表示
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --check) CHECK_ONLY=true ;;
    --force) FORCE=true ;;
    --without-gh|--with-docker) ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Error: 不明なオプションです: $1" >&2; usage >&2; exit 1 ;;
  esac
  shift
done

if [[ "${ISSUE_SYNC_TOOLING:-}" == "1" ]]; then
  echo "Error: このコマンドはツールコンテナの外で実行してください。" >&2
  exit 1
fi

"${ROOT_DIR}/scripts/check_tools.sh"
if [[ "$CHECK_ONLY" == "true" ]]; then
  exit 0
fi

build_args=()
if [[ "$FORCE" == "true" ]]; then
  build_args+=(--no-cache)
fi
docker compose -f "${ROOT_DIR}/compose/tools.yaml" build "${build_args[@]}" tools
