# Issue: auth test client の transaction dependency 対応

## ステータス
- **作成日**: 2026-03-28
- **優先度**: 高
- **複雑度**: 中

## 問題説明
`fast-domain` の auth testing helper は、consumer project が admin 限定 API を auth 前提へ移行するための標準入口として提供されている。

現状の [`create_auth_test_client()`](../../src/fast_domain/testing.py) は、次の dependency override を扱う。

- `get_user_db`
- `get_async_db_session`
- `get_db_session`

一方で、consumer project 側の write endpoint が `repom.database.get_db_transaction` を使っている場合、helper だけでは十分ではない。
実際に `mine-py` では `tests/conftest.py` で `get_db_transaction` を追加 override して吸収している。

この状態だと、auth testing helper は「認証付き route test の標準」としては有用だが、
transaction dependency を使う project では毎回 project 側で追加実装が必要になる。
複数の consumer project で同じ対応が必要になる可能性が高く、`fast-domain` 側で opt-in に吸収する価値がある。

## 期待される動作
- `create_auth_test_client(...)` が opt-in で transaction dependency override を扱える
- `auth_client_factory` / `auth_api_client` でも同じ拡張を自然に使える
- transaction dependency を使わない project では現行挙動を維持する
- guide に「どの dependency まで fast-domain helper が面倒を見るか」が明記される
- consumer project が `conftest.py` の独自 wrapper を最小化できる

## 設計方針
- `get_db_transaction` を常時自動 override するのではなく、opt-in で扱う
- project 固有 dependency を決め打ちしない
- `sync_db_session` を既に受けている設計と整合する形で API を追加する
- docs では「helper で吸収できるケース」と「project 側で override が必要なケース」を明確に分ける

## 実装計画
1. `create_auth_test_client(...)` の拡張案を整理する
2. transaction dependency を opt-in で受けられる API を追加する
3. `auth_client_factory` / `auth_api_client` の追従方法を決める
4. unit test を追加し、transaction dependency override の有無を検証する
5. testing guide / auth guide / consumer 向け資料に使い方と制約を追記する
6. `mine-py` のような consumer project が wrapper を削減できるか確認する

## 検討候補
- `transaction_dependency` を明示引数で受ける
- `sync_db_session` が与えられたときだけ、追加の dependency override を配列で渡せるようにする
- helper 本体は最小に保ち、factory 側だけで transaction override を受ける

現時点の第一候補は、`create_auth_test_client(...)` に optional な transaction dependency 指定を追加する案である。

## 進捗メモ
- [x] `create_auth_test_client(...)` に `transaction_dependency` を追加
- [x] `auth_client_factory` からも同じ指定を渡せるようにした
- [x] cleanup 時に extra dependency override を外せるようにした
- [x] unit test を追加して override / cleanup を検証した
- [x] auth guide / testing guide / consumer 向け資料を更新した

## 完了基準
- auth testing helper だけで `get_db_transaction` を使う write endpoint の test を構成できる
- transaction dependency を使わない既存 test が壊れない
- unit test で override の有無が検証されている
- docs に migration pattern が明記されている
- consumer project 側の `conftest.py` で重複 wrapper を減らせる

## 関連ドキュメント
- [Authentication Guide](../../guides/auth/README.md)
- [Testing Guide](../../guides/testing/README.md)
- [Issue #043](./043_auth_testing_standardization_for_consumer_projects.md)
- [mine-py 側のギャップメモ](C:\Users\jj\Desktop\workspace_main\projects\mine-py\docs\guides\tmp\fast_domain_testing_gap_for_consumer_admin_auth_2026-03-28.md)
