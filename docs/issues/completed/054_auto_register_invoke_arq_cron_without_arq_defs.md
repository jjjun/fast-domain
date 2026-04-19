# Issue: invoke task の `arq_cron` を `arq_defs.py` なしで自動登録する
## ステータス
- **作成日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed
- **最終更新**: 2026-03-29

## 背景
現行の Arq worker build は `config.get_arq_definition_packages()` で解決した
`*.arq_defs` を読み込み、各 module の `register_arq(registry)` だけを通して
job / cron を集約する。

このため invoke task に `@task(..., arq_cron={...})` を付けても、
それだけでは worker に cron として載らない。
実際には各 task package 配下の `arq_defs.py` で
`register_invoke_task_crons(registry, package_names=[...])` を呼ぶ必要がある。

この構成は extension point としては明示的だが、ユーザ体験としては冗長である。
定期実行したい invoke task に decorator を付けたのに、
別ファイルで bridge を書かないと動かないのは直感に反する。

## 目的
- invoke task の `arq_cron` は worker build 時に自動登録する
- ユーザーは `@task(..., arq_cron={...})` だけで cron 登録できる
- 既存の `arq_defs.py` は通常 Arq job / 特殊 cron の登録点として残す
- 旧来の手動 bridge 方式には互換を残さない

## 方針
1. `build_registry()` 内で `arq_defs` 読み込み後に、
   `config.get_task_packages()` を対象として
   `register_invoke_task_crons(registry, package_names=...)` を自動実行する
2. `src/fast_domain/tasks/arq_defs.py` と
   `src/fast_domain/assets/tasks/arq_defs.py` から
   invoke cron bridge 呼び出しを削除する
3. guide を「`arq_cron` は自動登録」として更新する
4. `arq_defs.py` での手動 bridge を前提にした説明は削除する

## 非互換変更
- worker は全 task package を自動走査し、
  `arq_cron` を持つ invoke task を無条件で cron 登録する
- `arq_defs.py` で `register_invoke_task_crons(...)` を明示的に呼び続けると
  duplicate registration として fail-fast になる
- 後方互換レイヤや deprecation 期間は設けない

## 実装観点
1. worker builder での自動 bridge 追加
2. built-in `arq_defs.py` の整理
3. worker builder / invoke bridge の unit test 更新
4. invoke cron 実行の integration test 維持確認
5. Arq guide / registry guide の更新

## 完了条件
- `@task(..., arq_cron=...)` だけで worker に cron が載る
- built-in assets / tasks の cron が `arq_defs.py` の手動 bridge なしで登録される
- guide が新しい正準導線に一致している
- 関連 unit / integration test が通る

## 関連ドキュメント
- [Arq Guide](../../guides/arq/README.md)
- [Arq Integration](../../guides/arq/arq_integration.md)
- [Arq Registry / `arq_defs` Guide](../../guides/arq/arq_registry_and_defs.md)
- [Testing Guide](../../guides/testing/README.md)
