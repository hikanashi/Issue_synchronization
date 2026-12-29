---
name: dynamodb-and-ghe-sync
description: >-
  backend/ の FastAPI・DynamoDB リポジトリ・GHEC Issue/コメント/マイルストーン同期処理や
  mock_ghe/ の実装・修正・コードレビュー・テスト追加を行う際に使用するスキル。DynamoDB 予約語衝突の防止、
  GitHub Issue 採番依存 ID の 2 段階反映、CORS 配下での例外・500 応答保証の実装ガードレールと
  検証手順を提供する。
---

# Backend（DynamoDB / FastAPI / GHEC 同期）実装ガードレール

`backend/**/*.py` および `mock_ghe/**/*.py` の実装・修正・コードレビュー・テスト追加を行う際は、以下の 3 つの原則を守り、変更後に単体テストで確認します。

## 1. DynamoDB 式での予約語衝突防止

- `UpdateExpression` / `ConditionExpression` / `FilterExpression` / `ProjectionExpression` では、`consumed`, `status`, `state`, `name`, `source`, `comment` 等の属性名を直接書かず、必ず `ExpressionAttributeNames`（`#attr`）でエイリアスする。
- `InMemoryRepository` だけでなく、`DynamoDBRepository`（[store.py](../../../backend/app/repositories/store.py)）の式パラメータ（`UpdateExpression` / `ExpressionAttributeNames` 等）を検証する単体テストを [test_dynamodb_repository.py](../../../backend/tests/test_dynamodb_repository.py) に追加・更新する。

## 2. GHEC 採番依存 ID の 2 段階反映

- GitHub Issue 番号から確定 ID（`req_<issue_number>` 等）を生成する場合、初回 `create_issue` 時に仮 ID（`id=pending` 等）で埋め込んだポータル参照リンク・添付リンクは、採番直後に必ず `update_issue_body`（`PATCH /repos/{owner}/{repo}/issues/{issue_number}`）で確定 ID に更新する。
- 関連実装:
  - 採番・本文更新フロー: [portal_service.py](../../../backend/app/services/portal_service.py)
  - GitHub API クライアント: [github_client.py](../../../backend/app/services/github_client.py)
  - ローカル GHEC シミュレーター: [core.py](../../../mock_ghe/core.py) / [app.py](../../../mock_ghe/app.py)

## 3. CORS 配下での 500 応答保証

- FastAPI で予期しない例外が発生してもブラウザ側で CORS エラー（`Failed to fetch`）にならないよう、`CORSMiddleware` が最外層でレスポンスをラップし、内側で例外を JSON 500 応答に変換するミドルウェア順序を維持する（参照: [main.py](../../../backend/app/main.py)）。

## 検証手順

変更後は以下を実行して、`test_dynamodb_repository.py`・`test_mock_ghe.py`・`test_synchronization.py` を含む単体テストを確認する。

```bash
python3 -m unittest discover -s backend/tests -v
```
