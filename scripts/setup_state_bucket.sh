#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Usage: ./scripts/setup_state_bucket.sh BUCKET [--key STATE_KEY] [--create]" >&2
  exit 1
}

[[ ${1:-} =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]] || usage
bucket=$1
shift
backend="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/infrastructure/backend.hcl"
key=""
if [[ ${1:-} == --key ]]; then
  [[ ${2:-} =~ ^[a-zA-Z0-9_][a-zA-Z0-9_./-]*$ && $2 != */ && $2 != *//* && /$2/ != */../* && /$2/ != */./* ]] || usage
  key=$2
  shift 2
  if [[ -e $backend || -L $backend ]]; then
    echo "[NG] 既存の backend.hcl は上書きしません。--key を外して確認してください。" >&2
    exit 1
  fi
fi
[[ $# -eq 0 || ( $# -eq 1 && $1 == --create ) ]] || usage
region=ap-northeast-1
export AWS_PAGER=""
account=$(aws sts get-caller-identity --region "$region" --query Account --output text)
echo "AWS Account: $account / Region: $region / Bucket: $bucket"

s3() {
  aws s3api "$@" --bucket "$bucket" --region "$region" --expected-bucket-owner "$account" --output json
}

if ! result=$(s3 head-bucket 2>&1); then
  if [[ $result != *"(404) when calling the HeadBucket operation"* ]]; then
    echo "$result" >&2
    exit 1
  fi
  if [[ ${1:-} != --create ]]; then
    echo "[未作成] 作成する場合は保存先を確認して --create を指定してください。" >&2
    exit 2
  fi
  aws s3api create-bucket --bucket "$bucket" --region "$region" \
    --create-bucket-configuration "LocationConstraint=$region" --output json
  s3 put-public-access-block --public-access-block-configuration \
    'BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true'
  s3 put-bucket-encryption --server-side-encryption-configuration \
    '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
  s3 put-bucket-versioning --versioning-configuration Status=Enabled
  echo "新規作成しました。バージョニングの反映のため、初回書き込みまで 15 分待ってください。"
fi

if ! s3 get-bucket-location | jq -e --arg region "$region" '.LocationConstraint == $region' >/dev/null; then
  echo "[NG] バケットのリージョンが $region であることを確認できません。" >&2
  exit 1
fi
if ! s3 get-public-access-block | jq -e '.PublicAccessBlockConfiguration |
  .BlockPublicAcls and .IgnorePublicAcls and .BlockPublicPolicy and .RestrictPublicBuckets' >/dev/null; then
  echo "[NG] パブリックアクセスブロック全項目の有効化を確認できません。" >&2
  exit 1
fi
if ! s3 get-bucket-versioning | jq -e '.Status == "Enabled"' >/dev/null; then
  echo "[NG] バージョニングの有効化を確認できません。" >&2
  exit 1
fi
encryption=$(s3 get-bucket-encryption | jq -e '.ServerSideEncryptionConfiguration.Rules[0].ApplyServerSideEncryptionByDefault')
algorithm=$(jq -r '.SSEAlgorithm' <<<"$encryption")
kms_key=""
case "$algorithm" in
  AES256) ;;
  aws:kms)
    kms_key=$(jq -r '.KMSMasterKeyID // ""' <<<"$encryption")
    if [[ -n $key && ! $kms_key =~ ^arn:aws:kms:ap-northeast-1:[0-9]{12}:key/[a-zA-Z0-9-]+$ ]]; then
      echo "[NG] KMS キー ARN を取得できません。backend.hcl を手動で設定してください。" >&2
      exit 1
    fi
    echo "SSE-KMS: kms_key_id と KMS 権限を確認してください。" ;;
  *) echo "[NG] 未対応の暗号化方式: $algorithm" >&2; exit 1 ;;
esac
if [[ -n $key ]]; then
  set -o noclobber
  {
    printf 'bucket = "%s"\nkey    = "%s"\nregion = "%s"\n' "$bucket" "$key" "$region"
    if [[ -n $kms_key ]]; then
      printf 'kms_key_id = "%s"\n' "$kms_key"
    fi
  } > "$backend"
  echo "infrastructure/backend.hcl を作成しました（key: $key）。"
fi
echo "[OK] State 用バケットを確認しました（$algorithm）。"
