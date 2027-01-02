---
name: apple-hig
description: >-
  frontend/ の画面・コンポーネント・配色・文字・文言・操作状態を設計、実装、修正、レビューする際に使用するスキル。
  Apple Human Interface Guidelines（HIG）のうち Web ポータルに適用する基準、適用しない基準、デザイントークンの使い方、
  検証手順を提供する。デザインの見直し、UI の追加、アクセシビリティやダークモード、スマートフォン表示の確認を
  依頼された場合にも使用する。
---

# Apple HIG に沿ったポータル画面の設計基準

出典は [Apple Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines/)（2027-01-02 に確認）。この文書は要約であり、判断に迷うときは各節のリンク先を読む。

HIG はネイティブアプリ向けの文書である。数値の単位 pt は CSS の px に読み替える。「ポータルの規則」と書いた箇所は HIG の記述ではなく、このリポジトリで決めた適用方法を表す。

## 1. 判断の優先順位

[Design principles](https://developer.apple.com/design/human-interface-guidelines/design-principles) に基づき、次の順に確認する。

1. 利用者がその画面で最もしたいことが、最初に目に入り、すぐ操作できるか。
2. 同じ意味の要素が、全画面で同じ見た目と動作になっているか。
3. 失敗や誤操作から、入力内容を失わずに戻れるか。
4. なくても目的を達成できる要素や、重複した操作が残っていないか。

## 2. 必ず守る基準

### 色（[Color](https://developer.apple.com/design/human-interface-guidelines/color)、[Dark Mode](https://developer.apple.com/design/human-interface-guidelines/dark-mode)）

- 色は用途の名前が付いたトークンで指定する。定義は [globals.css](../../../frontend/src/app/globals.css) にあり、ライト、ダーク、コントラスト増加の 3 つの設定に対応する。
- `bg-white` や `text-slate-500` のような固定色のクラスを使わない。
- 一つの色に複数の意味を持たせない。`accent` は操作できる要素、`danger` はエラーと削除に限る。
- 色だけで情報を伝えない。状態はアイコンか文言を併記する。
- 外観は端末の設定に従う。ポータル独自のダークモード切り替えは設けない。

| トークン | 用途 |
| :--- | :--- |
| `canvas` / `surface` / `inset` | 画面の背景 / カード / カード内の区画 |
| `label` / `label-secondary` | 本文と見出し / 補足情報 |
| `separator` / `control-border` | 区切り線 / 入力欄の枠 |
| `accent` / `accent-fill` | リンクと選択状態の文字 / 主ボタンの背景 |
| `danger` | エラー、削除 |
| `status-*` | 対応状況。`StatusBadge` だけで使う |

### 文字（[Typography](https://developer.apple.com/design/human-interface-guidelines/typography)）

- `text-title`、`text-headline`、`text-body`、`text-subhead`、`text-footnote`、`text-caption` を使う。`text-xs` や `text-[11px]` は使わない。
- HIG の最小サイズは iOS で 11pt である。ポータルの規則では 12px を下限とし、本文は 16px 以上にする。
- 文字サイズは `rem` で定義し、200% に拡大しても内容と操作が欠けないようにする。
- 太さは Regular 以上を使い、階層はサイズ、太さ、`label-secondary` で表す。
- フォントは端末のシステムフォントを使う。San Francisco のフォントファイルは同梱、配信しない。

### 操作領域とコントラスト（[Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility)）

| 対象 | 基準 |
| :--- | :--- |
| タッチ操作 | 44×44 以上。HIG の iOS の既定値（最小値は 28×28） |
| マウス操作 | 36×36 以上。ポータルの規則（HIG の macOS の既定値は 28×28、最小値は 20×20） |
| 17pt までの文字 | コントラスト比 4.5:1 以上 |
| 18pt 以上の文字、太字 | コントラスト比 3:1 以上 |

- 文章中のリンクは、操作領域の基準から除く。
- キーボードだけで全機能を操作でき、フォーカス位置が見えるようにする。
- アイコンだけのボタンには `aria-label` を付ける。装飾のアイコンは読み上げから除く。
- ドラッグ操作には、ボタンなどの代わりの手段を用意する。
- 動きは状態の変化を伝えるときだけ使い、「視差効果を減らす」の設定に従う（[Motion](https://developer.apple.com/design/human-interface-guidelines/motion)）。

## 3. 画面の構成

### レイアウト（[Layout](https://developer.apple.com/design/human-interface-guidelines/layout)、[Toolbars](https://developer.apple.com/design/human-interface-guidelines/toolbars)）

- 重要な内容を上と先頭側に置く。関連する項目は余白、カード、区切り線でまとめる。
- 各画面に、内容を表す短い見出し（`h1`）を一つ置く。
- 幅が狭いときは並べ方を変える。機能は減らさない。
- HIG は Liquid Glass を内容の領域に使わないよう求めている（[Materials](https://developer.apple.com/design/human-interface-guidelines/materials)）。ポータルの規則では、ほかの半透明の素材も含めてヘッダーだけに使う。

### ボタン（[Buttons](https://developer.apple.com/design/human-interface-guidelines/buttons)）

- 塗りつぶしの `btn-primary` は、その画面で最も選ばれる操作に使う。並んだボタンの優先度は、大きさではなくスタイルで区別する。
- ラベルは動詞を含め、押した結果がわかる言葉にする。
- 押した状態と無効の状態を用意する。すぐに終わらない処理では、ボタン内に進行表示を出す。
- 削除などの操作を `btn-primary` にしない。

### 一覧と絞り込み（[Lists and tables](https://developer.apple.com/design/human-interface-guidelines/lists-and-tables)、[Search fields](https://developer.apple.com/design/human-interface-guidelines/search-fields)）

- 行では件名を最も目立たせ、補足は短くする。詳細へ移動する行は末尾に矢印を付ける。
- 検索欄は対象の一覧の上に置き、入力に合わせて結果を更新する。
- 同じ条件を変える操作を 2 か所に置かない。選択肢が多いときはプルダウンにする（[Pop-up buttons](https://developer.apple.com/design/human-interface-guidelines/pop-up-buttons)）。

### 入力（[Entering data](https://developer.apple.com/design/human-interface-guidelines/entering-data)、[Text fields](https://developer.apple.com/design/human-interface-guidelines/text-fields)）

- 常に見えるラベルを付ける。プレースホルダーは入力例に使い、ラベルの代わりにしない。
- 自由入力より選択肢を優先する。必須項目は入力前にわかるようにする。
- 画面内の切り替えや送信の失敗で、入力した内容を消さない。

## 4. 状態と文言

| 状態 | 表示（[Loading](https://developer.apple.com/design/human-interface-guidelines/loading)、[Feedback](https://developer.apple.com/design/human-interface-guidelines/feedback)、[Writing](https://developer.apple.com/design/human-interface-guidelines/writing)） |
| :--- | :--- |
| 初回の読み込み | すぐに進行表示を出す |
| 再読み込み | 表示済みの内容を残したまま更新する |
| 空 | 理由と、次にできる操作を示す |
| エラー | 問題の近くに表示し、対処方法か再試行の操作を付ける。空の状態と同時に出さない |
| 完了 | 操作した場所の近くで結果を伝える。確認だけのためにダイアログを出さない（[Alerts](https://developer.apple.com/design/human-interface-guidelines/alerts)） |

- 利用者が知っている言葉を使う。Cognito、Webhook、GitHub などの内部用語を画面に出さない。
- 同じ対象は全画面で同じ名前にする。
- 日時は [format.ts](../../../frontend/src/lib/format.ts) で利用者のタイムゾーンと日本語の形式に変換する。

## 5. Web ポータルに適用しないもの

- **Liquid Glass の再現**: OS の標準部品が提供する素材である。CSS で模倣せず、ヘッダーの半透明な背景だけを使う。
- **SF Symbols**: Apple のライセンスを確認せずに Web で配信しない。アイコンは [Icon.tsx](../../../frontend/src/components/Icon.tsx) に追加する。絵文字と記号を代わりに使わない。
- **OS 固有の部品**: Dynamic Island、ウィジェット、触覚、タブバーなどは再現しない。日付、選択、ファイルの入力はブラウザ標準の部品を使う。

## 6. 検証手順

1. 検査スクリプトを実行する。固定色、規定外の文字サイズ、絵文字、トークンのコントラスト比を検査する。画面上の重なりや、要素を重ねた部分のコントラスト比は検査しない。

   ```bash
   node .github/skills/apple-hig/scripts/check_ui_rules.mjs
   ```

2. `frontend/` で `npm run lint` と `npm run build` を実行する。
3. 変更した画面を、幅 390px と 1280px、ライトとダークの組み合わせで表示する。文字の重なり、横スクロール、操作領域の大きさを確認する。
4. 読み込み中、空、エラー、送信中、長い件名、長いファイル名の表示を確認する。
5. Tab キーだけで操作し、順序とフォーカスの表示を確認する。

レビューでは、違反を「画面と箇所」「反している基準」「利用者への影響」「修正案」の順に報告する。
