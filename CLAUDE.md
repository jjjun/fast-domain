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
- config_hook: `docs/guides/config_hook.md`
- 新機能: `docs/guides/feature/feature_declaration_guide.md`
- 他 package / project への提案: issuekit のクロスプロジェクト提案 (`issuekit propose` で対象プロジェクトの API 提案受信箱へ。手順は `issuekit protocol`)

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
- テスト種別は `docs/guides/testing/README.md` に従って選ぶ
- assets では serializer / service / API の責務分離を前提にテストを置く
- issue は issuekit API (`project = "fast-domain"`) で管理。起票は `issuekit author` (id はサーバ採番)、手順の正本は `issuekit protocol`
- 文字化けした文章をそのまま追記・再利用しない。必要なら UTF-8 の日本語文書として再作成する

## 注意事項

- Codex 向けの作業ルールは `AGENTS.md`
- Copilot 向けの作業ルールは `.github/copilot-instructions.md`

---

**最終更新:** 2026-07-04

## Handoff protocol

This repo uses the issuekit multi-agent handoff. For the current steps, run
`issuekit protocol --agent <agent>` (e.g. `codex`, `claude`, or `kimi`) or
`issuekit protocol --role <role>` (e.g. `implementer` or `reviewer`), or read the
issuekit MCP server instructions / `get_protocol` tool.

Do not copy the steps here; issuekit is the source of truth. Launch your agent from the repo root so the MCP server resolves the repo configuration
(the `project` key and API settings).
