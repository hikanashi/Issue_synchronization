#!/usr/bin/env bash
set -euo pipefail

# terraform apply の前に事前設定の有無・整合性を一括チェックするスクリプト（読み取り専用）

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TFVARS_PATH="${ROOT_DIR}/infrastructure/terraform.tfvars"
ALLOW_UNCONFIGURED_GITHUB_PARAMETERS=false

usage() {
  cat <<'EOF'
Usage: ./scripts/preflight_check.sh [OPTIONS]

Options:
  --tfvars PATH  検証する tfvars ファイルのパス（デフォルト: infrastructure/terraform.tfvars）
  --allow-unconfigured-github-parameters  App 未設定の初回 apply を明示的に許可
  -h, --help     このヘルプを表示
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tfvars)
      if [[ $# -lt 2 ]]; then
        echo "Error: --tfvars にはファイルパスを指定してください。" >&2
        exit 1
      fi
      TFVARS_PATH="$2"
      shift
      ;;
    --allow-unconfigured-github-parameters)
      ALLOW_UNCONFIGURED_GITHUB_PARAMETERS=true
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

failed=0

echo "=== 事前設定チェック (preflight_check) ==="
echo "対象 tfvars: ${TFVARS_PATH}"
echo

# ---------------------------------------------------------------------------
# [1/5] 前提 CLI ツール確認
# ---------------------------------------------------------------------------
echo "[1/5] 前提 CLI ツール確認"
if [[ -x "${ROOT_DIR}/scripts/check_tools.sh" ]]; then
  if ! "${ROOT_DIR}/scripts/check_tools.sh" --without-gh; then
    echo "[NG] 未導入または旧版の CLI ツールがあります。ホスト上で ./scripts/install_tools.sh を実行してツールイメージを再ビルドしてください。"
    failed=1
  fi
else
  echo "[NG] scripts/check_tools.sh が見つかりません。"
  failed=1
fi
echo

# ---------------------------------------------------------------------------
# [2/5] AWS CLI (SSO) 認証セッション・リージョン確認
# ---------------------------------------------------------------------------
echo "[2/5] AWS CLI (SSO) 認証セッション確認"
AWS_AUTH_OK=false
if command -v aws >/dev/null 2>&1; then
  if caller_json="$(aws sts get-caller-identity --output json 2>/dev/null)"; then
    AWS_AUTH_OK=true
    python3 -c '
import json, sys
d = json.loads(sys.argv[1])
print("[OK] AWS 認証有効: Account=" + str(d.get("Account")) + " / Arn=" + str(d.get("Arn")))
' "$caller_json"
  else
    profile_hint="${AWS_PROFILE:-default}"
    echo "[NG] AWS 認証セッションが無効または未ログインです。"
    echo "     初回設定: aws configure sso"
    echo "     再ログイン: aws sso login --profile \"${profile_hint}\""
    failed=1
  fi
else
  echo "[NG] aws コマンドが見つかりません。"
  failed=1
fi
echo

# ---------------------------------------------------------------------------
# [3/5] terraform.tfvars 設定値チェック
# ---------------------------------------------------------------------------
echo "[3/5] terraform.tfvars 設定値チェック"
if [[ ! -f "${TFVARS_PATH}" ]]; then
  echo "[NG] ${TFVARS_PATH} が見つかりません。"
  echo "     まず次を実行して作成・編集してください:"
  echo "     cp infrastructure/terraform.tfvars.example infrastructure/terraform.tfvars"
  echo
  echo "=== チェック結果: NG（tfvars 未作成のため以降のチェックを中断） ==="
  exit 1
fi

PARSED_JSON="$(python3 - "${TFVARS_PATH}" <<'PY'
import json, re, sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8")

def strip_comments(src: str) -> str:
    out = []
    i = 0
    n = len(src)
    in_str = False
    while i < n:
        ch = src[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "#":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)

def parse_value(raw: str):
    raw = raw.strip()
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw.startswith('"') and raw.endswith('"'):
        return json.loads(raw)
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        items = []
        buf = []
        in_str = False
        i = 0
        while i < len(inner):
            ch = inner[i]
            if in_str:
                buf.append(ch)
                if ch == "\\" and i + 1 < len(inner):
                    buf.append(inner[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                    buf.append(ch)
                elif ch == ",":
                    part = "".join(buf).strip()
                    if part:
                        items.append(parse_value(part))
                    buf = []
                else:
                    buf.append(ch)
            i += 1
        part = "".join(buf).strip()
        if part:
            items.append(parse_value(part))
        return items
    if re.fullmatch(r"-?[0-9]+", raw):
        return int(raw)
    return raw

cleaned = strip_comments(text)
values = {}
i = 0
n = len(cleaned)
while i < n:
    while i < n and cleaned[i].isspace():
        i += 1
    if i >= n:
        break
    m = re.match(r"([A-Za-z_][A-Za-z0-9_-]*)\s*=", cleaned[i:])
    if not m:
        while i < n and cleaned[i] != "\n":
            i += 1
        continue
    key = m.group(1)
    i += m.end()
    while i < n and cleaned[i] in " \t":
        i += 1
    if i < n and cleaned[i] == "[":
        start = i
        depth = 0
        in_str = False
        while i < n:
            ch = cleaned[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
            i += 1
        values[key] = parse_value(cleaned[start:i])
    else:
        start = i
        in_str = False
        while i < n:
            ch = cleaned[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "\n":
                    break
            i += 1
        values[key] = parse_value(cleaned[start:i].strip())

print(json.dumps(values, ensure_ascii=False))
PY
)"

tf_check_exit=0
python3 - 3<<<"$PARSED_JSON" <<'PY' || tf_check_exit=$?
import json, os, re, sys

vals = json.load(os.fdopen(3))
failed = False

project_name = str(vals.get("project_name", "issue-sync-portal")).strip()
if re.fullmatch(r"[a-z0-9-]+", project_name):
    print(f"[OK] project_name = \"{project_name}\"（新規 AWS リソース名のプレフィックス）")
else:
    print(f"[NG] project_name の形式が不正です: \"{project_name}\"（半角英小文字・数字・ハイフンのみ）")
    failed = True

env = str(vals.get("environment", "prod")).strip()
if re.fullmatch(r"[a-z0-9-]+", env):
    print(f"[OK] environment = \"{env}\"")
else:
    print(f"[NG] environment の形式が不正です: \"{env}\"（半角英小文字・数字・ハイフンのみ）")
    failed = True

region = str(vals.get("aws_region", "ap-northeast-1")).strip()
if region == "ap-northeast-1":
    print(f"[OK] aws_region = \"{region}\"（東京リージョン）")
else:
    print(f"[INFO] aws_region = \"{region}\"（東京リージョンは \"ap-northeast-1\" です）")

pool_id = str(vals.get("existing_cognito_user_pool_id", "")).strip()
if pool_id == "ap-northeast-1_XXXXXXXXX":
    print("[NG] existing_cognito_user_pool_id がサンプル値のままです。既存プールを使う場合は実 ID、新規作成する場合は \"\"（空文字）を設定してください。")
    failed = True
elif pool_id == "":
    print("[OK] existing_cognito_user_pool_id = \"\"（Terraform で専用 Cognito User Pool を新規作成）")
else:
    print(f"[OK] existing_cognito_user_pool_id = \"{pool_id}\"")

domain = str(vals.get("existing_cognito_domain", "")).strip()
if domain == "https://your-domain.auth.ap-northeast-1.amazoncognito.com":
    print("[NG] existing_cognito_domain がサンプル値のままです。自動検出する場合は \"\"（空文字）にしてください。")
    failed = True
elif domain == "":
    print("[OK] existing_cognito_domain = \"\"（既存 User Pool から自動検出 / 新規作成時は自動生成）")
else:
    print(f"[OK] existing_cognito_domain = \"{domain}\"（明示指定）")

create_prefix = str(vals.get("create_cognito_domain_prefix", "")).strip()
if create_prefix:
    if not re.fullmatch(r"[a-z0-9-]+", create_prefix):
        print(f"[NG] create_cognito_domain_prefix の形式が不正です: \"{create_prefix}\"（半角英小文字・数字・ハイフンのみ）")
        failed = True
    elif re.search(r"(aws|amazon|cognito)", create_prefix):
        print(f"[NG] create_cognito_domain_prefix に予約語 (aws/amazon/cognito) は使用できません: \"{create_prefix}\"")
        failed = True
    else:
        print(f"[INFO] create_cognito_domain_prefix = \"{create_prefix}\"")

owner = str(vals.get("github_repo_owner", "")).strip()
repo_name = str(vals.get("github_repo_name", "")).strip()
if not owner or owner == "your-enterprise-org":
    print("[NG] github_repo_owner が未設定またはサンプル値のままです。")
    failed = True
else:
    print(f"[OK] github_repo_owner = \"{owner}\"")

if not repo_name or repo_name == "your-system-repository":
    print("[NG] github_repo_name が未設定またはサンプル値のままです。")
    failed = True
else:
    print(f"[OK] github_repo_name = \"{repo_name}\"")

allowed_cidrs = vals.get("allowed_cidrs", [])
if isinstance(allowed_cidrs, list) and len(allowed_cidrs) == 0:
    print("[WARN] allowed_cidrs が空配列 [] です（IP 制限は無効になります。本番運用時は許可 IP/CIDR を指定してください）。")
elif isinstance(allowed_cidrs, list):
    print(f"[OK] allowed_cidrs: {len(allowed_cidrs)} 件設定済み")

sys.exit(1 if failed else 0)
PY
if [[ "$tf_check_exit" -ne 0 ]]; then
  failed=1
fi
echo

get_tfvar() {
  local key="$1"
  local default_val="${2:-}"
  python3 - "$key" "$default_val" 3<<<"$PARSED_JSON" <<'PY'
import json, os, sys
vals = json.load(os.fdopen(3))
key = sys.argv[1]
default_val = sys.argv[2]
v = vals.get(key, default_val)
if isinstance(v, bool):
    print("true" if v else "false")
elif v is None:
    print(default_val)
else:
    print(str(v).strip())
PY
}

AWS_REGION="$(get_tfvar aws_region ap-northeast-1)"
POOL_ID="$(get_tfvar existing_cognito_user_pool_id)"
CLIENT_ID="$(get_tfvar existing_cognito_client_id)"
EXPLICIT_DOMAIN="$(get_tfvar existing_cognito_domain)"
CREATE_DOMAIN_PREFIX="$(get_tfvar create_cognito_domain_prefix)"
GH_API_BASE="$(get_tfvar github_api_base_url https://api.github.com)"
GH_OWNER="$(get_tfvar github_repo_owner)"
GH_REPO="$(get_tfvar github_repo_name)"
GH_APP_ID="$(get_tfvar github_app_id)"
GH_INST_ID="$(get_tfvar github_installation_id)"
GH_KEY_PATH_RAW="$(get_tfvar github_private_key_path)"
GH_KEY_PEM="$(get_tfvar github_private_key)"
GH_TOKEN_VAL="$(get_tfvar github_token)"

if [[ -n "$GH_APP_ID" || -n "$GH_INST_ID" || -n "$GH_KEY_PATH_RAW" || -n "$GH_KEY_PEM" ]]; then
  if [[ -z "$GH_APP_ID" || -z "$GH_INST_ID" || ( -z "$GH_KEY_PATH_RAW" && -z "$GH_KEY_PEM" ) ]]; then
    echo "[NG] GitHub App の ID・Installation ID・秘密鍵はすべて設定してください。"
    failed=1
  fi
elif [[ "$ALLOW_UNCONFIGURED_GITHUB_PARAMETERS" == "true" ]]; then
  echo "[WARN] App 未設定で初回 apply する明示的な許可を受け取りました。既存 SSM 値がないことを確認してください。"
else
  echo "[NG] GitHub App 情報が未設定です。初回 apply で未設定 SSM 値を作成する場合は --allow-unconfigured-github-parameters を指定してください。"
  failed=1
fi

lookup_domain_owner_pool() {
  local prefix="$1"
  local result
  if ! result="$(aws cognito-idp describe-user-pool-domain \
    --region "$AWS_REGION" --domain "$prefix" --output json 2>/dev/null)"; then
    echo "[NG] Cognito ドメイン \"${prefix}\" の所有者を AWS CLI で確認できませんでした。権限と通信状態を確認してください。" >&2
    return 1
  fi
  if ! printf '%s' "$result" | python3 -c '
import json, sys
data = json.load(sys.stdin)
print((data.get("DomainDescription") or {}).get("UserPoolId", ""))
'; then
    echo "[NG] Cognito ドメイン \"${prefix}\" の応答を解析できませんでした。" >&2
    return 1
  fi
}

# ---------------------------------------------------------------------------
# [4/5] 既存 Amazon Cognito User Pool・Hosted UI ドメインの事前確認
# ---------------------------------------------------------------------------
echo "[4/5] 既存 Amazon Cognito User Pool・Hosted UI ドメイン確認"
if [[ "$AWS_AUTH_OK" != "true" ]]; then
  echo "[SKIP] AWS 認証が無効なため Cognito 実機チェックをスキップしました。"
elif [[ "$POOL_ID" == "ap-northeast-1_XXXXXXXXX" ]]; then
  echo "[SKIP] existing_cognito_user_pool_id がサンプル値のため Cognito 実機チェックをスキップしました。"
elif [[ -z "$POOL_ID" ]]; then
  echo "[OK] 新規 Cognito User Pool 作成モード: Hosted UI ドメインと専用 SPA App Client を Terraform で新規作成します。"
  if [[ -n "$CLIENT_ID" ]]; then
    echo "[NG] 新規 Cognito User Pool 作成時は existing_cognito_client_id を \"\" にしてください。"
    failed=1
  fi
  if [[ -n "$CREATE_DOMAIN_PREFIX" ]]; then
    if owner_pool="$(lookup_domain_owner_pool "$CREATE_DOMAIN_PREFIX")"; then
      if [[ -z "$owner_pool" ]]; then
        echo "[OK] create_cognito_domain_prefix = \"${CREATE_DOMAIN_PREFIX}\" は利用可能です。"
      else
        echo "[NG] create_cognito_domain_prefix = \"${CREATE_DOMAIN_PREFIX}\" は User Pool (${owner_pool}) で使用中です。"
        failed=1
      fi
    else
      failed=1
    fi
  fi
else
  if pool_json="$(aws cognito-idp describe-user-pool --region "$AWS_REGION" --user-pool-id "$POOL_ID" --output json 2>/dev/null)"; then
    pool_info="$(python3 - "$pool_json" "$AWS_REGION" <<'PY'
import json, sys
d = json.loads(sys.argv[1]).get("UserPool", {})
region = sys.argv[2]
domain = (d.get("Domain") or "").strip()
custom_domain = (d.get("CustomDomain") or "").strip()
prefix = (d.get("Domain") or "").strip()
name = d.get("Name") or ""
url = ""
if custom_domain:
    url = custom_domain if custom_domain.startswith("https://") else f"https://{custom_domain}"
elif domain:
    url = f"https://{domain}.auth.{region}.amazoncognito.com"
print(json.dumps({"name": name, "domain": prefix, "custom_domain": custom_domain, "url": url}, ensure_ascii=False))
PY
)"
    detected_url="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["url"])' "$pool_info")"
    detected_domain_prefix="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["domain"])' "$pool_info")"
    pool_name="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["name"])' "$pool_info")"
    echo "[OK] Cognito User Pool 存在確認: ${POOL_ID} (${pool_name})"

    if [[ -n "$detected_url" ]]; then
      echo "[OK] Hosted UI ドメイン設定済み: ${detected_url}"
      if [[ -z "$EXPLICIT_DOMAIN" ]]; then
        echo "     -> existing_cognito_domain = \"\" のままで自動取得されます。"
      fi
      if [[ -n "$CREATE_DOMAIN_PREFIX" && "$CREATE_DOMAIN_PREFIX" == "$detected_domain_prefix" ]]; then
        echo "[OK] create_cognito_domain_prefix は同じ User Pool の既存プレフィックスです。Terraform 管理中なら値を維持してください。"
      elif [[ -n "$CREATE_DOMAIN_PREFIX" ]]; then
        echo "[NG] Hosted UI ドメインが既に設定されているため、別の create_cognito_domain_prefix は指定できません。"
        failed=1
      elif [[ -n "$detected_domain_prefix" ]]; then
        echo "     -> Terraform が管理するドメインなら、create_cognito_domain_prefix に既存プレフィックスを維持してください。"
      fi
    elif [[ -n "$CREATE_DOMAIN_PREFIX" ]]; then
      if owner_pool="$(lookup_domain_owner_pool "$CREATE_DOMAIN_PREFIX")"; then
        if [[ -z "$owner_pool" ]]; then
          echo "[OK] 既存 User Pool に Hosted UI ドメインは未設定です。create_cognito_domain_prefix = \"${CREATE_DOMAIN_PREFIX}\" は利用可能で、terraform apply 時に新規作成されます。"
        elif [[ "$owner_pool" == "$POOL_ID" ]]; then
          echo "[OK] ドメインプレフィックス \"${CREATE_DOMAIN_PREFIX}\" は既にこの User Pool に紐づいています。"
        else
          echo "[NG] create_cognito_domain_prefix = \"${CREATE_DOMAIN_PREFIX}\" は別 User Pool (${owner_pool}) で使用中です。別のプレフィックスを指定してください。"
          failed=1
        fi
      else
        failed=1
      fi
    else
      echo "[NG] 指定された Cognito User Pool に Hosted UI ドメインがまだ設定されていません。"
      echo "     terraform.tfvars に次を追加すると Terraform で Hosted UI ドメインを安全に追加できます:"
      echo "     create_cognito_domain_prefix = \"<任意の英小文字・数字・ハイフン>\""
      echo "     （例: create_cognito_domain_prefix = \"issue-sync-portal-auth-xxxx\"）"
      failed=1
    fi

    if [[ -n "$CLIENT_ID" ]]; then
      if client_json="$(aws cognito-idp describe-user-pool-client --region "$AWS_REGION" --user-pool-id "$POOL_ID" --client-id "$CLIENT_ID" --output json 2>/dev/null)"; then
        client_exit=0
        python3 - "$CLIENT_ID" 3<<<"$client_json" <<'PY' || client_exit=$?
import json, os, sys
c = json.load(os.fdopen(3)).get("UserPoolClient", {})
cid = sys.argv[1]
failed = False
if c.get("ClientSecret"):
    print(f"[NG] 既存 App Client ({cid}) には ClientSecret が設定されています。SPA (PKCE) には Secret なしクライアントが必要です。existing_cognito_client_id = \"\" にして専用クライアントを自動作成してください。")
    failed = True
else:
    print(f"[OK] 既存 App Client ({cid}) はパブリッククライアント（Secret なし）です。")
flows = c.get("AllowedOAuthFlows") or []
if c.get("AllowedOAuthFlowsUserPoolClient") and "code" in flows:
    print("[OK] 既存 App Client の OAuth2 Authorization code grant が有効です。")
else:
    print(f"[NG] 既存 App Client ({cid}) で OAuth2 Authorization code grant が無効です。existing_cognito_client_id = \"\" にして専用クライアントを自動作成するか、設定を有効化してください。")
    failed = True
sys.exit(1 if failed else 0)
PY
        if [[ "$client_exit" -ne 0 ]]; then
          failed=1
        fi
      else
        echo "[NG] existing_cognito_client_id = \"${CLIENT_ID}\" が User Pool (${POOL_ID}) 内に見つかりません。"
        failed=1
      fi
    else
      echo "[OK] existing_cognito_client_id = \"\"（Terraform で専用 SPA App Client を1つ自動作成）"
    fi
  else
    echo "[NG] Cognito User Pool (${POOL_ID}) がリージョン ${AWS_REGION} に見つからないか、参照権限がありません。"
    if list_out="$(aws cognito-idp list-user-pools --region "$AWS_REGION" --max-results 10 --query 'UserPools[].{Name:Name,Id:Id}' --output table 2>/dev/null)"; then
      echo "     参考: ${AWS_REGION} の User Pool 一覧:"
      echo "$list_out"
    fi
    failed=1
  fi
fi
echo

# ---------------------------------------------------------------------------
# [5/5] GitHub Enterprise Cloud / GitHub App 事前設定確認
# ---------------------------------------------------------------------------
echo "[5/5] GitHub Enterprise Cloud / GitHub App 事前設定確認"
resolve_key_path() {
  local raw="$1"
  if [[ -z "$raw" ]]; then
    return 0
  fi
  local expanded="${raw/#\~/$HOME}"
  for cand in \
    "$expanded" \
    "${ROOT_DIR}/infrastructure/${raw}" \
    "${ROOT_DIR}/${raw}"; do
    if [[ -f "$cand" ]]; then
      printf '%s' "$cand"
      return 0
    fi
  done
  printf '%s' "$expanded"
}

RESOLVED_KEY_PATH="$(resolve_key_path "$GH_KEY_PATH_RAW")"
if [[ -n "$GH_KEY_PATH_RAW" && ! -f "$RESOLVED_KEY_PATH" ]]; then
  echo "[NG] github_private_key_path のファイルが見つかりません: ${GH_KEY_PATH_RAW}"
  failed=1
elif [[ -z "$GH_OWNER" || "$GH_OWNER" == "your-enterprise-org" || -z "$GH_REPO" || "$GH_REPO" == "your-system-repository" ]]; then
  echo "[SKIP] github_repo_owner / github_repo_name が未設定のため GitHub 疎通チェックをスキップしました。"
elif [[ -z "$GH_APP_ID" && -z "$GH_KEY_PATH_RAW" && -z "$GH_KEY_PEM" && -z "$GH_TOKEN_VAL" ]]; then
  echo "[WARN] GitHub App 認証情報 (github_app_id / github_installation_id / github_private_key_path) が未設定です。"
  echo "       初回 apply で SSM の未設定値を作成する場合は、明示的な許可オプションを使用してください。"
  echo "       GitHub App 作成後は tfvars に値を設定して apply してください。"
else
  gh_exit=0
  GITHUB_API_BASE_URL="$GH_API_BASE" \
  GITHUB_REPO_OWNER="$GH_OWNER" \
  GITHUB_REPO_NAME="$GH_REPO" \
  GITHUB_APP_ID="$GH_APP_ID" \
  GITHUB_INSTALLATION_ID="$GH_INST_ID" \
  GITHUB_PRIVATE_KEY_PATH="$RESOLVED_KEY_PATH" \
  GITHUB_PRIVATE_KEY="$GH_KEY_PEM" \
  GITHUB_TOKEN="$GH_TOKEN_VAL" \
  python3 "${ROOT_DIR}/scripts/configure_github.py" --verify-only || gh_exit=$?
  if [[ "$gh_exit" -ne 0 ]]; then
    failed=1
  fi
fi
echo

if [[ "$failed" -ne 0 ]]; then
  echo "=== チェック結果: NG（上記の [NG] 項目を解消してから terraform apply を実行してください） ==="
  exit 1
fi

echo "=== チェック結果: OK（terraform -chdir=infrastructure init && terraform -chdir=infrastructure apply を実行できます） ==="
