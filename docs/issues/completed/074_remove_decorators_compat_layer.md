# Issue: `fast_domain.decorators` 互換レイヤーの削除

## ステータス
- **作成日**: 2026-04-19
- **優先度**: 中
- **複雑度**: 低

## 問題説明

`src/fast_domain/decorators.py` は、実装が `fast_domain.endpoints` へ移行した後も  
後方互換性のために残された re-export ファイルです。  
不要な互換レイヤーを削除してリポジトリを整理するため、  
`fast_domain.decorators` を参照している全箇所を `fast_domain.endpoints` へ書き換え、  
その後 `decorators.py` 本体を削除します。

## 期待される動作

- `from fast_domain.decorators import ...` の参照がリポジトリ内に存在しない
- `src/fast_domain/decorators.py` が削除されている
- テスト・guides・src すべてが `fast_domain.endpoints` からインポートしている

## 変更対象ファイル一覧

### src（実装ファイル）
| ファイル | 変更内容 |
|---|---|
| `src/fast_domain/invoke/api/routes.py` | `fast_domain.decorators` → `fast_domain.endpoints` |
| `src/fast_domain/assets/api/routes.py` | `fast_domain.decorators` → `fast_domain.endpoints` |
| `src/fast_domain/auth/__init__.py` | docstring 内サンプルコードを更新 |
| `src/fast_domain/logging.py` | docstring 内サンプルコードを更新 |

### tests
| ファイル | 変更内容 |
|---|---|
| `tests/integration_tests/test_auth_decorator_crud_integration.py` | `fast_domain.decorators` → `fast_domain.endpoints` |
| `tests/integration_tests/test_repository_pattern_a.py` | `fast_domain.decorators` → `fast_domain.endpoints`（2 箇所） |

### docs/guides
| ファイル | 変更内容 |
|---|---|
| `docs/guides/decorators/README.md` | コード例を更新 |
| `docs/guides/decorators/list_endpoint.md` | コード例を更新（2 箇所） |
| `docs/guides/decorators/read_endpoint.md` | コード例を更新（2 箇所） |
| `docs/guides/decorators/create_endpoint.md` | コード例を更新（2 箇所） |
| `docs/guides/decorators/update_endpoint.md` | コード例を更新（2 箇所） |
| `docs/guides/decorators/delete_endpoint.md` | コード例を更新（2 箇所） |
| `docs/guides/async_support_guide.md` | コード例を更新（2 箇所） |
| `docs/guides/repository_pattern_guide.md` | コード例を更新 |
| `docs/guides/logging_guide.md` | コード例を更新 |

### 削除
- `src/fast_domain/decorators.py`

## 実装計画

1. src 実装ファイルのインポートを修正
2. tests のインポートを修正
3. docs/guides のコード例を修正
4. `src/fast_domain/decorators.py` を削除
5. テスト実行で確認
