# mine-py 側: fast-domain 取り込み作業指示書

作成日: 2026-03-18
対象: fast-domain の依存脆弱性対応取り込み

## 1. 目的

mine-py プロジェクトで fast-domain の最新 main を取り込み、依存更新を反映したうえで動作確認を行う。

今回 fast-domain 側で取り込まれた主な更新:
- FastAPI / Starlette 更新
- python-multipart 更新
- fastapi-users 更新
- Pillow 更新
- fastapi-users-db-sqlalchemy 追加

## 2. 変更影響（mine-py 側で確認が必要な点）

- fastapi-users 15 系により、DB アダプタ import パスが変更されている。
- mine-py 側で `fastapi_users.db` を直接 import している場合は修正が必要。
- API の挙動確認として、認証・ファイルアップロード・ファイル配信の smoke test を必ず実施する。

## 3. 事前確認

1. mine-py の作業ブランチを作成する。
2. Python バージョンが 3.12 系であることを確認する。
3. lock ファイルを更新してよいタイミングか確認する。

## 4. 作業手順

### Step A: fast-domain 参照先の更新

mine-py における fast-domain の取り込み方式に応じて、該当手順を実施する。

#### A-1) git submodule で管理している場合

```bash
git submodule update --remote <fast-domain-submodule-path>
git add <fast-domain-submodule-path>
```

#### A-2) Poetry の git/path 依存で管理している場合

```bash
poetry update fast-domain
```

必要に応じて依存指定を最新 main 参照へ更新する。

### Step B: 依存同期

```bash
poetry lock
poetry install
```

### Step C: import 互換性チェック

mine-py 内で旧 import が残っていないか確認する。

```bash
rg "fastapi_users\.db"
```

ヒットした場合は次へ置換する。
- 旧: `from fastapi_users.db import SQLAlchemyUserDatabase`
- 新: `from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase`

- 旧: `from fastapi_users.db import SQLAlchemyBaseUserTable`
- 新: `from fastapi_users_db_sqlalchemy import SQLAlchemyBaseUserTable`

### Step D: テストと起動確認

```bash
poetry run pytest
```

加えて以下の手動確認を実施する。
- 認証フロー（ログイン/トークン検証）
- アップロード処理（multipart）
- ファイル配信処理（Range request を含む）

## 5. 完了条件

- mine-py の lock/依存が更新済み
- `fastapi_users.db` の直接 import が残っていない
- 自動テストが成功
- 最低限の手動確認（認証・アップロード・配信）が成功

## 6. トラブル時の切り分け

1. 依存不整合の疑い
   - `poetry env info`
   - `poetry install --sync`

2. import エラーの疑い
   - `rg "fastapi_users\.db|fastapi_users_db_sqlalchemy"`

3. 監査再確認
   - `poetry run pip-audit`

## 7. PR テンプレート（mine-py 側）

タイトル例:
- chore: pull fast-domain security updates

説明例:
- fast-domain の脆弱性対応済み main を取り込み
- fastapi-users 15 系に合わせて import 互換性を確認
- lock 更新・テスト実行・smoke test 実施済み
