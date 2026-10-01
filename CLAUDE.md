# Claude Code Instructions for fast-domain

## 基本方針

このリポジトリの実装事実は `docs/guides/` を基準に判断してください。
設定名、feature 構成、読み順、推奨運用は、まず
`docs/guides/README.md` を参照します。

このファイルは Claude Code 向けの補助指示です。長い仕様説明はここに重複せず、
guide への入口と Claude 向けの進め方だけを示します。

## 最初に参照する資料

- 全体: `docs/guides/README.md`
- テスト: `docs/guides/testing/README.md`
- assets: `docs/guides/assets/README.md`, `docs/guides/testing/assets_testing.md`
- auth: `docs/guides/auth/README.md`
- invoke: `docs/guides/invoke/README.md`
- info: `docs/guides/info/README.md`
- files: `docs/guides/files/README.md`
- ai (MCP): `docs/guides/ai/README.md`
- config_hook: `docs/guides/config_hook.md`
- 新機能: `docs/guides/feature/feature_declaration_guide.md`
- CRUD デコレータ: `docs/guides/decorators/README.md`
- repom bridge: `docs/guides/repom/README.md`
  (`BaseModelAuto` / `FilterParams.as_query_depends` /
  `build_order_by_query_depends` は `submod/repom` ではなく `fast_domain.repom` にある)
- migrations: `docs/guides/migrations.md` (model や alembic revision を変更するとき)
- egress: `docs/guides/egress.md` (outbound HTTP やネットワークを使う subprocess 呼び出しを追加するとき)
- errorlog: `docs/guides/errorlog.md`
- installation: `docs/guides/installation.md` (下流プロジェクト向けの extra 別インストール手順。contributor のセットアップには使わない)
- 他 package / project への提案: issuekit のクロスプロジェクト提案 (`issuekit propose` で対象プロジェクトの API 提案受信箱へ。手順は `issuekit protocol`)

## 検証コマンド

contributor のセットアップは `uv sync --all-extras --dev` を使います。素の
`uv sync` や `uv sync --extra <name>` は指定しなかった extra をすべてアンインストール
し、テストが import エラーで失敗します。extra 別のインストール手順は下流プロジェクト
向けの `docs/guides/installation.md` にだけ置きます。

```bash
uv sync --all-extras --dev
uv run ruff check src tests --no-cache
uv run pytest
```

作業完了の前に lint とテストを実行します (CI と同じ)。runtime E2E は次の節の
条件で追加します。

## Runtime E2E

assets / YouTube / asset purge / video verification / ffprobe / yt-dlp 周辺を
変更した場合は、関連 guide を読んだうえで該当する runtime E2E も実行対象に含めます。

```bash
uv run e2e video --cases all
uv run e2e youtube
uv run e2e all
```

runtime E2E を実行できない場合は、環境上の理由と未検証リスクを最終報告に明記します。

## Claude Code 向けルール

- `config.py` だけで最終設定を判断しない
- guide とコードが食い違う場合は、現行コードを確認してから提案する
- 既存パターンに沿った小さな修正を優先する
- **`submod/` 配下 (現状 `submod/repom`) は直接編集しない**。submodule は別リポジトリ・
  別 issuekit プロジェクトであり、in-place 編集は禁止。変更が必要なら手を止め、対象
  プロジェクトへ `issuekit propose --to <project>` で提案する (例: repom は `--to repom`)。
  fast-domain 側は提案が land 後に submodule ポインタ更新で取り込む
- `submod/repom` のポインタを更新したら `uv lock` を実行し、`uv.lock` をポインタと一緒にコミットする
- テスト種別は `docs/guides/testing/README.md` に従って選ぶ
- assets では serializer / service / API の責務分離を前提にテストを置く
- router / task / model の自動登録は feature declaration ベースで解決される。
  追加機能の判断は `config.router_paths` / `config.tasks.task_packages` /
  `config.model_locations` の生値だけで行わず、`get_router_paths()` /
  `get_task_packages()` / `get_arq_task_packages()` / `get_model_locations()` の
  解決結果を確認する
- `config.router_paths` に `config.allowed_package_prefixes` (既定 `{"fast_domain."}`)
  の範囲外の package を設定しない。discover_routers が例外を送出し、`load_routers`
  は warning を出すだけなので、組み込みを含む**全ての router** が登録されなくなる。
  config_hook で package prefix を `config.allowed_package_prefixes` に追加する
- issue は issuekit API (`project = "fast-domain"`) で管理。起票は `issuekit author` (id はサーバ採番)、手順の正本は `issuekit protocol`
- issue 本文は英語 ASCII。ファイルは UTF-8 (BOM なし) / LF (pre-commit `issuekit check-encoding`)
- `fast-domain` だけでは完結しない論点は
  `issuekit propose --to <project>` で対象プロジェクトへ提案する
- 文字化けした文章をそのまま追記・再利用しない。必要なら UTF-8 の日本語文書として再作成する

## 注意事項

- Codex 向けの作業ルールは `AGENTS.md`
- Copilot 向けの作業ルールは `.github/copilot-instructions.md`

---

**最終更新:** 2026-09-29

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
