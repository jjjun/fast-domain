# Issue: ARQ worker build 前に model preload を行う

## ステータス
- **作成日**: 2026-03-29
- **優先度**: 高
- **複雑度**: 中

## 問題説明

`poetry run invoke tasks.worker-start` は、Arq CLI から
`fast_domain.arq.worker.WorkerSettings` を import する。

このとき `fast_domain.arq.worker_builder.build_registry()` は
`config.get_arq_definition_packages()` で解決した `*.arq_defs` を順に import するが、
Invoke 側 loader と違って task package import 前の `load_models()` を持たない。

consumer project によっては task package import 中に repository / model import が起き、
その過程で SQLAlchemy mapper configure が早期実行される。
`mine-py` では `src.domains.ani_wiki.tasks` import 中に
repository class の `selectinload(...)` が `AniWikiTvListModel` の relationship 解決を誘発し、
関連 model 未 preload のまま `InvalidRequestError` で worker 起動が失敗する。

## 期待される動作

- Arq worker build でも、task package import より前に model preload が行われる
- `poetry run invoke tasks.worker-start` が、model import 順序に依存せず worker build まで進む
- Invoke 側の preload 設計と整合した実装になる

## 実装計画

1. `fast_domain.arq.worker_builder` に ARQ worker 用 model preload helper を追加する
2. `build_registry()` の先頭で `load_models(context="arq_worker")` を呼ぶ
3. preload を壊さない unit test を追加する
4. task package import が model preload に依存するケースを固定する integration test を追加する
5. Arq guide に worker build 時の preload を追記する

## 完了基準

- `build_registry()` または `build_worker_settings()` の導線で `load_models(context="arq_worker")` が呼ばれる
- preload 後に `*.arq_defs` import が行われることを test で確認できる
- task package import が model preload を必要とするケースで worker build が成功する回帰 test がある
- 関連 guide が現行実装と整合している

## 関連ドキュメント

- [Arq Guide](../../guides/arq/README.md)
- [Arq Integration](../../guides/arq/arq_integration.md)
- [Arq Registry / `arq_defs` Guide](../../guides/arq/arq_registry_and_defs.md)
- [Testing Guide](../../guides/testing/README.md)
- [Issue #011: load_models() の実行タイミング問題](../completed/011_load_models_timing_issue.md)
