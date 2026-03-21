# Issue #033: standalone runtime check と SQLite bootstrap の整理

## ステータス
- **作成日**: 2026-03-21
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active（runtime helper は実装済み / standalone hook と bootstrap 導線は未完了）

## 背景

Issue #032 の残タスクである `purge / verify` の実地確認を進める中で、fast-domain 単独環境には次の課題があることが分かった。

1. 通常の `config_hook.py` は `dev` で PostgreSQL 前提になっている
2. 手動確認用に SQLite へ切り替えたいが、切り替え手順が project 側に明示されていない
3. `asset-runtime-check` のような standalone CLI が、DB 未起動や schema 未作成時に分かりやすく失敗しない

この issue は、standalone 確認用途の runtime helper と SQLite bootstrap を整理し、Windows を含むローカル環境で `purge / verify` の手動確認を再現しやすくするための引き継ぎ issue である。

## 現状サマリ

### 実装済み（現行ツリーで確認できるもの）

1. runtime helper を追加
- `src/fast_domain/scripts/asset_runtime_check.py`
- 次のサブコマンドを持つ
  - `info`
  - `list`
  - `verify`
  - `purge`

2. runtime helper の unit test を追加
- `tests/unit_tests/test_asset_runtime_check.py`

3. Poetry script エントリを追加
- `asset-runtime-check = "fast_domain.scripts.asset_runtime_check:main"`

### 未実装 / 現行ツリーでは未確認

1. standalone 用 hook
- `src/fast_domain/config_hook_standalone.py` は現時点で存在しない
- `CONFIG_HOOK=fast_domain.config_hook_standalone` の導線は現行ツリーで未確認

2. standalone hook の unit test
- `tests/unit_tests/test_config_hook_standalone.py` は現時点で存在しない

3. DB 未起動時 / schema 未作成時の fail-fast
- runtime helper 側で専用エラーメッセージを返す実装は現行ツリーで未確認

4. hook loader fail-safe
- `src/fast_domain/_/config_hook.py`
- `submod/repom/repom/_/config_hook.py`
- 現行コードでは `hook_function` が `None` の場合のガードがなく、再確認が必要

### 実行確認済み

1. unit test 実行
- `tests/unit_tests/test_asset_runtime_check.py`: 4件 pass

2. 実行導線の存在確認
- `poetry` script エントリに `asset-runtime-check` が登録済み

### 再確認が必要

1. standalone hook 経由での `info` / `list` 実行
- standalone hook ファイルが現行ツリーにないため、現時点の再現確認は未完了

2. standalone SQLite への `create_all()` 手順
- issue メモ上の手順は残っているが、公式導線としては未確定

## 現時点の前提

### 実装前提

1. `config_hook.py` は正規設定として維持する
- 通常の開発・埋め込み利用では既存 hook を使う

2. standalone 用 override は `config_hook_standalone.py` に隔離する
- 手動確認・検証専用の設定は正規 hook に混ぜない

3. runtime helper は「運用用」ではなく「確認用」
- `purge / verify` の実地確認、Windows 環境確認、ffprobe 呼び出し確認の補助が主目的

4. standalone SQLite は確認用 DB
- 現時点では migration ベースではなく `Base.metadata.create_all()` ベースで初期化している
- 本番/通常 dev の PostgreSQL 運用を置き換える意図はない

### 動作仮定

1. `verify` は `ffprobe` が `PATH` から解決できることを前提とする
2. standalone では Redis auto-start は不要
3. standalone helper の実行は、当面 `poetry run asset-runtime-check` ではなく `poetry run python -m fast_domain.scripts.asset_runtime_check ...` を正とする

## 既知の制約

1. Poetry entry point 実行が環境依存で不安定
- この環境では `poetry run asset-runtime-check ...` が Poetry / pyenv 組み合わせで不安定だった
- `python -m` 形式では安定して動いた

2. Alembic 導線が standalone bootstrap に未整理
- `repom.scripts.alembic_init` 実行時に `alembic.ini` は生成される
- ただし現状の repo 側 `alembic.ini` / `script_location` 整合が standalone bootstrap 用に整理されておらず、そのまま `alembic upgrade head` までは繋がっていない
- そのため、今回は runtime check を前進させるため `create_all()` を採用した

3. Windows の cp932 出力で Unicode 表示が崩れる箇所がある
- `repom.scripts.alembic_init` の最後の表示で `UnicodeEncodeError` が発生した
- 主処理の大半は進むが、CLI 出力面の改善余地がある

## 直近の実行手順

standalone SQLite を使った最小確認手順は次のとおり。

```powershell
$env:CONFIG_HOOK='fast_domain.config_hook_standalone'

poetry run python -c "from repom.database import Base, get_sync_engine; import fast_domain.auth.models; import fast_domain.invoke.models; from fast_domain.assets.models import AssetItemAudioModel, AssetItemImageModel, AssetItemLinkModel, AssetItemModel, AssetItemTagLinkModel, AssetItemTagModel, AssetItemVideoModel, AssetItemVoiceModel, AssetItemYoutubeModel; engine = get_sync_engine(); Base.metadata.create_all(bind=engine)"

poetry run python -m fast_domain.scripts.asset_runtime_check info
poetry run python -m fast_domain.scripts.asset_runtime_check list --limit 5
```

## 残タスク

1. standalone DB bootstrap 導線の正式化
- `create_all()` を暫定手順のままにするか
- invoke task / script / docs のどれを正規導線にするかを決める

2. Alembic 導線の再整理
- standalone でも `alembic upgrade head` へ素直に繋がるようにするかを判断する
- もしやるなら `alembic.ini` / `script_location` / bootstrap 手順を整理する

3. docs/guides への反映
- runtime helper の使い方
- standalone SQLite 初期化手順
- Windows での確認方法

4. 必要なら invoke task 化
- 例: `invoke assets.runtime-bootstrap`
- 例: `invoke assets.runtime-check --cmd=list`

## 関連コミット

- `3ae68f5` `fix config hook fallback when hook load fails` (`submod/repom`)
- `f7e1bc1` `add standalone runtime asset check`
- `c297d19` `update repom submodule for hook fallback`

## 関連ファイル

- `src/fast_domain/config_hook.py`
- `src/fast_domain/scripts/asset_runtime_check.py`
- `src/fast_domain/assets/services/asset_verification_service.py`
- `src/fast_domain/assets/services/asset_purge_service.py`
- `src/fast_domain/_/config_hook.py`
- `submod/repom/repom/_/config_hook.py`
- `tests/unit_tests/test_asset_runtime_check.py`
- `docs/issue/active/032_separate_asset_and_file_upload_locations.md`

## メモ

- この issue は mine-py 側からの確認作業を fast-domain 側へ引き継ぐための整理 issue である
- 目的は「standalone でも `purge / verify` を確認しやすい状態を作ること」であり、通常の PostgreSQL 運用を変更することではない
