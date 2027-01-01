# ADR-0004: 設定ファイル分割・Docker Compose分割とRustFSの採用

- **ステータス**: Accepted
- **決定日**: 2026-12-29

## コンテキスト

コード保守性とローカル検証のしやすさを高めるため、設定ファイル管理および Docker Compose 検証環境に関して以下の要件・課題が発生した。

- カテゴリ・フォーム定義は増減やレビューが頻繁に発生するため、1 ファイルに集約すると差分競合や見通し悪化が起きる。
- ローカル Docker Compose 定義もサービス単位で見通しよく管理したい。
- 当初 S3 互換ストレージとして MinIO を採用していたが、開発停滞が懸念された。
- 実環境の AWS や GHEC に接続せずに、ユーザーポータル ⇔ API ⇔ DynamoDB / S3 ⇔ GHEC Webhook の双方向連携を一気通貫で確認したい。

## 決定内容

1. **設定ファイルの分割（1カテゴリ1ファイル）**
   - 旧 `config/categories.yaml` を廃止し、共通設定 `config/portal.yaml` とカテゴリ別 `config/categories/*.yaml`（`feature.yaml`, `bug.yaml`, `question.yaml`）に分割する。
   - 各ファイルに `order` を持たせ、読み込み時に `order`・ファイル名順ソートと `id` / `github_label` の重複検証を行う（単一ファイル指定の後方互換も維持）。
2. **Docker Compose のサービス別分割**
   - ルート `compose.yaml` は `include` と `depends_on` のみ記述し、各サービス定義は `compose/` 配下（`frontend.yaml`, `backend.yaml`, `dynamodb-local.yaml`, `rustfs.yaml`, `mock-ghe.yaml`）へ分割管理する。
3. **ローカル S3 互換ストレージに RustFS を採用**
   - MinIO を廃止し、`rustfs/rustfs:latest`（S3 API `:9000` / Web コンソール `:9001` / `RUSTFS_CORS_ALLOWED_ORIGINS: http://localhost:3000`）へ置き換える。
   - コンテナ間通信（`http://rustfs:9000`）とブラウザ向け署名付き URL（`http://localhost:9000`）で SigV4 エンドポイントを分離する。
4. **GHEC 開発者側シミュレーター（`mock_ghe/`）の同梱**
   - REST API 互換エンドポイントと HMAC-SHA256 署名付き Webhook 送信 UI を提供し、非公開画像ミラーリングを含む全フローをオフラインで検証可能にする。

## 検討した代替案

1. **単一 `categories.yaml` / 単一 `compose.yaml` の維持**: 初期ファイル数は少ないが、カテゴリ追加やサービス設定変更のたびに変更影響範囲が広がり、管理しやすい分割構成を求める要件に反するため不採用。
2. **MinIO の継続利用**: 開発停滞を踏まえ、保守継続性と S3 互換性を両立する RustFS へ移行。

## 影響・結果

- カテゴリ追加は `config/categories/` への YAML 追加のみで完結し、コード変更・PR コンフリクトを最小化できる。
- `docker compose up --build` で全 5 コンテナを一括起動でき、`docker compose -f compose/<service>.yaml up` による個別起動も容易になった。
- DynamoDB Local（`dynamodb-data`）・RustFS（`rustfs-data`）・Mock GHEC（`mock-ghe-data`、JSON ファイル永続化）はいずれも Docker 名前付きボリュームで永続化されるため、`docker compose down` → `docker compose up` でもデータは保持される（完全初期化時は `docker compose down -v` を使用）。
- RustFS は非 root ユーザー（UID/GID `10001`）で動作するため、ホストバインドマウントを使う場合は権限設定に注意が必要（現状は Docker 名前付きボリューム `rustfs-data` を採用して回避）。
