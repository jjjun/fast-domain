# Runtime Info Guide

`GET /info/fds` provides process fd and socket diagnostics for production
incidents.

`fast_domain.info` は runtime 情報を確認するための feature です。主な入口は `GET /info` API と `fast-domain-info` CLI です。

## 実装の入口

- config: `src/fast_domain/info/config.py`
- API: `src/fast_domain/info/api/routes.py`
- service: `src/fast_domain/info/service.py` (収集全体の取りまとめと `RuntimeInfo` 組み立て)
- collectors: `src/fast_domain/info/collectors.py` (assets filesystem / TaskLog 件数 / DB 情報)
- runtime tools: `src/fast_domain/info/runtime_tools.py` (`yt-dlp` / Node / `yt-dlp-ejs` / `ffmpeg` / `ffprobe` の probe 結果を `RuntimeToolInfo` に変換し、cache と `youtube_download` の集計を行う adapter。解決と version 判定そのものは `src/fast_domain/ytdlp/probe.py`、[yt-dlp Execution Layer](../ytdlp/README.md) 参照)
- file descriptors: `src/fast_domain/info/file_descriptors.py` (`GET /info/fds` の fd / socket 集計)
- cache: `src/fast_domain/info/cache.py` (全体レスポンス cache と個別 cache の TTL)
- models: `src/fast_domain/info/models.py` (内部 dataclass)
- schemas: `src/fast_domain/info/schemas.py` (API レスポンススキーマ)
- CLI: `src/fast_domain/info/cli.py`
- tasks: `src/fast_domain/info/tasks/`

## feature の有効化

`info` は feature declaration ベースで有効化されます。`config.info.enable` の既定値は
`auth` extra が利用可能な場合に `True`、利用できない場合に `False` です。`/info` と
`/info/fds` は admin 専用 endpoint で、`auth` extra を必要とします。auth extra がない環境で
`config.info.enable = True` にすると、起動時に `pip install fast-domain[auth]` を示すエラーになります。
有効化後に無効にする場合は `config.info.enable = False` を設定します。

auth extra が入っていても、`config.auth.enable` の既定値は `False` です。そのため、auth extra が
入っている環境で、config hook が `config.auth.enable = True` も `config.info.enable = False` も
設定しないと、アプリは起動しません。`config.info.enable` が真で `config.auth.enable` が偽になり、
`create_app()` が呼ぶ `config.validate_http_security()` が `RuntimeError` を送出します。
ほかの設定が既定のままなら、例外の文は次のとおりです。

```text
Authentication must be enabled for runtime information. Set config.auth.enable = True and configure JWT secret material and an authentication transport.
```

`info` を使うときは、`config.auth.enable = True` と、JWT の鍵、認証の transport を設定します
（[Auth Guide](../auth/README.md) 参照）。使わないときは `config.info.enable = False` を設定します。

`config.info.enable = True` と `config.info.router_path` により、router discovery で `/info` が登録されます。設定判断は `config.py` の生値だけでなく、`config_hook` を通した最終設定で行ってください。

## API

### `GET /info`

admin 専用 endpoint です。

期待する認可:

- 未認証: `401`
- 認証済み user: `403`
- 認証済み admin: `200`

主なレスポンス項目:

- `app`
  - `root_path`
  - `data_path`
  - `tasks_enabled`
  - `assets_enabled`
  - `auth_enabled`
  - `arq_enabled`
  - `task_log_count`
- `database`
  - `backend`
  - `target`
  - `size_bytes`
  - `size_text`
  - `status`
  - `error`
- `assets`
  - `enabled`
  - `upload_root`
  - `filesystem_size_bytes`
  - `filesystem_size_text`
  - `filesystem_file_count`
  - `filesystem_cache_refresh_at`
  - `youtube_download`
    - `enabled`
    - `status`
    - `tools`
      - `error`
  - `status`
  - `error`

`database.error`, `assets.error`, and `youtube_download.tools[].error` are
diagnostic fields. Exception-backed values contain the exception class name;
subprocess failures may contain the first stderr line after credential and
absolute-path redaction. These fields do not return raw driver messages, SQL,
or filesystem paths.

`assets.filesystem_cache_refresh_at` は assets upload root の filesystem 集計 cache が次に更新される予定時刻です。UTC の ISO 8601 文字列で返ります。

`response_cache_refresh_at` は `/info` 全体レスポンス cache が次に更新される予定時刻です。UTC の ISO 8601 文字列で返ります。

`GET /info` 自体にも process-local の全体レスポンス cache があります。同一 query 条件の呼び出しでは、1 時間の TTL の間は service 全体の再計算を行わず、前回の `RuntimeInfo` をそのまま返します。

### query parameter

- `include_assets_fs`
  - 既定値は `true`
  - `false` のときは assets upload root の filesystem 走査を行いません
  - `false` のとき `filesystem_*` は `0`、`filesystem_cache_refresh_at` は `null` です
- `include_database_size`
  - 既定値は `false`
  - `true` のときだけ PostgreSQL の `pg_database_size(current_database())` を実行します

### 全体レスポンス cache

- cache key には少なくとも `include_assets_fs` と `include_database_size` を含みます
- 同一 query 条件では process-local cache を共有します
- query 条件が異なる場合は別 cache として扱います
- `response_cache_refresh_at` は `/info` 全体 cache の次回更新予定時刻です
- 既存の個別 cache
  - `task_log_count`
  - `assets filesystem`
  - YouTube tool probe
  - PO Token provider probe
  は維持されています
- そのため現状は「全体レスポンス cache の上に、重い項目の個別 cache がある」構成です

個別 cache の TTL (`src/fast_domain/info/cache.py`):

| cache | TTL |
|---|---|
| `/info` 全体レスポンス | 1 時間 |
| assets filesystem 集計 | 12 時間 |
| `task_log_count` | 12 時間 |
| YouTube tool probe | 5 分 |
| PO Token provider probe | 5 分 |

### `GET /info/fds`

Admin-only endpoint for process descriptor diagnostics.

Expected auth:

- unauthenticated: `401`
- authenticated user: `403`
- authenticated admin: `200`

Main response fields:

- `pid`
- `open_fd_count`
- `open_handle_count`
- `fd_limit_soft`
- `fd_limit_hard`
- `fd_usage_ratio`
- `connection_count`
- `connections_by_status`
- `connections_by_protocol`
- `connections_by_local_port`
- `status`
- `error`

`error` contains diagnostic labels and exception class names only; it does not
include raw process exception text or filesystem paths.

Use this endpoint during socket/fd pressure incidents to distinguish
`ESTABLISHED`, `TIME_WAIT`, `LISTEN`, and other connection states for the
current worker process. The endpoint groups by local port but does not return
remote client addresses.

## CLI

```bash
uv run fast-domain-info
uv run fast-domain-info --json
```

`fast-domain-info --json` emits the same runtime information model as `GET /info`.

Invoke task:

```bash
uv run invoke fast-domain.info
```

CLI は同期版の runtime 情報収集を使います。CLI 表示は API と同じデータ源を使いますが、表示整形は CLI 側で行います。
YouTube download 機能に必要な `yt-dlp` / Node / `yt-dlp-ejs` / `ffmpeg` / `ffprobe` は CLI の
`[YouTube Downloads]` に表示されます。各 tool は設定された binary 名、
解決された実行パス、version check の実行結果、`ok` / `missing` /
`unavailable` などの状態（後述の `below_minimum_version` / `unknown_version` /
`version_mismatch` を含む）を持ちます。`config.assets.youtube_download_enabled=True`
で、かつ全 tool が `ok` のとき `youtube_download.status` は `ok` です。
`ok` 以外の tool が 1 つでもあれば `youtube_download.status` は `unavailable` です。Node is supported from 22.0.0; configure an explicit Node binary as
`node:/absolute/path/to/node`. Missing `yt-dlp-ejs` reports `missing` with the
package diagnostic.
`in_project_env` は解決された binary が実行中の interpreter の `sys.prefix` 配下に
あるかを示し、仮想環境外で実行している場合は `false` です。`version_age_days` は
`yt-dlp` の `YYYY.MM.DD` version から算出した日数だけを持ち、他の tool では `null`
です。90 日を超える `yt-dlp` には WARNING を表示します。CLI は tool の status が
`below_minimum_version` のときも、supported minimum 未満であることを示す WARNING を表示します。

`config.assets.youtube_download_po_token_provider_enabled=True` のときは、
`youtube_download.tools` に上記に加えて次の 2 つが含まれます。

- `bgutil-ytdlp-pot-provider`: yt-dlp が `bgutil:http` PO Token provider plugin を
  discover できるかと、その version
- `bgutil-ytdlp-pot-provider-server`: provider server の `/ping` health check と、その version

どちらも、discover できた version が `config.assets.youtube_download_po_token_provider_version`
と一致しないと `version_mismatch` になり、`youtube_download.status` は `unavailable` に
なります。plugin が discover できない場合や server に接続できない場合は `unavailable` です。

`version` preserves the raw first line from the version check. The
machine-readable `normalized_version` field preserves yt-dlp's canonical
`YYYY.MM.DD` version and normalizes parsed ffmpeg and ffprobe versions, or is
`null` when the output cannot be parsed.

`ffmpeg` と `ffprobe` には supported minimum（`fast_domain.ytdlp.probe` の
`FFMPEG_MINIMUM_VERSION`、現在は 6.1.1）があり、tool がその値未満の場合に
status が `below_minimum_version` になり、`youtube_download.status` は `unavailable` になります。
`unknown_version` は tool が解決・実行できたものの version string を parse できない場合の
status です。これは floor 未満とは異なり、たとえば `N-113306-g...` の git-build FFmpeg が
該当しますが、同様に `youtube_download.status` を `unavailable` にします。

The CLI also prints a `[File Descriptors]` section with the same process fd and
connection breakdown as `GET /info/fds`.

### `fast-domain.win-setup`

`info` が有効なとき、task package `fast_domain.info.tasks` は `fast-domain.info` のほかに、
Windows 向けの invoke task `fast-domain.win-setup` も登録します。この task は、実行した利用者の
PowerShell profile を書き換えます。

```bash
uv run invoke fast-domain.win-setup
uv run invoke fast-domain.win-setup --project-root <path> --profile-path <path>
```

- 同梱の `install-profile.ps1`（`fast_domain.scripts.powershell`）を、PowerShell で
  `-NoProfile -ExecutionPolicy Bypass` を付けて実行します。PowerShell は `pwsh`、`powershell.exe`、
  `powershell` の順に探します。
- インストーラーは、`# >>> fast-domain task helper >>>` の行と `# <<< fast-domain task helper <<<` の
  行で挟んだブロックを profile に書き込みます。ブロックの中身は、同梱の `fast-domain-profile.ps1` を
  読み込む 1 行です。同じ 2 行に挟まれたブロックがすでにあれば置き換え、なければ profile の末尾に
  追加します。profile のファイルやフォルダがなければ作ります。profile は、ファイル全体を UTF-8 で
  保存し直します。
- 読み込まれた `fast-domain-profile.ps1` は、project root に移動して `uv run invoke` を実行する
  `fast-domain` 関数と、その task 名の Tab 補完を定義します。Tab 補完は、project root で
  `uv run invoke --list` を実行して task 名を集め、`$env:TEMP` の下の cache ファイル
  （`fast-domain-invoke-tasks-<project root のフォルダ名>-<hash>.txt`）に保存します。cache ファイルが
  10 分より新しい間は、`uv run invoke --list` を実行し直しません。PSReadLine が使えるときは、Tab キーを
  `MenuComplete` に割り当てます。この割り当ては、`fast-domain` に限らず、その PowerShell の
  session の補完すべてに及びます。
- `--project-root` は `fast-domain` 関数が使う project root で、省略すると現在のフォルダです。
  `--profile-path` は書き換える profile で、省略すると PowerShell の `$PROFILE` です。
- Windows 以外では何も変更せず、対応していないことを表示して終わります。PowerShell が見つからないときと、
  インストーラーが 0 以外で終了したときは、`RuntimeError` になります。
- invoke API からは実行できません（`api_enabled` を指定していないため）。

## 運用メモ

- assets 情報は `config.assets.enable` と upload path 解決結果を元に返します
- YouTube download tool 情報は `config.assets.youtube_download_*` の runtime 設定を元に返します
- DB 情報は repom config の backend 設定を元に返します
- PostgreSQL サイズ取得は既定では無効です
- `/info` 全体レスポンス cache の TTL は 1 時間です（個別 cache の TTL は上記の表を参照）
- assets filesystem 集計は process-local cache を使うため、`filesystem_cache_refresh_at` は process 内 cache の更新予定を示します

## 関連テスト

- `tests/integration_tests/test_info_routes.py`
- `tests/integration_tests/test_info_auth_routes.py`
- `tests/unit_tests/test_fast_domain_info.py`

## 関連 guide

- [Config Hook Guide](../config_hook.md)
- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
- [Assets Guide](../assets/README.md)
