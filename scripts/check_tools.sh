#!/usr/bin/env bash
set -euo pipefail

# セットアップ・デプロイ・運用に必要な CLI ツールの導入有無とバージョンを一括確認するスクリプト

REQUIRE_GH=false
WITHOUT_GH=false
QUIET=false

TERRAFORM_MIN_VERSION="1.10.0"
NODE_SUPPORTED_VERSIONS="^22.18.0 || >=24.0.0"
PYTHON_MIN_VERSION="3.8"
PYTHON_REC_VERSION="3.12"
GH_MIN_VERSION="2.55.0"

usage() {
  cat <<'EOF'
Usage: ./scripts/check_tools.sh [OPTIONS]

Options:
  --require-gh   gh CLI (>= 2.55.0) も必須条件として判定する
  --without-gh   gh CLI のチェック表示をスキップする
  --with-docker  互換性用オプション（ホストでは Docker が常に必須）
  --quiet        一覧を出力せず、終了コード（0: 充足 / 1: 不足・旧版あり）のみ返す
  -h, --help     このヘルプを表示
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --require-gh)
      REQUIRE_GH=true
      ;;
    --without-gh)
      WITHOUT_GH=true
      ;;
    --with-docker)
      :
      ;;
    --quiet)
      QUIET=true
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: 不明なオプションです: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
  shift
done

if [[ "${ISSUE_SYNC_TOOLING:-}" != "1" ]]; then
  if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    [[ "$QUIET" == "true" ]] || echo "MISS docker compose : Docker と Docker Compose v2 が必要です。" >&2
    exit 1
  fi
  if ! docker info >/dev/null 2>&1; then
    [[ "$QUIET" == "true" ]] || echo "MISS docker daemon : Docker デーモンに接続できません。" >&2
    exit 1
  fi
  if [[ "$QUIET" != "true" ]]; then
    echo "OK   docker compose : $(docker compose version)"
    echo "OK   docker daemon  : 接続可能"
  fi
  exit 0
fi

has_cmd() {
  command -v "$1" >/dev/null 2>&1
}

log_line() {
  if [[ "$QUIET" != "true" ]]; then
    printf "$@"
  fi
}

# version_ge <a> <b>: returns 0 if semantic version a >= b (numeric dot-separated)
version_ge() {
  local a="${1#v}"
  local b="${2#v}"
  local IFS=.
  local -a va=() vb=()
  read -r -a va <<< "${a%%[^0-9.]*}"
  read -r -a vb <<< "${b%%[^0-9.]*}"
  local i len="${#va[@]}"
  if [[ "${#vb[@]}" -gt "$len" ]]; then
    len="${#vb[@]}"
  fi
  for ((i = 0; i < len; i++)); do
    local na="${va[i]:-0}"
    local nb="${vb[i]:-0}"
    if ((10#$na > 10#$nb)); then
      return 0
    fi
    if ((10#$na < 10#$nb)); then
      return 1
    fi
  done
  return 0
}

extract_semver() {
  grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n 1 || true
}

node_version_supported() {
  version_ge "$1" "24.0.0" \
    || { version_ge "$1" "22.18.0" && ! version_ge "$1" "23.0.0"; }
}

missing_required=0
log_line "=== CLI ツール導入・バージョン確認 ===\n"

for cmd in curl jq openssl unzip; do
  if has_cmd "$cmd"; then
    case "$cmd" in
      openssl) cmd_ver="$(openssl version 2>&1)" ;;
      unzip) cmd_ver="$(unzip -v 2>&1)" ;;
      *) cmd_ver="$("$cmd" --version 2>&1)" ;;
    esac
    log_line "OK   %-14s : %s\n" "$cmd" "${cmd_ver%%$'\n'*}"
  else
    log_line "MISS %-14s : 必須ツールが未導入です\n" "$cmd"
    missing_required=1
  fi
done

if has_cmd python3; then
  py_ver="$(python3 --version 2>&1 | extract_semver)"
  if [[ -n "$py_ver" ]] && version_ge "$py_ver" "$PYTHON_MIN_VERSION"; then
    if version_ge "$py_ver" "$PYTHON_REC_VERSION"; then
      log_line "OK   %-14s : %s\n" "python3" "Python ${py_ver}"
    else
      log_line "WARN %-14s : %s（推奨 >= %s）\n" "python3" "Python ${py_ver}" "$PYTHON_REC_VERSION"
    fi
  else
    log_line "OLD  %-14s : %s（必須: >= %s）\n" "python3" "Python ${py_ver:-unknown}" "$PYTHON_MIN_VERSION"
    missing_required=1
  fi
else
  log_line "MISS %-14s : 必須ツールが未導入です\n" "python3"
  missing_required=1
fi

if has_cmd python3 && python3 -m pip --version >/dev/null 2>&1; then
  log_line "OK   %-14s : %s\n" "python3 -m pip" "$(python3 -m pip --version 2>&1 | head -n 1)"
else
  log_line "MISS %-14s : 必須ツールが未導入です\n" "python3 -m pip"
  missing_required=1
fi

if has_cmd apt-get; then
  if has_cmd python3 && python3 -m venv --help >/dev/null 2>&1; then
    log_line "OK   %-14s : %s\n" "python3 -m venv" "available"
  else
    log_line "MISS %-14s : 必須モジュールが未導入です（python3-venv）\n" "python3 -m venv"
    missing_required=1
  fi
fi

if has_cmd aws; then
  aws_ver="$(aws --version 2>&1 | extract_semver)"
  aws_major="${aws_ver%%.*}"
  if [[ -n "$aws_major" ]] && ((10#$aws_major >= 2)); then
    log_line "OK   %-14s : %s\n" "aws" "aws-cli/${aws_ver}"
  else
    log_line "OLD  %-14s : %s（必須: AWS CLI v2）\n" "aws" "${aws_ver:-unknown}"
    missing_required=1
  fi
else
  log_line "MISS %-14s : 必須ツールが未導入です\n" "aws"
  missing_required=1
fi

if has_cmd terraform; then
  tf_ver="$(terraform version 2>&1 | head -n 1 | extract_semver)"
  if [[ -n "$tf_ver" ]] && version_ge "$tf_ver" "$TERRAFORM_MIN_VERSION"; then
    log_line "OK   %-14s : %s\n" "terraform" "Terraform v${tf_ver}"
  else
    log_line "OLD  %-14s : %s（必須: >= %s）\n" "terraform" "${tf_ver:-unknown}" "$TERRAFORM_MIN_VERSION"
    missing_required=1
  fi
else
  log_line "MISS %-14s : 必須ツールが未導入です\n" "terraform"
  missing_required=1
fi

if has_cmd node; then
  node_ver="$(node --version 2>&1 | extract_semver)"
  if [[ -n "$node_ver" ]] && node_version_supported "$node_ver"; then
    log_line "OK   %-14s : %s\n" "node" "v${node_ver}"
  else
    log_line "OLD  %-14s : %s（必須: %s）\n" "node" "${node_ver:-unknown}" "$NODE_SUPPORTED_VERSIONS"
    missing_required=1
  fi
else
  log_line "MISS %-14s : 必須ツールが未導入です\n" "node"
  missing_required=1
fi

if has_cmd npm; then
  log_line "OK   %-14s : %s\n" "npm" "v$(npm --version 2>&1 | head -n 1)"
else
  log_line "MISS %-14s : 必須ツールが未導入です\n" "npm"
  missing_required=1
fi

if [[ "$WITHOUT_GH" != "true" ]]; then
  if has_cmd gh; then
    gh_ver="$(gh --version 2>&1 | head -n 1 | extract_semver)"
    if [[ -n "$gh_ver" ]] && version_ge "$gh_ver" "$GH_MIN_VERSION"; then
      log_line "OK   %-14s : %s（任意）\n" "gh" "gh ${gh_ver}"
    elif [[ "$REQUIRE_GH" == "true" ]]; then
      log_line "OLD  %-14s : %s（必須指定: >= %s）\n" "gh" "${gh_ver:-unknown}" "$GH_MIN_VERSION"
      missing_required=1
    else
      log_line "WARN %-14s : %s（推奨 >= %s: 旧版は projectCards エラーに注意）\n" "gh" "${gh_ver:-unknown}" "$GH_MIN_VERSION"
    fi
  elif [[ "$REQUIRE_GH" == "true" ]]; then
    log_line "MISS %-14s : --require-gh 指定のため必要です\n" "gh"
    missing_required=1
  else
    log_line "OPT  %-14s : 未導入（任意: curl 利用時は不要）\n" "gh"
  fi
fi

if has_cmd docker && docker compose version >/dev/null 2>&1; then
  log_line "OK   %-14s : %s（任意）\n" "docker compose" "$(docker compose version 2>&1 | head -n 1)"
else
  log_line "OPT  %-14s : ツールコンテナ内では不要です\n" "docker compose"
fi

log_line "======================================\n"
exit "$missing_required"
