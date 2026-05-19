# Issue: basekit discovery utilities を fast-domain で利用する

## ステータス

- **作成日**: 2026-05-19
- **更新日**: 2026-05-19
- **優先度**: 中
- **状態**: 実装済み

## 背景

repom issue `066_move_shared_utilities_to_basekit` により、これまで
`repom._.discovery` にあった discovery helper が `basekit.discovery` へ移設された。

fast-domain は router / task / model discovery で `repom._.discovery` を直接参照していたため、repom の private module 削除後も動作するように import 先を basekit に揃える。

## 実装内容

- `repom._.discovery` への直接 import を `basekit.discovery` に変更
- `basekit` の GitHub rev pin を `ccdf6f3fbcfee5e0b93b27e294ea6507af408dc2` に更新
- `uv.lock` を更新
- `submod/repom` を `70f3198 refactor: move shared utilities to basekit` に更新

## 対象ファイル

- `pyproject.toml`
- `uv.lock`
- `src/fast_domain/routes.py`
- `src/fast_domain/config.py`
- `src/fast_domain/invoke/config.py`
- `src/fast_domain/invoke/loader.py`
- `src/fast_domain/assets/config.py`
- `tests/unit_tests/test_model_auto_import.py`
- `submod/repom`

## 検証

```powershell
uv sync
uv run pytest tests/unit_tests/test_model_auto_import.py
uv run pytest tests/unit_tests/test_routes.py
uv run pytest tests/unit_tests/arq/test_bootstrap.py tests/unit_tests/db/test_db_bootstrap.py tests/unit_tests/test_arq_redis_startup.py
uv run ruff check src\fast_domain\routes.py src\fast_domain\config.py src\fast_domain\invoke\config.py src\fast_domain\invoke\loader.py src\fast_domain\assets\config.py tests\unit_tests\test_model_auto_import.py
```

## 注意事項

`uv run ruff check src tests` は既存の import sort 指摘が多数あるため、今回変更ファイルに限定して検証した。

assets / YouTube / asset purge / video verification / ffprobe / yt-dlp の挙動変更ではないため、runtime E2E は今回の検証対象外。
