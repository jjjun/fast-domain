# Issue 106: AI agent 向け runtime E2E orchestration

## ステータス

- 作成日: 2026-04-30
- 完了日: 2026-04-30
- 状態: completed
- 優先度: 中
- 複雑度: 中

## 背景

`src/fast_domain/scripts/*_e2e.py` は pytest ではなく、実 API server、
upload storage、task API、ffprobe / yt-dlp などを使う runtime check として運用する。
従来は server 起動、admin user 作成、E2E 実行、server 停止を手動で組み合わせる必要があり、
AI agent から実行しづらかった。

## 対応内容

- `src/fast_domain/scripts/run_e2e.py` を追加し、`youtube` / `video` / `all` の runtime E2E orchestrator を実装
- `pyproject.toml` に `e2e = "fast_domain.scripts.run_e2e:main"` を追加
- `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0` を E2E process / 起動 server に自動適用
- `--base-url` が到達可能な場合は既存 server を利用し、未到達の場合だけ server を起動
- 起動した server は成功・失敗時に停止し、失敗時は log tail を出せる構成にした
- admin login を先に試し、失敗時は configured credential で admin user を ensure して再ログインする流れを追加
- 既存 `youtube_asset_download_e2e.py` / `video_asset_verification_e2e.py` の直接実行互換は維持
- YouTube E2E の `--modes all` を追加
- orchestrator helper の unit test を追加
- `docs/guides/testing/assets_testing.md` と `docs/guides/assets/usage.md` を `poetry run e2e ...` ベースに更新
- `AGENTS.md` / `CLAUDE.md` / `.github/copilot-instructions.md` に runtime E2E 実行指針を追加し、文字化けしていた内容を UTF-8 日本語として整理

## 代表コマンド

```bash
poetry run e2e all
poetry run e2e youtube
poetry run e2e youtube --modes all
poetry run e2e video --cases all
```

外部 server を使う場合:

```bash
poetry run e2e --base-url http://localhost:8111 --no-server video --cases all
```

## 検証

```bash
poetry run pytest tests/unit_tests/test_run_e2e_script.py tests/unit_tests/test_youtube_asset_download_e2e_script.py tests/unit_tests/test_video_asset_verification_e2e_script.py --no-cov
poetry run e2e --help
poetry run e2e all
poetry run e2e video --cases all --timeout 180
poetry run e2e youtube --modes all --timeout 240 --media-probe-bytes 1024
```

結果:

- unit tests: 32 passed
- `poetry run e2e --help`: 成功
- `poetry run e2e all`: 成功
- video runtime E2E all cases: 成功
- YouTube runtime E2E all modes: 成功

## 非対象

- DB / Redis / ffmpeg / ffprobe / yt-dlp の自動セットアップ
- CI での runtime E2E 自動実行
- runtime E2E の並列化
