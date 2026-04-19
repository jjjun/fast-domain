# Issue #033: standalone runtime check と SQLite bootstrap の整理

## ステータス
- **作成日**: 2026-03-21
- **完了日**: 2026-03-21
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 実装結果

この issue で次を完了した。

1. `src/fast_domain/config_hook.py`
- `hook_config_runtime_check(config)` を追加
- standalone runtime check 用に SQLite 固定、pgAdmin 無効化、Arq/Tasks の standalone 向け抑止を実装

2. `src/fast_domain/scripts/asset_runtime_check.py`
- `bootstrap` サブコマンドを追加
- runtime helper が通常の `hook_config` を検出した場合は `hook_config_runtime_check` に切り替える導線を追加
- `fast_domain.config` / DB 依存を遅延 import 化し、`python -m fast_domain.scripts.asset_runtime_check ...` で standalone hook を先に確定できるようにした
- DB 未初期化時に `bootstrap` を案内する fail-fast メッセージを追加

3. hook loader
- `src/fast_domain/_/config_hook.py`
- `submod/repom/repom/_/config_hook.py`
- hook 解決失敗時に黙って継続せず `ConfigHookLoadError` で停止するよう更新

4. import 副作用の整理
- `src/fast_domain/__init__.py` を遅延 import 化
- `src/fast_domain/files/__init__.py` の循環 import を lazy export へ変更

5. テスト・ドキュメント
- `tests/unit_tests/test_asset_runtime_check.py`
- `tests/unit_tests/test_config_hook_standalone.py`
- `docs/guides/testing/assets_testing.md`
- standalone runtime check の導線、bootstrap、hook fail-fast、DB エラー案内を反映

## 実行確認

- `poetry run pytest tests/unit_tests/test_asset_runtime_check.py tests/unit_tests/test_config_hook_standalone.py --no-cov`
- `poetry run python -m fast_domain.scripts.asset_runtime_check bootstrap`
- `poetry run python -m fast_domain.scripts.asset_runtime_check info`
- `poetry run python -m fast_domain.scripts.asset_runtime_check list`

## 背景

Issue #032 の残タスクである `purge / verify` の実地確認を進める中で、fast-domain 単独環境には次の課題があることが分かった。

1. 通常の `config_hook.py` は `dev` で PostgreSQL 前提になっている
2. 手動確認用に SQLite へ切り替えたいが、切り替え手順が project 側に明示されていない
3. `asset-runtime-check` のような standalone CLI が、DB 未起動や schema 未作成時に分かりやすく失敗しない

この issue は、standalone 確認用途の runtime helper と SQLite bootstrap を整理し、Windows を含むローカル環境で `purge / verify` の手動確認を再現しやすくするための引き継ぎ issue である。

## 現状サマリ

### 方針更新（2026-03-21）

standalone 用設定は新規ファイルを増やさず、`src/fast_domain/config_hook.py` に複数 hook 関数を定義して運用する方針に更新する。

- 例: `CONFIG_HOOK=fast_domain.config_hook:hook_config_runtime_check`
- `CONFIG_HOOK` は `module:function` 形式で関数指定できるため、同一モジュール内で用途別 hook を切り替え可能
- `asset_runtime_check.py` は hook 関数を直接呼ばず、`fast_domain.config` の import 時に解決された最終 config を参照して動作する
- `asset_runtime_check.py` 内で hook を切り替える場合は、`fast_domain.config` を import する前に `CONFIG_HOOK` を確定する
- VS Code の自動 import 整形で import 順序が崩れないよう、遅延 import 関数化などで「設定確定後に import する」構造を保つ

### 決定事項（2026-03-21）

1. runtime check 用 hook 関数名
- `hook_config_runtime_check` を正式名として採用する

2. 実行導線
- `python -m` に加えて `poetry` script（`asset-runtime-check`）も正式サポートとする

3. hook ローダーの fail-safe 方針
- hook 解決失敗時は黙って継続せず、明示エラーで停止する方針とする

4. bootstrap 方針
- `asset_runtime_check.py` 内に bootstrap 処理を取り込み、テスト用途での手間を減らす
- まずは明示サブコマンド方式（例: `bootstrap`）を正式採用し、必要に応じて自動補助は後続検討とする
- bootstrap は「実行前に最低限必要な DB 構造を準備する処理」と定義する

5. ドキュメント反映先
- issue だけでなく guides にも反映する
- 反映先は `docs/guides/testing/assets_testing.md` を採用する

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
- `src/fast_domain/config_hook.py` 内の standalone 用 hook 関数（例: `hook_config_runtime_check`）は現時点で未実装
- runtime check 用の関数名を指定する `CONFIG_HOOK=fast_domain.config_hook:<function>` 導線は方針化済みだが未反映

2. standalone hook の unit test
- `tests/unit_tests/test_config_hook_standalone.py` は現時点で存在しない

3. DB 未起動時 / schema 未作成時の fail-fast
- runtime helper 側で専用エラーメッセージを返す実装は現行ツリーで未確認

4. hook loader fail-safe
- `src/fast_domain/_/config_hook.py`
- `submod/repom/repom/_/config_hook.py`
- 現行コードでは `hook_function` が `None` の場合のガードがなく、方針（明示エラー停止）に合わせた実装が必要

### 実行確認済み

1. unit test 実行
- `tests/unit_tests/test_asset_runtime_check.py`: 4件 pass

2. 実行導線の存在確認
- `poetry` script エントリに `asset-runtime-check` が登録済み

### 再確認が必要

1. standalone hook 経由での `info` / `list` 実行
- `config_hook.py` 内の runtime check 用 hook 関数が未実装のため、現時点の再現確認は未完了

2. `bootstrap` サブコマンド経由での実行確認
- `asset-runtime-check bootstrap` 実装後に、`info/list/verify/purge` まで再確認が必要

## 現時点の前提

### 実装前提

1. `config_hook.py` は正規設定として維持する
- 通常の開発・埋め込み利用では既存 hook を使う

2. standalone 用 override は `src/fast_domain/config_hook.py` に用途別関数として追加する
- 新規ファイルを増やさず、`module:function` 指定で切り替える
- 通常 hook（`hook_config`）と runtime check 用 hook（例: `hook_config_runtime_check`）を分離して管理する
- runtime helper 側で hook 切り替えを行う場合は、`CONFIG_HOOK` の設定処理を import より前に置く
- import 順序依存を避けるため、トップレベル import ではなく、設定確定後に実行される関数内 import を検討する

3. runtime helper は「運用用」ではなく「確認用」
- `purge / verify` の実地確認、Windows 環境確認、ffprobe 呼び出し確認の補助が主目的

4. `asset_runtime_check.py` は fast-domain 側のテスト補助スクリプトとして扱う
- 通常の unit/integration test ではカバーしづらい runtime 依存部分を、実環境で手動確認する用途を主とする
- 日常運用で常時使う運用スクリプトではなく、検証・切り分け・再現確認を目的とする
- consumer project 向けの一般運用導線としては位置づけない

5. standalone SQLite は確認用 DB
- 現時点では migration ベースではなく `Base.metadata.create_all()` ベースで初期化している
- 本番/通常 dev の PostgreSQL 運用を置き換える意図はない

### 動作仮定

1. `verify` は `ffprobe` が `PATH` から解決できることを前提とする
2. standalone では Redis auto-start は不要
3. standalone helper の実行は、当面 `poetry run asset-runtime-check` ではなく `poetry run python -m fast_domain.scripts.asset_runtime_check ...` を正とする
4. `asset_runtime_check.py` 自体が設定値を直接変更するわけではない
- 実行時に `fast_domain.config` を import した結果として、`CONFIG_HOOK` で解決された最終 config を参照して動作する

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

4. import 順序が IDE 自動整形の影響を受ける
- VS Code の organize imports / format on save により、設定前 import がトップへ移動されると hook 切り替えが無効化される
- 実装時は「設定確定後 import」の構造をコード上で強制し、import 並べ替えに依存しない形にする必要がある

## 直近の実行手順

standalone SQLite を使った最小確認手順は次のとおり。

```powershell
$env:CONFIG_HOOK='fast_domain.config_hook:hook_config_runtime_check'

poetry run python -c "from repom.database import Base, get_sync_engine; import fast_domain.auth.models; import fast_domain.invoke.models; from fast_domain.assets.models import AssetItemAudioModel, AssetItemImageModel, AssetItemLinkModel, AssetItemModel, AssetItemTagLinkModel, AssetItemTagModel, AssetItemVideoModel, AssetItemVoiceModel, AssetItemYoutubeModel; engine = get_sync_engine(); Base.metadata.create_all(bind=engine)"

poetry run python -m fast_domain.scripts.asset_runtime_check info
poetry run python -m fast_domain.scripts.asset_runtime_check list --limit 5
```

## 残タスク

1. `config_hook.py` の runtime check 用 hook 関数を実装
- 例: `hook_config_runtime_check(config)`
- SQLite 固定化、Redis auto-start 無効化、pgAdmin 無効化などの確認用 override を関数内で適用

2. `asset_runtime_check.py` の import 前設定方式を実装
- `CONFIG_HOOK` を確定してから `fast_domain.config` / 関連モジュールを import する導線へ整理する
- VS Code の自動 import 並べ替えで壊れないよう、遅延 import 関数化などで順序依存を排除する

3. `asset_runtime_check.py` 内 bootstrap サブコマンドを実装
- 例: `asset-runtime-check bootstrap`
- 必要なモデル import と `Base.metadata.create_all()` の導線をコマンド内へ集約する
- テスト用途の簡易性を優先し、実行時メッセージで「確認用導線」であることを明示する

4. hook ローダー fail-safe を明示エラー停止方針に合わせて更新
- 対象: `src/fast_domain/_/config_hook.py`, `submod/repom/repom/_/config_hook.py`
- hook 解決失敗時に継続せず、原因を表示して停止する

5. docs/guides へ正式反映
- `asset-runtime-check bootstrap` 実行後に `info/list/verify/purge` を実行する正式手順へ更新
- `docs/guides/testing/assets_testing.md` に「通常テストで補完しづらい runtime 確認用」として追記する

6. Alembic 導線の再整理（将来検討）
- standalone でも `alembic upgrade head` へ素直に繋がるようにするかを判断する
- もしやるなら `alembic.ini` / `script_location` / bootstrap 手順を整理する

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
- `docs/issues/active/032_separate_asset_and_file_upload_locations.md`

## メモ

- この issue は mine-py 側からの確認作業を fast-domain 側へ引き継ぐための整理 issue である
- 目的は「standalone でも `purge / verify` を確認しやすい状態を作ること」であり、通常の PostgreSQL 運用を変更することではない
