# Issue: Arq worker 解決を feature_registry ベースへ整理しつつ cron UX を維持する
## ステータス
- **作成日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed
- **最終更新**: 2026-03-29

## 背景
現行の Arq worker build は `config.get_arq_definition_packages()` で
`<task_package>.arq_defs` を推測し、`importlib.import_module()` で読み込む。

この構成には 2 つの課題がある。

1. `arq_defs.py` の不在確認のために親 task package import に触れてしまう
2. worker が読む対象の解決が `tasks` 側の package 解決に強く依存しており、
   `router` / `tasks` / `models` と比べて Arq だけ declaration の粒度が弱い

最終的には、Arq worker も `config` と `feature_registry` で解決される構造に寄せたい。
ただし UX としては、invoke task の cron は引き続き
`@task(..., arq_cron={...})` だけで書ける状態を維持したい。

## 目的
- Arq worker の解決対象を `config` + `feature_registry` ベースで扱えるようにする
- `arq_defs.py` の有無確認のために親 task package import に依存しない
- invoke task cron の書き味
  `@task(..., arq_cron={...})`
  は維持する
- 既定では task package と Arq worker 対象 package を連動させ、
  これまでの cron UX を壊さない

## 方針

### 1. Arq 用の解決対象を明示する

`router_paths` / `task_packages` / `model_locations` と同様に、
Arq でも worker 対象を解決する入口を持つ。

対象はまず `config.get_arq_definition_packages()` を正準化する。
これは `register_arq(registry)` を持つ Arq definition module 群の解決に使う。

invoke task cron 用の package 解決については内部的に
`get_arq_task_packages()` 相当を持ってよいが、
当面は public config として `arq.task_packages` を増やさない。

### 2. `feature_registry` に Arq 向け declaration を持たせる

Arq feature は少なくとも Arq definition packages を宣言対象にする。
必要であれば `FeatureDeclaration` を拡張する。

この issue では、Arq definition packages 用の declaration を追加する方針で進める。

### 3. cron UX は維持する

invoke task の cron 指定は引き続き次の書き方を許可する。

```python
@task(track=True, arq_cron={"hour": 3, "minute": 30})
def verify_stale_assets(c):
    ...
```

変更するのは decorator ではなく discovery 側である。

### 4. 既定では task package と連動させる

Arq 用解決を導入しても、既定動作は従来 UX と揃える。

つまり:

- task package に含まれる invoke task は、既定では Arq cron 対象にもなる
- `@task(..., arq_cron=...)` だけで cron に載る UX は維持する

イメージとしては、
内部的な `get_arq_task_packages()` の既定結果が
`get_task_packages()` と連動する形を取る。
ただし当面は user-facing な `arq.task_packages` 設定は追加しない。

### 5. `arq_defs` probe は task package 推測依存から切り離す

`<task_package>.arq_defs` の import 可否で parent import を誘発する形は避ける。

Arq definition package は feature/config から解決した明示 package を対象とし、
存在確認と import 戦略もそれに合わせて整理する。

## 決定事項

1. `FeatureDeclaration` は Arq definition packages 用に拡張する
2. 優先順位は `manual config > feature declaration` とする
3. `get_arq_definition_packages()` における
   `task_package + ".arq_defs"` 推測は最終的に廃止する
4. 親 package import 回避は、task package 推測ではなく
   explicit definition package 解決へ寄せて実現する
5. cron 用 task package は user-facing config を増やさず、
   内部 `get_arq_task_packages()` を用意して
   当面は `get_task_packages()` に連動させる

## 実装観点
1. `FeatureDeclaration` / `feature_registry` の拡張要否を整理する
2. `FastDomainConfig` に Arq definition package 解決 API を正準化する
3. invoke cron については内部的に task package 連動の解決入口を整理する
4. worker builder が `get_arq_definition_packages()` と task package 連動 cron 解決を使うようにする
5. `arq_defs` 不在時の probe / load 戦略を見直す
6. guide と test を新しい解決モデルへ更新する

## 完了条件
- Arq worker の definition package 解決が `config` / `feature_registry` ベースで説明できる
- invoke task cron の書き方は `@task(..., arq_cron=...)` のまま維持される
- 既定では task package にある cron task が従来どおり worker に載る
- `arq_defs.py` の不在確認のために親 task package import に依存しない

## 補足
- この issue は「Arq を他 feature と同じ解決モデルに寄せる」ことが主眼であり、
  単なる `find_spec()` 置換だけでは完了としない
- `arq_cron` decorator の書き味は維持する
- cron 用 task package は、まず public config を増やさず
  `tasks.task_packages` 連動を既定とする

## 関連ドキュメント
- [Arq Registry / `arq_defs` Guide](../../guides/arq/arq_registry_and_defs.md)
- [Feature Declaration Guide](../../guides/feature/feature_declaration_guide.md)
- [Testing Guide](../../guides/testing/README.md)
- [Issue #052: ARQ worker build 前に model preload を行う](../completed/052_arq_worker_model_preload_for_task_package_imports.md)
- [Issue #054: invoke task の `arq_cron` を `arq_defs.py` なしで自動登録する](../completed/054_auto_register_invoke_arq_cron_without_arq_defs.md)
