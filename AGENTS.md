# AI Agent Instructions for fast-domain

## 基本方針

このリポジトリの実装事実は `docs/guides/` を基準に判断します。
feature の構成、設定名、読む順番、推奨する運用は、まず `docs/guides/README.md` で確認します。

`AGENTS.md` は、すべての AI エージェントに共通する作業ルールを定める正本です。
`CLAUDE.md` は `@AGENTS.md` でこのファイルを読み込み、`.github/copilot-instructions.md` はこのファイルを参照します。
共通のルールはこのファイルに書き、この 2 つのファイルには写しません。
エージェント固有の補足があるときだけ、`CLAUDE.md` または `.github/copilot-instructions.md` に書きます。

実装事実の長い説明はこのファイルに重複して書かず、guide への入口だけを示します。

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

必ず最初に確認します。

- `docs/guides/testing/README.md`

必要に応じて確認します。

- `docs/guides/testing/basic_testing.md`
- `docs/guides/testing/async_testing.md`
- `docs/guides/testing/assets_testing.md`

### 設定処理や `config_hook` を触るとき

必ず最初に確認します。

- `docs/guides/config_hook.md`
- `basekit.config_hook`

`submod/repom` にも config hook の guide がありますが、repom 固有の補助資料として扱います。
何を基準に判断するかは、「6. submodule (`submod/`) は直接編集しない」を参照します。

### 新機能を追加するとき

必ず最初に確認します。

- `docs/guides/feature/feature_declaration_guide.md`

### CRUD デコレータを使うとき

必ず最初に確認します。

- `docs/guides/decorators/README.md`

### assets を触るとき

必ず最初に確認します。

- `docs/guides/assets/README.md`
- `docs/guides/testing/assets_testing.md`

変更した後に runtime E2E を実行する条件は、「セットアップと検証コマンド」の「runtime E2E」を参照します。

### yt-dlp 実行層 (`fast_domain.ytdlp`) を触るとき

- `docs/guides/ytdlp/README.md`

変更した後に runtime E2E を実行する条件は、「セットアップと検証コマンド」の「runtime E2E」を参照します。

### auth、invoke、info、files を触るとき

- `docs/guides/auth/README.md`
- `docs/guides/invoke/README.md`
- `docs/guides/info/README.md`
- `docs/guides/files/README.md`

### arq、Redis、worker を触るとき

- `docs/guides/arq/README.md`

### ai (MCP) を触るとき

- `docs/guides/ai/README.md`

### repom bridge を触るとき

`BaseModelAuto`、`FilterParams.as_query_depends`、`build_order_by_query_depends` は、
`submod/repom` ではなく `fast_domain.repom` にあります。
`submod/` の扱いは、「6. submodule (`submod/`) は直接編集しない」を参照します。
これらを探すときは、最初に次の guide を確認します。

- `docs/guides/repom/README.md`

### model や alembic revision を変更するとき

- `docs/guides/migrations.md`

### outbound HTTP や、ネットワークを使う subprocess 呼び出しを追加するとき

- `docs/guides/egress.md`

### error log を触るとき

- `docs/guides/errorlog.md`

### logging を触るとき、logger を追加するとき

- `docs/guides/logging_guide.md`

新しいコードで logger を取得するときは、`fast_domain.get_fast_domain_logger(__name__)` を使います。
その理由と、追加してはいけない import は、この guide にあります。

### 横断的な仕組みを触るとき

次の guide は、`docs/guides/README.md` の「横断的な仕組みを確認するとき」にまとめてあります。

- `docs/guides/sse.md` (SSE)
- `docs/guides/work_claims.md` (work claims)
- `docs/guides/exception_handlers.md` (exception handler)
- `docs/guides/lifecycle_hooks_guide.md` (lifecycle hook)
- `docs/guides/async_support_guide.md` (async 対応)
- `docs/guides/repository_pattern_guide.md` (repository pattern)

### 依存関係 (`pyproject.toml`、`uv.lock`) を変更するとき

- `docs/guides/dependency_audit.md`

basekit を更新する手順は、「セットアップと検証コマンド」の「basekit を更新するとき」を参照します。

### 本番向けの設定や security check (`fast_domain.security_check`) を触るとき

- `docs/guides/production.md`
- `docs/guides/security_check.md`

### extra 別のインストール手順を確認するとき

下流プロジェクト向けの手順です。contributor のセットアップには使いません
(「セットアップと検証コマンド」を参照)。

- `docs/guides/installation.md`

### 他の package やプロジェクトへ修正を提案するとき

「5. クロスプロジェクト提案の運用」を参照します。

## セットアップと検証コマンド

### clone や worktree を作った直後に実行するコマンド

```bash
git submodule update --init --recursive
[ -f .env ] || cp .env.example .env
uv sync --all-extras --dev
pre-commit install
```

- `git submodule update --init --recursive` は `submod/repom` を取得します。
  repom は `submod/repom` を参照する editable な path 依存なので、取得する前は `uv sync` と `uv run` が失敗します。
- 2 行目は、`.env` がまだないときだけ、`.env.example` を `.env` にコピーします。
  `.env.example` は `CONFIG_HOOK=fast_domain.config_hook:hook_config` を設定していて、これは CI が使う値と同じです。
- contributor のセットアップには `uv sync --all-extras --dev` を使います。
  素の `uv sync` や `uv sync --extra <name>` は、指定しなかった extra をすべてアンインストールするので、テストが import エラーで失敗します。
  extra 別のインストール手順は、下流プロジェクト向けの `docs/guides/installation.md` にだけ置きます。
- `pre-commit install` は clone ごとに 1 回実行します。
  実行すると、コミットのときに `.pre-commit-config.yaml` の hook が動きます。
  `issuekit check-encoding` は毎回動き、`uv lock --check` は `uv.lock`、`pyproject.toml`、`submod/repom` のどれかを含むコミットで動きます。
  `pre-commit` と `issuekit` はこのリポジトリの依存に含まれないので、PATH にあるものを使います。

### 作業を完了とする前に実行するコマンド

```bash
uv lock --check
uv run ruff check src tests tasks.py benchmarks --no-cache
uv run pytest
issuekit check-encoding
```

作業を完了とする前に、上の 4 つのコマンドを実行します。
`uv lock --check`、`uv run ruff check src tests tasks.py benchmarks --no-cache`、`uv run pytest` は、CI の Test job が実行するコマンドと同じです。
`issuekit check-encoding` は、git が追跡しているファイルの BOM、CRLF、文字化けを検査します。
次の「runtime E2E」の条件に当てはまるときは、runtime E2E も実行します。

### runtime E2E

assets、YouTube、asset purge、video verification、ffprobe、yt-dlp の周辺を変更した場合は、該当する runtime E2E も実行します。

```bash
uv run e2e video --cases all
uv run e2e youtube
uv run e2e all
```

どの変更でどの runtime E2E を実行するかと、実行前の準備は、
`docs/guides/testing/assets_testing.md#large-assets-change-verification` を参照します。

runtime E2E を実行できない場合は、環境上の理由と未検証のリスクを最終報告に明記します。

### CI がほかに実行する検査

- PostgreSQL integration job は、PostgreSQL が必要なテストを実行します。
  これらのテストは、`FAST_DOMAIN_TEST_POSTGRES_URL` を設定していない `uv run pytest` では skip されます。
  対象のファイルとローカルで実行する手順は、`docs/guides/testing/README.md` の「PostgreSQL-gated tests」を参照します。
- Installation smoke job と Minimal installation smoke job は、extra ごとのインストールと、extra を付けない最小のインストールを確認します。
  extra の一覧は `docs/guides/installation.md` にあります。
- Dependency audit workflow は、`pyproject.toml` または `uv.lock` が変わったときと、週に 1 回、依存監査を実行します。
  この 2 つのファイルを変更したときは、`docs/guides/dependency_audit.md` を参照します。

### Windows で `uv sync` を実行するときの注意

Windows では、`.venv` から起動したプロセスが動いている間に `uv sync` を実行すると、
そのプロセスが使っているファイルを入れ替えられずに失敗することがあります。
失敗すると、環境が途中まで更新された状態で残ることがあります。
該当するプロセスは、開発サーバ、pytest、開いているエージェントセッションの MCP サーバ (`uv run fast-domain-mcp`) などです。

- 失敗したときは、これらのプロセスが止まってから `uv sync --all-extras --dev` をやり直します。
- 素の `uv run` も実行前に環境を同期するので、環境が `uv.lock` と一致していないときは、同じ理由で失敗することがあります。
  環境がすでに `uv.lock` と一致しているときは、`uv run --no-sync <command>` で同期を省けます。

### basekit を更新するとき

basekit は git の `main` ブランチを参照していて、実際に使う commit は `uv.lock` が固定します。
新しい commit を取り込むときは、次のコマンドを実行します。

```bash
uv lock --upgrade-package basekit
uv sync --all-extras --dev
```

Windows PowerShell では、`scripts/update_basekit_rev.ps1` がこの 2 つのコマンドを続けて実行します。
`-DryRun` を付けると、実行するコマンドを表示するだけで、何も変更しません。
この更新で変わるファイルは `uv.lock` だけです。

## AI エージェント共通の作業ルール

### 1. ドキュメントファースト

- 関連する guide を読まずに仕様を判断しません。
- `config.py` だけを見て最終的な設定を判断しません。
- 古い設定名や、過去との互換のための記述を見つけたら、現行の実装と照合してから採用します。

### 2. テストファースト

- 変更に対応するテストを先に設計します。
- Unit Test と Integration Test のどちらを使うかは、`docs/guides/testing/README.md` を基準に決めます。
- assets を変更するときは、`docs/guides/testing/assets_testing.md` も参照します。
- runtime E2E を実行する条件は、「セットアップと検証コマンド」の「runtime E2E」を参照します。

### 3. feature declaration 前提で考える

- router、task、model の自動登録は、feature declaration をもとに解決されます。
- 追加機能について判断するときは、`config.router_paths`、`config.tasks.task_packages`、`config.model_locations` の生の値だけで判断しません。
  `get_router_paths()`、`get_task_packages()`、`get_arq_task_packages()`、`get_arq_definition_packages()`、`get_model_locations()` が返す解決結果を確認します。
- `config.router_paths` と `config.tasks.task_packages` に指定する package は、許可された prefix で始まっている必要があります。
  許可されていない prefix の package を指定するときは、config_hook で `config.allowed_package_prefixes` にその prefix を追加します。
  許可される prefix と、許可されていない package を指定したときの挙動は、
  `docs/guides/config_hook.md` の「router / task package の許可 prefix」と `docs/guides/feature/feature_declaration_guide.md` を参照します。

### 4. issue の運用

- issue は issuekit API で管理します。プロジェクト名は `fast-domain` です。
  issue の番号は API が割り当て、`fast-domain#<番号>` の形で参照します。
- issue の Markdown をこのリポジトリに置きません。以前使っていた `docs/issues/` は廃止済みです。
- 手順とコマンドはここに写しません。`issuekit protocol --role <role>` で確認します (末尾の「Handoff protocol」を参照)。
- issue の本文は英語で、ASCII 文字だけを使って書きます。
- ファイルは UTF-8 (BOM なし)、改行は LF にします。
  `issuekit check-encoding` と、同じ検査を行う pre-commit hook で確認します (「セットアップと検証コマンド」を参照)。
- 実装者 (implementer) がステージせずに残した変更を、レビュー担当者 (reviewer) がコミットします。
  この運用のため、`issuekit author-guard check` を実行する pre-commit hook は意図的に入れていません。
  そのため `issuekit setup check` は `.pre-commit-config.yaml` を `[BLOCKED]` と報告しますが、これは想定どおりです。
- `ISSUEKIT.md` は issuekit のプロジェクトプロファイルです。
  fast-domain が外部に公開する機能 (`ISSUEKIT.md` の「Public surface」) が変わったら、`ISSUEKIT.md` も更新します。

### 5. クロスプロジェクト提案の運用

- fast-domain だけでは完結しない論点や、他の package やプロジェクトに必要な修正は、issuekit のクロスプロジェクト提案として送ります。
  `issuekit propose --to <project>` が、対象プロジェクトの API の提案受信箱に提案を送ります。
- 手順と書式は `issuekit protocol --role <role>` で確認します。
- 受け取った提案は `issuekit incoming` で確認します。採用する場合は、`issuekit adopt <id>` で API の issue にします。

### 6. submodule (`submod/`) は直接編集しない

`submod/` 配下 (現在は `submod/repom`) のファイルを、直接編集、追加、削除してはいけません。
submodule は別のリポジトリで、issuekit でも別のプロジェクトです。
その場で編集すると、detached HEAD 上の管理されていない変更になり、トラブルの原因になります。

- `submod/repom` の guide とコードは参照専用です。fast-domain の判断は、fast-domain の guide と basekit の実装を基準にします。
- submodule 側の変更が必要だと分かったら、そこで手を止めます。fast-domain の中では実装しません。
- 必要な変更は、対象プロジェクトへのクロスプロジェクト提案として送ります (「5. クロスプロジェクト提案の運用」を参照)。
  たとえば repom の DB や config の変更は、`issuekit propose --to repom` で送ります。
- fast-domain 側の作業は、提案した変更が対象プロジェクトに入った後で、submodule のポインタを更新して取り込むところまでです。
- `submod/repom` のポインタを更新したら `uv lock` を実行し、`uv.lock` をポインタの更新と一緒にコミットします。
- ポインタの更新をコミットする前に、この checkout の `CONFIG_HOOK` を設定した状態で、
  `uv run python -c "import repom"` と `uv run pytest` が通ることを確認します。
  `uv lock` だけでは、repom 側の import 循環を検出できません。

### 7. 文字化け対応

- 文字化けしたファイルを見つけたら、壊れた文字列を残したまま追記しません。
- 必要なら、元の言語で、UTF-8 の文書として作り直してかまいません。

---

## Handoff protocol

This repo uses the issuekit multi-agent handoff. For the current steps, run
`issuekit protocol --role <role>` (e.g. `author`, `implementer`, `reviewer`,
`triage`, or `pm`), or read the issuekit MCP server instructions /
`get_protocol` tool. `issuekit protocol --agent <agent>` prints the configured
default role for that agent.

Do not copy the steps here; issuekit is the source of truth. Launch your agent
from the repo root so the MCP server resolves the repo configuration.

If work originates in another project but belongs here, use the cross-project
proposal flow from the origin project. Do not create a local issue here unless
the protocol says the work is local to this repo.
