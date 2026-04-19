# Proposal #002: `fast_domain.decorators` → `fast_domain.endpoints` 移行（mine-py 向け）

## Metadata

| Item | Value |
|------|---|
| ID | 002 |
| Target package | `mine-py` |
| Type | `migration` |
| Status | `draft` |
| Created | 2026-04-19 |
| Updated | 2026-04-19 |

---

## Summary

`fast-domain` のリポジトリ内で互換レイヤー `fast_domain.decorators` が削除されました。  
CRUD エンドポイントデコレータ (`list_endpoint`, `read_endpoint`, `create_endpoint`, `update_endpoint`, `delete_endpoint`) の実体は `fast_domain.endpoints` に移っています。

`mine-py` 側で `from fast_domain.decorators import ...` を使っている箇所をすべて  
`from fast_domain.endpoints import ...` に書き換える必要があります。

---

## Background

`fast_domain.decorators` はかつて CRUD デコレータの実体を持っていましたが、  
設計の整理に伴い実装が `fast_domain.endpoints` へ移行されました。  
移行後もしばらく互換 re-export として `decorators.py` を残していましたが、  
fast-domain issue #074 にて互換レイヤーの削除が完了しました（2026-04-19）。

---

## Current state and problem

### Current state（fast-domain 側）

- `fast_domain.decorators` モジュールは **削除済み**
- デコレータの実体は `fast_domain.endpoints` に存在する
- 公開シンボル: `list_endpoint`, `read_endpoint`, `create_endpoint`, `update_endpoint`, `delete_endpoint`

### Problem

- `mine-py` が `fast-domain` の新しいバージョンを取り込むと、  
  `from fast_domain.decorators import ...` が `ModuleNotFoundError` になる

---

## Proposed change

### Proposal

`mine-py` リポジトリ内のすべての `fast_domain.decorators` 参照を `fast_domain.endpoints` に置き換える。

```bash
# 対象ファイルの確認（mine-py リポジトリルートで実行）
grep -rn "fast_domain.decorators" .
```

変更パターンは以下の通り（シンボル名は変わらない）:

```python
# 変更前
from fast_domain.decorators import list_endpoint
from fast_domain.decorators import read_endpoint
from fast_domain.decorators import create_endpoint
from fast_domain.decorators import update_endpoint
from fast_domain.decorators import delete_endpoint

# 変更後
from fast_domain.endpoints import list_endpoint
from fast_domain.endpoints import read_endpoint
from fast_domain.endpoints import create_endpoint
from fast_domain.endpoints import update_endpoint
from fast_domain.endpoints import delete_endpoint
```

複数シンボルをまとめてインポートしている場合も同様:

```python
# 変更前
from fast_domain.decorators import list_endpoint, read_endpoint, create_endpoint

# 変更後
from fast_domain.endpoints import list_endpoint, read_endpoint, create_endpoint
```

### Non-goals

- デコレータの引数・挙動は変わらない（シグネチャ互換）
- `fast_domain.auth.decorators` (`require_auth`, `require_role`) は別モジュールのため変更不要

---

## Impact

### Impact on mine-py

- `fast_domain.decorators` を参照しているすべての `.py` ファイルのインポート行を更新する
- テストファイルも対象に含める
- ドキュメント・コメント内にコード例として記載がある場合も合わせて更新する

### Impact on fast-domain

- fast-domain 側の変更は完了済み。対応不要。

---

## Migration or rollout notes

1. `grep -rn "fast_domain.decorators" .` で対象ファイルを洗い出す
2. インポート行を `fast_domain.endpoints` に書き換える
3. テスト実行で確認する（シンボル名は変わらないため動作への影響はない）
4. fast-domain の新バージョンを取り込む前に対応を完了させることが望ましい
