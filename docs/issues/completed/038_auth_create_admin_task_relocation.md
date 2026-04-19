# Issue #038: create_user スクリプトの auth 配下移設と Invoke タスク化

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 問題説明

初期管理者ユーザー作成ロジックが `src/fast_domain/scripts/create_user.py` にあり、
auth 機能の責務と分離されていた。また、運用導線が Poetry script `create-admin`
に依存しており、Invoke task discovery から利用できなかった。

## 実装内容

1. 初期管理者作成ロジックを `src/fast_domain/auth/scripts/create_admin.py` へ移設
2. Invoke タスクを `src/fast_domain/auth/tasks/auth.py` に追加
3. 公開名を `auth.create-admin` に統一
4. auth feature declaration に `fast_domain.auth.tasks` を追加
5. Poetry script `create-admin` を削除
6. 旧 `src/fast_domain/scripts/create_user.py` を削除
7. 関連テストとドキュメントを新構成へ更新

## 完了結果

- `poetry run invoke -l` に `auth.create-admin` が表示される
- 初期管理者作成の正規導線は Invoke に統一された
- 旧 `fast_domain.scripts.create_user` 参照は除去された
- auth 配下で script 層と task 層が分離された

## 検証

- `poetry run invoke -l`
- `poetry run pytest tests/unit_tests/test_config.py tests/unit_tests/invoke/test_loader.py tests/unit_tests/tasks/test_auth_tasks.py tests/integration_tests/test_create_admin_command.py --no-cov`

## 関連ドキュメント

- [docs/guides/auth/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/README.md)
- [docs/guides/auth/default_user_creation.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/default_user_creation.md)
- [docs/guides/feature/feature_declaration_guide.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/feature/feature_declaration_guide.md)
