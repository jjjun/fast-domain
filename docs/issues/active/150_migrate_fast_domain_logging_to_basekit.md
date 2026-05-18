# Issue: fast-domain logging import を basekit 前提で整理する

## ステータス

- **作成日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 問題説明

`basekit` を導入し、`FastDomainConfig` は `basekit.config_hook.Config` を直接継承するようになった。一方で、fast-domain 内の logging はまだ `repom.logging.get_logger` を利用している。

`repom.logging` は当面互換 wrapper として残すが、fast-domain が repository / ORM 以外の共通基盤目的で `repom` に依存し続けると、今回の `basekit` 切り出しの責務分離が中途半端になる。

## 期待される動作

fast-domain の logging 利用方針が明確になっている。

- `repom.logging` を互換 API として使い続ける場合は、その理由と期限が docs にある
- `basekit.logging` に移行する場合は、logger namespace / default handler / SQLAlchemy logging の扱いが決まっている
- `fast_domain.logging` wrapper を再導入する場合は、issue #115 で削除した経緯と矛盾しない設計になっている

## 実装計画

1. `docs/guides/logging_guide.md` と `submod/repom/docs/guides/features/logging_guide.md` を確認する。
2. fast-domain 内の `from repom.logging import get_logger` 利用箇所を一覧化する。
3. 次のいずれかを決める。
   - `repom.logging` を短期互換として維持する
   - `basekit.logging.get_logger(..., logger_name="fast_domain", log_file_path=...)` に置き換える
   - thin wrapper を `fast_domain` 側に再導入する
4. 方針に沿って import / docs / tests を更新する。

## 完了基準

- fast-domain の logging import 方針が docs に明記されている
- 必要な import 置換または互換維持の判断が反映されている
- 関連 unit test が通る

## 関連ドキュメント

- [Issue #149](149_extract_shared_infra_to_standalone_package.md)
- [Logging Guide](../../guides/logging_guide.md)
- [Proposal #027](../../proposals/027_repom_adopt_basekit_shared_infra.md)
- [Proposal #028](../../proposals/028_mine_py_migrate_shared_infra_to_basekit.md)
