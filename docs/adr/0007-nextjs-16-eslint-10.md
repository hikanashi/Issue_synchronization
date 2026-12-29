# ADR-0007: Next.js 16 と ESLint 10 の採用

- **ステータス**: Accepted
- **決定日**: 2026-12-29

## コンテキスト

[Issue #23](https://github.com/hikanashi/Issue_synchronization/issues/23) では、Next.js 15.5.31 が依存する PostCSS 8.4.31 に対して `npm audit` が報告した脆弱性への対応を検討した。アプリケーションから脆弱性に到達できるかは未確認だった。

Next.js 16 では `next lint` が削除されたため、Next.js の更新とあわせて lint の実行方法を変更する必要がある。ESLint 9 はサポートを終了している。

## 決定内容

- Next.js 16.5.3 と ESLint 10 を採用する。
- `eslint-config-next/core-web-vitals` と `eslint-config-next/typescript` を使用し、`npm run lint` で ESLint を直接実行する。
- Node.js の対応範囲を `^22.18.0 || >=24.0.0` とする。ESLint 10 自体の要件より厳しいが、今回解決した依存関係には Node.js 22.18.0 以上を要求するパッケージが含まれる。
- 既存コードの `react-hooks/set-state-in-effect` は、動作を変える修正を別途検討するため、エラーではなく警告とする。

## 検討した代替案

| 代替案 | 判断理由 |
| :--- | :--- |
| PostCSS のみを override | Next.js 本体が要求する依存関係を変更する必要がある。Next.js の更新による修正を選んだ。 |
| ESLint 9 を継続 | Next.js のプラグインが宣言する peer dependency の範囲には収まるが、ESLint 9 はサポートを終了している。 |
| ESLint 10 対応の代替プラグイン | React、アクセシビリティ、import のプラグインを置き換えられるが、Next.js 推奨設定の再構成とルールごとの比較が必要になる。まず推奨設定を維持する。 |
| `@eslint/compat` で既存プラグインを補う | ルールの API 互換性を補う手段だが、peer dependency の宣言は変更しない。現行の lint は実行できるため採用しない。 |

## 影響・結果

- Next.js 16.5.3 の依存する PostCSS は 8.5.23 となり、クリーンインストール後の `npm audit` は 0 件だった。
- Node.js 22.24.0 でビルドと型チェック、静的出力、lint を確認した。開発モードの認証とモック API を使い、更新前後の主要な画面操作を比較した。実際の Cognito 連携は確認していない。
- lint はエラー 0 件、警告 8 件だった。6 件は `react-hooks/set-state-in-effect`、2 件は Cognito Hosted UI への遷移に使う `window.location.assign` に関する警告である。アプリケーションの動作を確認したうえで、コードの変更または警告の扱いを個別に検討する。
- `eslint-plugin-import`、`eslint-plugin-jsx-a11y`、`eslint-plugin-react` は、ESLint 10 を peer dependency の対応範囲に含めていない。通常の `npm ci` は警告付きで成功したが、`strict-peer-deps` 有効時は失敗した。プラグインの対応状況を確認し、対応後に再検証する。
- Node.js 20 と 22.18.0 より前の Node.js 22 は対応対象外となる。開発とビルドで使用する Node.js は [ADR-0008](./0008-containerized-tooling.md) に従いコンテナで提供する。Node.js の要件は依存関係を更新するときに再確認する。

## 参考資料

- [Next.js の ESLint 設定](https://nextjs.org/docs/app/api-reference/config/eslint)
- [ESLint compatibility utilities](https://github.com/eslint/rewrite/blob/main/packages/compat/README.md)
