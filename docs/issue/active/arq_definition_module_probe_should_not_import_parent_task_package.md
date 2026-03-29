# Issue: `arq_defs.py` 不在確認のために親 task package を import しない

## ステータス
- **作成日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中

## 問題説明

現行の Arq worker build は `importlib.import_module("<task_package>.arq_defs")` で
definition module を探索する。

この方式では、対象 package に `arq_defs.py` が存在しない場合でも
Python import の都合で親 package (`<task_package>`) の `__init__.py` が実行される。
その結果、task package 側が top-level import を多く持つと、
「Arq 定義が無い package を調べただけ」で repository / model / 外部依存の import 副作用が発生する。

今回の `mine-py` 事例では preload 不足が直接原因だったが、
構造上は `arq_defs` probe が parent package import を伴う点自体が脆い。

## 期待される動作

- `arq_defs.py` の有無確認で親 task package の top-level 実行をなるべく避ける
- Arq definition 探索の副作用を最小化する
- `arq_defs` が存在しない package は静かに skip できる

## 実装計画

1. 現行の import ベース probe が避けられるかを設計調査する
2. `importlib.util.find_spec()` などを使った副作用の少ない探索方式を比較する
3. namespace package / 通常 package / zip import の互換性を整理する
4. 実装可否が見えたら別途設計判断と test 方針を固める

## 完了基準

- 親 package import を避ける探索方式の可否が整理されている
- 採用方式の互換性と制約が明文化されている
- 実装するなら回帰 test を含む変更計画が作られている

## 関連ドキュメント

- [Arq Registry / `arq_defs` Guide](../../guides/arq/arq_registry_and_defs.md)
- [Testing Guide](../../guides/testing/README.md)
- [Issue: ARQ worker build 前に model preload を行う](./arq_worker_model_preload_for_task_package_imports.md)
