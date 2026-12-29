#!/usr/bin/env bash
set -euo pipefail

# セットアップ・デプロイ・運用に必要な CLI ツールを一括導入・確認するスクリプト
# 対応環境: Linux (Ubuntu/Debian/WSL2, Amazon Linux 2023/RHEL/Fedora), macOS (Homebrew)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECK_SCRIPT="${SCRIPT_DIR}/check_tools.sh"

INSTALL_GH=true
INSTALL_DOCKER=false
CHECK_ONLY=false
FORCE_INSTALL=false

TERRAFORM_MIN_VERSION="1.6.0"
TERRAFORM_FALLBACK_VERSION="1.9.8"
NODE_SUPPORTED_VERSIONS="^22.18.0 || >=24.0.0"
PYTHON_MIN_VERSION="3.8.0"
GH_MIN_VERSION="2.55.0"

TMP_DIR=""
APT_UPDATED=false

usage() {
  cat <<'EOF'
Usage: ./scripts/install_tools.sh [OPTIONS]

Options:
  --check        インストールを行わず、各コマンドの導入状況とバージョン確認のみ実行
  --without-gh   GitHub CLI (gh) のインストールをスキップ（curl のみで運用する場合）
  --with-docker  Docker / Docker Compose v2 のインストール・確認も含める
  --force        要件を満たすツールが導入済みでも再インストール・更新を実行
  -h, --help     このヘルプを表示
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --check)
      CHECK_ONLY=true
      ;;
    --without-gh)
      INSTALL_GH=false
      ;;
    --with-docker)
      INSTALL_DOCKER=true
      ;;
    --force)
      FORCE_INSTALL=true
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

cleanup() {
  if [[ -n "$TMP_DIR" && -d "$TMP_DIR" ]]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

ensure_tmp_dir() {
  if [[ -z "$TMP_DIR" ]]; then
    TMP_DIR="$(mktemp -d)"
  fi
}

run_root() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    "$@"
  else
    sudo "$@"
  fi
}

has_cmd() {
  command -v "$1" >/dev/null 2>&1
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

get_aws_ver() {
  aws --version 2>&1 | extract_semver
}

get_terraform_ver() {
  terraform version 2>&1 | head -n 1 | extract_semver
}

get_python_ver() {
  python3 --version 2>&1 | extract_semver
}

get_node_ver() {
  node --version 2>&1 | extract_semver
}

get_gh_ver() {
  gh --version 2>&1 | head -n 1 | extract_semver
}

check_pip() {
  has_cmd python3 && python3 -m pip --version >/dev/null 2>&1
}

check_venv() {
  has_cmd python3 && python3 -m venv --help >/dev/null 2>&1
}

check_docker_compose() {
  has_cmd docker && docker compose version >/dev/null 2>&1
}

aws_is_ready() {
  if $FORCE_INSTALL || ! has_cmd aws; then
    return 1
  fi
  local ver major
  ver="$(get_aws_ver)"
  major="${ver%%.*}"
  [[ -n "$major" ]] && ((10#$major >= 2))
}

python_is_ready() {
  if $FORCE_INSTALL || ! has_cmd python3 || ! check_pip; then
    return 1
  fi
  local ver
  ver="$(get_python_ver)"
  [[ -n "$ver" ]] && version_ge "$ver" "$PYTHON_MIN_VERSION"
}

aws_arch_bundle() {
  case "$(uname -m)" in
    x86_64|amd64) echo "x86_64" ;;
    aarch64|arm64) echo "aarch64" ;;
    *)
      echo "Error: 未対応の CPU アーキテクチャです: $(uname -m)" >&2
      exit 1
      ;;
  esac
}

tf_arch() {
  case "$(uname -m)" in
    x86_64|amd64) echo "amd64" ;;
    aarch64|arm64) echo "arm64" ;;
    *)
      echo "Error: 未対応の CPU アーキテクチャです: $(uname -m)" >&2
      exit 1
      ;;
  esac
}

check_tools() {
  if [[ "$INSTALL_GH" != "true" && "$INSTALL_DOCKER" == "true" ]]; then
    "$CHECK_SCRIPT" --without-gh --with-docker
  elif [[ "$INSTALL_GH" != "true" ]]; then
    "$CHECK_SCRIPT" --without-gh
  elif [[ "$INSTALL_DOCKER" == "true" ]]; then
    "$CHECK_SCRIPT" --with-docker
  else
    "$CHECK_SCRIPT"
  fi
}

install_aws_cli_linux() {
  if aws_is_ready; then
    echo "[SKIP] aws CLI v2 ($(get_aws_ver)) は導入済みです"
    return
  fi
  echo "[INSTALL] AWS CLI v2..."
  ensure_tmp_dir
  local arch
  arch="$(aws_arch_bundle)"
  curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-${arch}.zip" -o "${TMP_DIR}/awscliv2.zip"
  unzip -q -o "${TMP_DIR}/awscliv2.zip" -d "${TMP_DIR}"
  run_root "${TMP_DIR}/aws/install" --update
}

install_terraform_zip_linux() {
  echo "[INSTALL] Terraform v${TERRAFORM_FALLBACK_VERSION}（公式バイナリ ZIP フォールバック）..."
  ensure_tmp_dir
  local arch
  arch="$(tf_arch)"
  curl -fsSL "https://releases.hashicorp.com/terraform/${TERRAFORM_FALLBACK_VERSION}/terraform_${TERRAFORM_FALLBACK_VERSION}_linux_${arch}.zip" -o "${TMP_DIR}/terraform.zip"
  unzip -q -o "${TMP_DIR}/terraform.zip" -d "${TMP_DIR}/tf"
  run_root install -m 0755 "${TMP_DIR}/tf/terraform" /usr/local/bin/terraform
}

terraform_is_ready() {
  if $FORCE_INSTALL || ! has_cmd terraform; then
    return 1
  fi
  local ver
  ver="$(get_terraform_ver)"
  [[ -n "$ver" ]] && version_ge "$ver" "$TERRAFORM_MIN_VERSION"
}

node_is_ready() {
  if $FORCE_INSTALL || ! has_cmd node || ! has_cmd npm; then
    return 1
  fi
  local ver
  ver="$(get_node_ver)"
  [[ -n "$ver" ]] && node_version_supported "$ver"
}

gh_is_ready() {
  if $FORCE_INSTALL || ! has_cmd gh; then
    return 1
  fi
  local ver
  ver="$(get_gh_ver)"
  [[ -n "$ver" ]] && version_ge "$ver" "$GH_MIN_VERSION"
}

all_targets_ready() {
  local -a args=(--quiet)
  if [[ "$INSTALL_GH" == "true" ]]; then
    args+=(--require-gh)
  else
    args+=(--without-gh)
  fi
  if [[ "$INSTALL_DOCKER" == "true" ]]; then
    args+=(--with-docker)
  fi
  "$CHECK_SCRIPT" "${args[@]}"
}

ensure_apt_updated() {
  if [[ "$APT_UPDATED" != "true" ]]; then
    run_root apt-get update -y
    APT_UPDATED=true
  fi
}

install_linux_apt() {
  echo "[1/5] APT 基本パッケージ・Python 3・curl・jq・openssl を確認/導入中..."
  local -a missing_pkgs=()
  if $FORCE_INSTALL; then
    missing_pkgs=(curl jq openssl unzip ca-certificates gnupg python3 python3-pip python3-venv)
  else
    has_cmd curl || missing_pkgs+=(curl)
    has_cmd jq || missing_pkgs+=(jq)
    has_cmd openssl || missing_pkgs+=(openssl)
    has_cmd unzip || missing_pkgs+=(unzip)
    has_cmd gpg || missing_pkgs+=(gnupg)
    python_is_ready || missing_pkgs+=(python3 python3-pip)
    check_venv || missing_pkgs+=(python3-venv)
    [[ -d /etc/ssl/certs ]] || missing_pkgs+=(ca-certificates)
  fi

  if [[ "${#missing_pkgs[@]}" -eq 0 ]]; then
    echo "[SKIP] 基本パッケージ（curl, jq, openssl, unzip, gpg, python3, pip, venv）は導入済みです"
  else
    echo "[INSTALL] 未導入の基本パッケージを導入します: ${missing_pkgs[*]}"
    ensure_apt_updated
    run_root env DEBIAN_FRONTEND=noninteractive apt-get install -y "${missing_pkgs[@]}"
  fi

  echo "[2/5] AWS CLI v2 を確認/導入中..."
  install_aws_cli_linux

  echo "[3/5] Terraform (>= ${TERRAFORM_MIN_VERSION}) を確認/導入中..."
  if terraform_is_ready; then
    echo "[SKIP] terraform ($(get_terraform_ver)) は導入済みです"
  else
    local codename=""
    if [[ -f /etc/os-release ]]; then
      # shellcheck disable=SC1091
      codename="$(. /etc/os-release && echo "${VERSION_CODENAME:-}")"
    fi
    run_root mkdir -p -m 0755 /usr/share/keyrings
    if [[ -n "$codename" ]] \
      && curl -fsSL https://apt.releases.hashicorp.com/gpg \
        | run_root gpg --dearmor --yes -o /usr/share/keyrings/hashicorp-archive-keyring.gpg \
      && echo "deb [signed-by=/usr/share/keyrings/hashicorp-archive-keyring.gpg] https://apt.releases.hashicorp.com ${codename} main" \
        | run_root tee /etc/apt/sources.list.d/hashicorp.list >/dev/null \
      && { APT_UPDATED=false; ensure_apt_updated; } \
      && run_root env DEBIAN_FRONTEND=noninteractive apt-get install -y terraform; then
      echo "[OK] HashiCorp 公式 APT リポジトリから Terraform を導入しました"
    else
      echo "[WARN] APT リポジトリからの Terraform 導入に失敗したため、公式バイナリ ZIP に切り替えます"
      run_root rm -f /etc/apt/sources.list.d/hashicorp.list
      install_terraform_zip_linux
    fi
  fi

  echo "[4/5] Node.js (${NODE_SUPPORTED_VERSIONS}) / npm を確認/導入中..."
  if node_is_ready; then
    echo "[SKIP] node (v$(get_node_ver)) / npm は導入済みです"
  else
    run_root mkdir -p -m 0755 /etc/apt/keyrings
    curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key \
      | run_root gpg --dearmor --yes -o /etc/apt/keyrings/nodesource.gpg
    echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_22.x nodistro main" \
      | run_root tee /etc/apt/sources.list.d/nodesource.list >/dev/null
    APT_UPDATED=false
    ensure_apt_updated
    run_root env DEBIAN_FRONTEND=noninteractive apt-get install -y nodejs
  fi

  echo "[5/5] オプションツールを確認/導入中..."
  if [[ "$INSTALL_GH" == "true" ]]; then
    if gh_is_ready; then
      echo "[SKIP] gh ($(get_gh_ver)) は導入済みです"
    else
      run_root mkdir -p -m 0755 /etc/apt/keyrings
      curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
        | run_root tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
      run_root chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
      echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
        | run_root tee /etc/apt/sources.list.d/github-cli.list >/dev/null
      APT_UPDATED=false
      ensure_apt_updated
      run_root env DEBIAN_FRONTEND=noninteractive apt-get install -y gh
    fi
  else
    echo "[SKIP] --without-gh 指定のため gh の導入をスキップしました"
  fi

  if [[ "$INSTALL_DOCKER" == "true" ]]; then
    if ! $FORCE_INSTALL && check_docker_compose; then
      echo "[SKIP] docker compose は導入済みです"
    else
      ensure_apt_updated
      if ! run_root env DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-v2; then
        echo "[WARN] docker-compose-v2 が見つからないため docker.io と docker-compose-plugin の導入を試みます"
        run_root env DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-plugin || {
          echo "Error: Docker Compose v2 の自動導入に失敗しました。Docker 公式ドキュメントから導入してください。" >&2
          exit 1
        }
      fi
    fi
  fi
}

install_linux_rpm() {
  local pkg_mgr="dnf"
  if ! has_cmd dnf && has_cmd yum; then
    pkg_mgr="yum"
  fi

  echo "[1/5] ${pkg_mgr} 基本パッケージ・Python 3・curl・jq・openssl を確認/導入中..."
  local -a missing_pkgs=()
  if $FORCE_INSTALL; then
    missing_pkgs=(curl jq openssl unzip python3 python3-pip)
  else
    has_cmd curl || missing_pkgs+=(curl)
    has_cmd jq || missing_pkgs+=(jq)
    has_cmd openssl || missing_pkgs+=(openssl)
    has_cmd unzip || missing_pkgs+=(unzip)
    python_is_ready || missing_pkgs+=(python3 python3-pip)
  fi

  if [[ "${#missing_pkgs[@]}" -eq 0 ]]; then
    echo "[SKIP] 基本パッケージ（curl, jq, openssl, unzip, python3, pip）は導入済みです"
  else
    echo "[INSTALL] 未導入の基本パッケージを導入します: ${missing_pkgs[*]}"
    run_root "$pkg_mgr" install -y "${missing_pkgs[@]}"
  fi

  echo "[2/5] AWS CLI v2 を確認/導入中..."
  install_aws_cli_linux

  echo "[3/5] Terraform (>= ${TERRAFORM_MIN_VERSION}) を確認/導入中..."
  if terraform_is_ready; then
    echo "[SKIP] terraform ($(get_terraform_ver)) は導入済みです"
  else
    local repo_url="https://rpm.releases.hashicorp.com/RHEL/hashicorp.repo"
    if [[ -f /etc/os-release ]] && grep -qi "amazon linux" /etc/os-release; then
      repo_url="https://rpm.releases.hashicorp.com/AmazonLinux/hashicorp.repo"
    elif [[ -f /etc/os-release ]] && grep -qi "fedora" /etc/os-release; then
      repo_url="https://rpm.releases.hashicorp.com/fedora/hashicorp.repo"
    fi
    if curl -fsSL "$repo_url" | run_root tee /etc/yum.repos.d/hashicorp.repo >/dev/null \
      && run_root "$pkg_mgr" install -y terraform; then
      echo "[OK] HashiCorp 公式 RPM リポジトリから Terraform を導入しました"
    else
      echo "[WARN] RPM リポジトリからの Terraform 導入に失敗したため、公式バイナリ ZIP に切り替えます"
      run_root rm -f /etc/yum.repos.d/hashicorp.repo
      install_terraform_zip_linux
    fi
  fi

  echo "[4/5] Node.js (${NODE_SUPPORTED_VERSIONS}) / npm を確認/導入中..."
  if node_is_ready; then
    echo "[SKIP] node (v$(get_node_ver)) / npm は導入済みです"
  else
    curl -fsSL https://rpm.nodesource.com/setup_22.x | run_root bash -
    run_root "$pkg_mgr" install -y nodejs
  fi

  echo "[5/5] オプションツールを確認/導入中..."
  if [[ "$INSTALL_GH" == "true" ]]; then
    if gh_is_ready; then
      echo "[SKIP] gh ($(get_gh_ver)) は導入済みです"
    else
      curl -fsSL https://cli.github.com/packages/rpm/gh-cli.repo \
        | run_root tee /etc/yum.repos.d/gh-cli.repo >/dev/null
      run_root "$pkg_mgr" install -y gh
    fi
  else
    echo "[SKIP] --without-gh 指定のため gh の導入をスキップしました"
  fi

  if [[ "$INSTALL_DOCKER" == "true" ]]; then
    if ! $FORCE_INSTALL && check_docker_compose; then
      echo "[SKIP] docker compose は導入済みです"
    else
      run_root "$pkg_mgr" install -y docker || {
        echo "Error: Docker の自動導入に失敗しました。Docker 公式ドキュメントから導入してください。" >&2
        exit 1
      }
      if ! check_docker_compose; then
        echo "[WARN] docker compose v2 プラグインが見つかりません。必要に応じて docker-compose-plugin を追加してください。"
      fi
    fi
  fi
}

install_macos() {
  if ! has_cmd brew; then
    echo "Error: Homebrew が見つかりません。https://brew.sh の手順でインストールしてから再実行してください。" >&2
    exit 1
  fi
  echo "[1/2] Homebrew で未導入・旧版のツールを確認/導入中..."
  local -a formulas=()
  local installed_node_formula=false
  local installed_python_formula=false
  local install_terraform_formula=false

  if aws_is_ready; then
    echo "[SKIP] aws CLI v2 ($(get_aws_ver)) は導入済みです"
  else
    formulas+=(awscli)
  fi
  if terraform_is_ready; then
    echo "[SKIP] terraform ($(get_terraform_ver)) は導入済みです"
  else
    formulas+=(hashicorp/tap/terraform)
    install_terraform_formula=true
  fi
  if python_is_ready; then
    echo "[SKIP] python3 ($(get_python_ver)) / pip は導入済みです"
  else
    formulas+=(python@3.12)
    installed_python_formula=true
  fi
  if node_is_ready; then
    echo "[SKIP] node (v$(get_node_ver)) / npm は導入済みです"
  else
    formulas+=(node@22)
    installed_node_formula=true
  fi
  for pair in "jq:jq" "openssl:openssl" "curl:curl"; do
    local cmd="${pair%%:*}"
    local formula="${pair##*:}"
    if ! $FORCE_INSTALL && has_cmd "$cmd"; then
      echo "[SKIP] ${cmd} は導入済みです"
    else
      formulas+=("$formula")
    fi
  done
  if [[ "$INSTALL_GH" == "true" ]]; then
    if gh_is_ready; then
      echo "[SKIP] gh ($(get_gh_ver)) は導入済みです"
    else
      formulas+=(gh)
    fi
  else
    echo "[SKIP] --without-gh 指定のため gh の導入をスキップしました"
  fi

  if [[ "${#formulas[@]}" -gt 0 ]]; then
    echo "[INSTALL] Homebrew formula を導入します: ${formulas[*]}"
    if [[ "$install_terraform_formula" == "true" ]]; then
      brew tap hashicorp/tap
    fi
    brew install "${formulas[@]}"
  else
    echo "[SKIP] すべての Homebrew formula は導入済みです"
  fi

  if [[ "$installed_python_formula" == "true" ]]; then
    local python_bin
    python_bin="$(brew --prefix python@3.12)/bin"
    export PATH="${python_bin}:$PATH"
    echo "[INFO] 新しいシェルでも Python 3.12 を利用する場合は以下を ~/.zshrc 等に追加してください:"
    echo "       export PATH=\"${python_bin}:\$PATH\""
  fi

  if [[ "$installed_node_formula" == "true" ]]; then
    local node_bin
    node_bin="$(brew --prefix node@22)/bin"
    export PATH="${node_bin}:$PATH"
    echo "[INFO] 新しいシェルでも node@22 を利用する場合は以下を ~/.zshrc 等に追加してください:"
    echo "       export PATH=\"${node_bin}:\$PATH\""
  fi

  if [[ "$INSTALL_DOCKER" == "true" ]]; then
    echo "[2/2] Docker Desktop (cask) を確認/導入中..."
    if ! $FORCE_INSTALL && check_docker_compose; then
      echo "[SKIP] docker compose は導入済みです"
    else
      brew install --cask docker
      echo "[INFO] Docker Desktop.app を起動してから docker compose を利用してください。"
    fi
  fi
}

if [[ "$CHECK_ONLY" == "true" ]]; then
  check_tools
  exit $?
fi

if ! $FORCE_INSTALL && all_targets_ready; then
  check_tools
  echo "すべての対象ツールは導入済みのため、インストールをスキップしました。（再導入・更新する場合は --force を指定してください）"
  exit 0
fi

OS_NAME="$(uname -s)"
case "$OS_NAME" in
  Linux)
    if has_cmd apt-get; then
      install_linux_apt
    elif has_cmd dnf || has_cmd yum; then
      install_linux_rpm
    else
      echo "Error: 未対応の Linux パッケージマネージャです。必要なツールを手動で導入してください。" >&2
      exit 1
    fi
    ;;
  Darwin)
    install_macos
    ;;
  *)
    echo "Error: 未対応の OS です: ${OS_NAME}" >&2
    exit 1
    ;;
esac

echo ""
check_tools
