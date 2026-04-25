# Issue 091: 本番 entrypoint の reload / docs / OpenAPI 公開ポリシーを整理する

## ステータス

- **作成日**: 2026-04-25
- **完了日**: 2026-04-25
- **優先度**: 中
- **複雑度**: 低

## 実装結果

- `fast_domain.run:main` を整理し、`config.exec_env == "dev"` の場合だけ uvicorn reload を有効化するようにした。
- `EXEC_ENV=prod` / `production` を含む dev 以外の環境では `reload=False` / `reload_dirs=None` で起動するようにした。
- `FastDomainConfig` に docs / OpenAPI / CORS の公開設定を追加した。
- `create_app()` は explicit argument が渡されない場合、`FastDomainConfig` の docs / OpenAPI 設定を使うようにした。
- CORS middleware は hard-coded local origins ではなく `FastDomainConfig` の CORS 設定を使うようにした。
- `docs/guides/production.md` を追加し、`docs/guides/config_hook.md` に production 向け設定例を追記した。

## 検証

- `poetry run pytest tests/unit_tests/test_run.py tests/unit_tests/test_config.py tests/integration_tests/test_app.py -q`
- `git diff --check`

## 問題説明

`fast_domain.run:main` は `EXEC_ENV != "dev"` の分岐でも `reload=True` のまま `uvicorn.run()` を呼んでいた。また `create_app()` の既定では `/docs`, `/redoc`, `/openapi.json` が公開され、CORS origin も local development 向けの値が hard-coded されていた。

確認した実装:

- `src/fast_domain/run.py` で `EXEC_ENV` を判定していた。
- `src/fast_domain/run.py` の本番側分岐も `host="0.0.0.0"` かつ `reload=True` だった。
- `src/fast_domain/__init__.py` の docs / OpenAPI URL が既定で有効だった。
- `src/fast_domain/__init__.py` の CORS origins が middleware 内で固定されていた。

API endpoint 自体は auth dependency で保護されているものが多いが、運用 entrypoint の既定が開発寄りで、本番デプロイ時に不要な reload process や docs 公開を招きやすかった。

## 影響

- production process で reload watcher が動き、安定性と resource 使用に悪影響が出る。
- OpenAPI / Swagger UI に admin-only endpoint や task 名などの構造情報が露出する。
- CORS / docs / OpenAPI の本番推奨設定が consumer project ごとにばらつく。

## 完了基準

- 本番 entrypoint で reload watcher が起動しない。
- consumer project が docs / OpenAPI / CORS origins を設定で制御できる。
- 本番推奨値が guide に記載されている。

## 関連ドキュメント

- [Production Guide](../../guides/production.md)
- [Config Hook Guide](../../guides/config_hook.md)
- [Auth Guide](../../guides/auth/README.md)
