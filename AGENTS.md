# AI Agent Instructions for fast-domain

## 基本方針

このリポジトリの実装事実は `docs/guides/` を基準に判断してください。
feature 構成、設定名、読み順、推奨運用は、まず
`docs/guides/README.md` を参照します。

`AGENTS.md` はすべての AI エージェントに共通する作業ルールを定めます。`CLAUDE.md` は
`@AGENTS.md` でこのファイルを読み込み、`.github/copilot-instructions.md` はここを参照します。
実装事実の長い説明はここに重複記載せず、guide への入口だけを示します。

## 最初に確認する資料

### 全体の入口

- `docs/guides/README.md`

### セキュリティレビューを行うとき

- `SECURITY.md`
- `docs/guides/security/security_review_checklist.md`

対象に応じた既存 guide、実装、テストを確認します。設定 check、依存監査、テスト結果は
ソースコードのセキュリティレビューを代替しません。レビュー結果、脆弱性の詳細、
再現手順は issuekit に記録し、未修正の詳細をリポジトリ文書に残しません。

### テストを書くとき

必ず最初に:

- `docs/guides/testing/README.md`

必要に応じて:

- `docs/guides/testing/basic_testing.md`
- `docs/guides/testing/async_testing.md`
- `docs/guides/testing/assets_testing.md`

### 設定処理・`config_hook` を触るとき

必ず最初に:

- `docs/guides/config_hook.md`
- `basekit.config_hook`

`submod/repom` の config hook guide は repom 固有の補助資料です。fast-domain の
config hook 判断では、fast-domain guide と basekit 実装を基準にします。

### 新機能を追加するとき

必ず最初に:

- `docs/guides/feature/feature_declaration_guide.md`

### CRUD デコレータを使うとき

必ず最初に:

- `docs/guides/decorators/README.md`

### assets を触るとき

必ず最初に:

- `docs/guides/assets/README.md`
- `docs/guides/testing/assets_testing.md`

assets / YouTube / asset purge / video verification / ffprobe / yt-dlp 周辺を
変更した場合は、該当する runtime E2E も実行対象に含めます。

```bash
uv run e2e video --cases all
uv run e2e youtube
uv run e2e all
```

runtime E2E を実行できない場合は、環境上の理由と未検証リスクを最終報告に明記します。

### auth / invoke / info / files を触るとき

- `docs/guides/auth/README.md`
- `docs/guides/invoke/README.md`
- `docs/guides/info/README.md`
- `docs/guides/files/README.md`

### ai (MCP) を触るとき

- `docs/guides/ai/README.md`

### repom bridge を触るとき

`BaseModelAuto` / `FilterParams.as_query_depends` /
`build_order_by_query_depends` は `submod/repom` ではなく `fast_domain.repom` に
あります。`submod/` は参照専用なので、これらを探すときは最初にこの guide を読みます。

- `docs/guides/repom/README.md`

### model や alembic revision を変更するとき

- `docs/guides/migrations.md`

### outbound HTTP やネットワークを使う subprocess 呼び出しを追加するとき

- `docs/guides/egress.md`

### error log を触るとき

- `docs/guides/errorlog.md`

### extra 別のインストール手順を確認するとき

下流プロジェクト向けの手順です。contributor のセットアップには使いません
(次節「検証コマンド」を参照)。

- `docs/guides/installation.md`

### 他 package / project への修正提案を書くとき

issuekit のクロスプロジェクト提案を使う (`issuekit propose` で対象プロジェクトの
API 提案受信箱に送る)。手順は `issuekit protocol` を参照。

## 検証コマンド

contributor のセットアップは `uv sync --all-extras --dev` を使います。素の
`uv sync` や `uv sync --extra <name>` は指定しなかった extra をすべてアンインストール
し、テストが import エラーで失敗します。extra 別のインストール手順は下流プロジェクト
向けの `docs/guides/installation.md` にだけ置きます。

```bash
uv sync --all-extras --dev
uv lock --check
uv run ruff check src tests --no-cache
uv run pytest
```

作業完了の前に lint とテストを実行します (CI と同じ)。runtime E2E は
「assets を触るとき」の条件で追加します。

## AI エージェント共通の作業ルール

### 1. ドキュメントファースト

- 関連 guide を読まずに仕様判断しない
- `config.py` だけで最終設定を判断しない
- 旧設定名や過去互換の記述があれば、現行実装と照合してから採用する

### 2. テストファースト

- 変更に対応するテストを先に設計する
- Unit Test と Integration Test のどちらを使うかを `docs/guides/testing/README.md` 基準で決める
- assets 変更時は `docs/guides/testing/assets_testing.md` も参照する
- assets の大きな変更時は `docs/guides/testing/assets_testing.md#large-assets-change-verification` の runtime E2E チェックも実行対象に含める
- runtime E2E を実行できない場合は、環境上の理由と未検証リスクを最終報告に明記する

### 3. feature declaration 前提で考える

- router / task / model の自動登録は feature declaration ベースで解決される
- 追加機能の判断は `config.router_paths` / `config.tasks.task_packages` / `config.model_locations` の生値だけで行わない
- `get_router_paths()` / `get_task_packages()` / `get_arq_task_packages()` / `get_model_locations()` の解決結果を意識する
- `config.router_paths` に `config.allowed_package_prefixes` (既定 `{"fast_domain."}`) の範囲外の package を設定しない。範囲外の package は discovery の失敗として扱われ、`config.discovery_strict` が True なら `DiscoveryStrictError` で起動が失敗し、False なら ERROR ログを出してその package の router だけが登録されない。config_hook で package prefix を `config.allowed_package_prefixes` に追加する

### 4. issue 運用

issue は issuekit API (`project = "fast-domain"`) で一元管理する。ローカルの
`docs/issues/{active,completed,indexes}` は廃止済み。手順・コマンドの正本は
`issuekit protocol --role <role>` (または MCP `get_protocol`)。

- 状態確認: `issuekit info` / `issuekit queue`
- 起票 (送る): `issuekit author --title "..." --body-file FILE --priority <high|medium|low> --agent <name>` (id はサーバ採番 `fast-domain#<id>`)
- ライフサイクル: author -> claim (`claim_next_task` / `issuekit implement`) -> `submit_for_review` -> `approve` / `request_changes`
- issue 本文は英語 ASCII。ファイルは UTF-8 (BOM なし) / LF (pre-commit `issuekit check-encoding`)。

### 5. proposal 運用

- `fast-domain` だけでは完結しない論点は issuekit のクロスプロジェクト提案
  (`issuekit propose`) で対象プロジェクトの API 提案受信箱に送る
- 手順とフォーマットは `issuekit protocol` を参照する
- 受け取った提案は `issuekit incoming` で確認し、採用するなら `issuekit adopt <id>` で
  API の issue にする

### 6. submodule (`submod/`) は直接編集しない

**禁止:** `submod/` 配下 (現状 `submod/repom`) のファイルを直接編集・追加・削除しない。
submodule は別リポジトリ・別 issuekit プロジェクトであり、in-place 編集は
detached HEAD 上の未管理変更となりトラブルの元になる。

- submodule 側の変更が必要と判明したら、そこで手を止める。fast-domain 内では実装しない
- 対象プロジェクトへ `issuekit propose --to <project>` でクロスプロジェクト提案を送る
  (例: repom の DB / config 変更は `--to repom`)
- fast-domain 側の作業は、提案が対象プロジェクトで land した後に submodule ポインタを
  更新して取り込むところまで
- `submod/repom` のポインタを更新したら `uv lock` を実行し、`uv.lock` をポインタと一緒にコミットする
- pin commit の前に、checkout の `CONFIG_HOOK` を設定した状態で
  `uv run python -c "import repom"` と `uv run pytest` が通ることを確認する
  (`uv lock` だけでは repom 側の import 循環を検出できない)
- `submod/repom` の guide/コードは参照専用。fast-domain の判断は fast-domain guide と
  basekit 実装を基準にする (セクション「設定処理・config_hook」も参照)

### 7. 文字化け対応

- 文字化けしたファイルを見つけた場合、壊れた文字列を温存して追記しない
- 必要なら UTF-8 で日本語の文書として再作成してよい

## 注意事項

- 実装事実は guide を優先する
- エージェント固有の補足がある場合は `CLAUDE.md` または `.github/copilot-instructions.md` に記載し、共通ルールはこのファイルに記載する

---

## Handoff protocol

This repo uses the issuekit multi-agent handoff. For the current steps, run
`issuekit protocol --agent <agent>` (e.g. `codex`, `claude`, or `kimi`) or
`issuekit protocol --role <role>` (e.g. `implementer` or `reviewer`), or read
the issuekit MCP server instructions / `get_protocol` tool.

Do not copy the steps here; issuekit is the source of truth. Launch your agent
from the repo root so the MCP server resolves the repo configuration.

If work originates in another project but belongs here, use the cross-project
proposal flow from the origin project. Do not create a local issue here unless
the protocol says the work is local to this repo.
