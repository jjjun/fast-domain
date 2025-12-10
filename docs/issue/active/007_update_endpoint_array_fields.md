# Issue #007: update_endpoint に array_fields パラメータを追加

## ステータス
- **作成日**: 2025-12-09
- **優先度**: 中
- **複雑度**: 中
- **状態**: 提案段階

## 問題説明

現在、配列フィールド（`akas`, `genres` など）の更新には手動で特殊処理が必要です。

```python
# 現状: 手動で array_fields を指定
@update_endpoint(AniVideoItemRepository)
def update_ani_video_item(item_id: int, payload: AniVideoItemUpdate, result=None):
    instance = result.value
    update_model_fields(instance, payload, array_fields=["akas", "genres"])
    return instance
```

この方法では:
- 毎回 `array_fields` を手動指定
- コードが冗長
- 標準化されていない

## 期待される動作

`update_endpoint` デコレータに `array_fields` パラメータを追加し、配列フィールドの処理を標準化する。

```python
# 提案: デコレータで array_fields を指定
@update_endpoint(
    AniVideoItemRepository,
    array_fields=["akas", "genres"]
)
def update_ani_video_item(item_id: int, payload: AniVideoItemUpdate):
    pass  # 0コードで実装完了
```

## 実装計画

### Phase 1: デコレータの拡張

1. `update_endpoint()` に `array_fields` パラメータを追加
2. 内部で `update_model_fields()` に `array_fields` を渡す
3. 後方互換性を維持（`array_fields=None` がデフォルト）

**実装イメージ:**
```python
# fast_domain/decorators.py
def update_endpoint(repository_class, lookup_field="id", array_fields=None):
    def decorator(func):
        def wrapper(*args, **kwargs):
            # ... 既存の処理 ...
            
            # array_fields の特殊処理
            if array_fields:
                update_model_fields(instance, payload, array_fields=array_fields)
            else:
                update_model_fields(instance, payload)
            
            # ... 保存処理 ...
        return wrapper
    return decorator
```

### Phase 2: テスト実装

1. Unit Tests: `array_fields` パラメータの動作確認
2. Integration Tests: 実際の配列フィールド更新
3. 後方互換性テスト

### Phase 3: ドキュメント更新

1. `update_endpoint.md` の更新
2. サンプルコードの追加

## 完了基準

- [ ] `update_endpoint()` に `array_fields` パラメータを追加
- [ ] 内部で `update_model_fields()` に `array_fields` を渡す処理を実装
- [ ] 後方互換性を維持（既存コードが動作する）
- [ ] Unit Tests を追加
- [ ] Integration Tests を追加
- [ ] カバレッジを維持（76%以上）
- [ ] ドキュメントを更新
  - [ ] `docs/guides/decorators/update_endpoint.md`
- [ ] 実際のプロジェクト（mine-py）で動作確認

## 利点

1. **コード量削減**: 配列フィールド処理を手動で書かなくて良い
2. **標準化**: 配列フィールドの処理方法が統一される
3. **保守性向上**: デコレータで一元管理
4. **可読性向上**: 意図が明確になる

## 関連ドキュメント

- [update_endpoint Guide](../../guides/decorators/update_endpoint.md)
- [Decorators Guide](../../guides/decorators/README.md)

## 参考

現在の `update_model_fields()` の実装:
- `fast_domain/decorators.py` 内に存在
- `array_fields` パラメータを受け取れる
- 配列フィールドの特殊処理をサポート済み

---

**次のステップ**: 仕様を確定し、Phase 1 の実装に進む
