# Issue: `*_e2e.py` runtime check の自動オーケストレーションと poetry コマンド整備

## ステータス

- **作成日**: 2026-04-30
- **状態**: active
- **優先度**: 中
- **複雑度**: 中
- **対象**:
  - `src/fast_domain/scripts/youtube_asset_download_e2e.py`
  - `src/fast_domain/scripts/video_asset_verification_e2e.py`
  - `pyproject.toml` (`[tool.poetry.scripts]`)
  - `docs/guides/testing/assets_testing.md`
  - `docs/guides/assets/usage.md`

## 問題説明

`src/fast_domain/scripts/` 配下の `*_e2e.py` は、実 API サーバ・実 ffprobe / yt-dlp / multipart upload / `assets.purge` などを呼ぶ runtime check として運用されている。pytest ではなく runtime にしか出ない不整合を捕まえるための導線。

しかし、現状は実行までに手動の段取りが多い:

1. `poetry run server` を別プロセスで起動する
2. Postgres / SQLite を ready にし、admin user (`invoke auth.create-admin` 等) を用意する
3. 必要なら Redis / arq worker を立てる
4. `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0` を export する
5. ようやく `poetry run python -m fast_domain.scripts.<name>_e2e` を実行する
6. 実行後、サーバや Redis を止める

この段取りは AI エージェント (Claude Code / Codex / Copilot) からは扱いにくく、現状ガイドにも「手動で立ち上げてから実行する」としか書かれていない (`docs/guides/testing/assets_testing.md` の Runtime API E2E checks セクション)。
そのため、assets を変更したのに runtime E2E が走らないままマージされるリスクがある。

## 期待される動作

- 1 つの poetry コマンドで「サーバ起動 → e2e 実行 → サーバ停止 / cleanup」までが完結する。
- AI エージェントが `docs/guides/testing/assets_testing.md` を読めば、コピペで一連の流れを実行できる。
- 既存の `*_e2e.py` 側のロジック (CLI 引数・cleanup・keep-on-failure 等) は壊さず、orchestration を上に被せる形にする。
- 既に外部でサーバが立っている場合 (port 占有 / `--base-url` で別 host を指す場合) は、orchestration がサーバ起動をスキップする。

## 検討対象 / 設計論点

### 1. 起動・停止する依存の範囲

最低限必要なのは API server だが、対象 e2e ごとに前提が異なる:

| e2e | API server | Postgres / DB | admin user | Redis / arq | ffmpeg | ffprobe | yt-dlp |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `video_asset_verification_e2e` | 必要 | 必要 | 必要 | 不要 (sync mode) | 推奨 (fixture 生成) | 必要 | 不要 |
| `youtube_asset_download_e2e` | 必要 | 必要 | 必要 | 不要 (sync mode) | 必要 (yt-dlp の merge) | 必要 | 必要 |

orchestration 側で起動するのは API server に絞り、DB / Redis / 外部ツールは事前準備の責任を残すのが安全。

### 2. サーバプロセス管理

- `subprocess.Popen` で `poetry run server` 相当を起動し、`/info` または `/auth/login` の readiness を polling して起動完了を判定する。
- 失敗時は server stdout/stderr を tail して残す。
- `Ctrl-C` / 例外時の確実な terminate (Windows での taskkill / POSIX での SIGTERM/SIGKILL escalation)。
- 既に同 port で listen しているプロセスがある場合の挙動 (skip して既存 server に流す / abort する) を CLI 引数で選べるようにする。

### 3. 環境変数 / config

- `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0` のような e2e 限定 override を orchestration から自動で適用する。
- **DB は開発用 DB をそのまま使う方針**。専用 DB は作らない。
  - 既存 e2e は自分が作った asset を `created_asset_ids` で追跡し、最後に soft delete + purge で物理削除する設計になっているため、retention 0 日 + purge を被害なく適用できる。
  - 「retention 0 日が他の dev データを巻き込む」リスクは、purge 対象を `asset_ids` 引数で明示している現行 task 仕様で抑止される (`docs/issues/completed/100_*` の実装結果を踏襲)。
  - ただし、orchestration 起動時の log で「dev DB を使っている」「retention=0 を export している」を明示し、誤解を防ぐ。
- **admin user は自動作成する** (opt-in ではなくデフォルト)。
  - 既定 admin (`fast_domain_config.auth.default_admin_email/password`) で `/auth/login` を試し、401/失敗なら `invoke auth.create-admin` 相当を呼んで作成 → 再ログイン。
  - 既に存在する場合はそのまま使う (idempotent)。
  - 作成に使う credentials は config 既定値を使い、CLI 引数 (`--admin-email` / `--admin-password`) で上書き可能にする。

### 4. e2e の選択

- `youtube` / `video` / `all` の subcommand。
- `--cases all` や `--modes all` のような e2e ごとの引数は素通しする (`--` 以降を pass-through)。

### 5. 既存スクリプトとの境界

- `*_e2e.py` 側は今と同じ CLI で単独実行できる状態を保つ。
- orchestration は別ファイル (例: `src/fast_domain/scripts/run_e2e.py` または `src/fast_domain/_e2e_runner/__init__.py`) に置き、import 構造で `*_e2e.py` の `main(argv)` を呼ぶか、subprocess で呼ぶかを決める。
  - 同 process import の利点: 例外を直接拾える、log/cleanup が連続する。
  - subprocess の利点: 各 e2e が独立して fail しても次に進められる。
  - 第一案として「同 process import + 各 e2e 単位で try/except」を採用するのが運用しやすい想定。

### 6. AI エージェント向けの導線

- 完了後の最小実行例:

  ```bash
  poetry run e2e all
  poetry run e2e youtube
  poetry run e2e video --cases all
  ```

- `CLAUDE.md` / `AGENTS.md` / `.github/copilot-instructions.md` に「assets / youtube に触ったら `poetry run e2e <subcommand>` を実行する」導線を追記する。
- `docs/guides/testing/assets_testing.md` と `docs/guides/assets/usage.md` の E2E セクションを新コマンドに置き換え、手動実行例は注釈として残す。

## 実装計画

1. `src/fast_domain/scripts/run_e2e.py` (仮) に orchestration entry point を追加する。
   - subcommand: `youtube` / `video` / `all`
   - server lifecycle、env override、polling、teardown を実装
   - `--no-server` / `--base-url` で外部 server 利用にも対応
   - admin user の存在確認 → 不在時は `invoke auth.create-admin` 相当を呼んで作成し、再ログインする ensure_admin ステップを実装
2. `pyproject.toml` の `[tool.poetry.scripts]` に `e2e = "fast_domain.scripts.run_e2e:main"` を追加する。
3. helper の unit test を追加する (実 server を立てない / pure な部分のみ)。
   - admin ensure ロジックは `/auth/login` の失敗 → 作成 → 再ログインの分岐を mock でカバー。
4. `docs/guides/testing/assets_testing.md` と `docs/guides/assets/usage.md` の E2E セクションを `poetry run e2e ...` に書き換える。
5. `CLAUDE.md` / `AGENTS.md` / `.github/copilot-instructions.md` のエージェント向け章に E2E コマンドの導線を追加する (assets / youtube / asset purge / verify を触ったらこれを使う、の一文)。
6. 単独実行の手動コマンド (`python -m fast_domain.scripts.video_asset_verification_e2e`) はそのまま残し、ガイドに「内部呼び出し向け」と注釈する。

## 完了基準

- `poetry run e2e --help` が動き、`youtube` / `video` / `all` の subcommand を持つ。
- ローカル環境で `poetry run e2e all` が成功する (server 自動起動 → admin 自動 ensure → 既存 e2e の `[N/N] completed` → server teardown)。
- admin 未作成の dev 環境で `poetry run e2e all` を初回実行しても、エラーにならず admin を作成してログインできる。
- e2e が失敗した場合に server プロセスが残らないことを確認するテスト or 手順がある。
- 既存の `python -m fast_domain.scripts.<name>_e2e` の挙動は壊れていない。
- ガイドが新コマンドを案内し、`CLAUDE.md` / `AGENTS.md` / `.github/copilot-instructions.md` がエージェント向け導線を持つ。

## 非目標 (この issue では扱わない)

- DB / Redis / ffmpeg / yt-dlp の自動セットアップ (前提条件チェックのみ。導入は別 issue)。
- E2E の CI 自動実行 (実 yt-dlp / 実 YouTube に依存するため、まず手動・エージェント駆動で扱う)。
- 並列化 (#103) との接続。

## 関連ドキュメント

- [Assets Usage](../../guides/assets/usage.md)
- [Assets Testing Guide](../../guides/testing/assets_testing.md)
- [#100: YouTube asset API download E2E check script](../completed/100_youtube_asset_api_download_e2e_script.md)
- [#101: Video asset verification API E2E check script](../completed/101_video_asset_verification_api_e2e_script.md)
