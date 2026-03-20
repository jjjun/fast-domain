# mine-py 向け upload policy 統合メモ

作成日: 2026-03-20
対象: mine-py 側の config / service 実装担当

## 1. 目標

service 層では物理パスを決めず、`upload_kind` と `group` だけを宣言します。
物理保存先は中央ポリシーで解決します。

## 2. fast-domain 側の前提

fast-domain 側では次の責務分離を前提にしました。

- service が決めるもの
  - `upload_kind`
  - `group`
- 中央ポリシーが決めるもの
  - 実ディレクトリ
  - DB に保存する相対 path

## 3. `upload_kind` の意味

- `file`
  - 通常 file upload
  - 保存先は `uploads/files/<group>/...`
  - 返却 path / 保存 path は `files/<group>/...`
- `asset`
  - asset 登録ファイル
  - 保存先は `uploads/assets/<group>/...`
  - asset `storage_path` は `assets/<group>/...`

## 4. 既定 group の決め方

mine-py 側で既定 group を一元管理します。

例:

```python
DEFAULT_UPLOAD_GROUPS = {
    "ani_video": "anime",
    "ani_wiki": "anime",
    "ani_dani": "anime",
    "voicescript": "voicescript",
}
```

## 5. 推奨ルール

1. service 内に `"uploads/..."` をベタ書きしない
2. `category` のような暗黙文字列ルールに戻さない
3. group は原則として中央定義から取得する
4. 特殊ケースだけ override を許可する

## 6. 推奨フロー

### asset 作成

1. service は `upload_kind="asset"` を宣言する
2. group は既定値を参照し、必要時のみ override する
3. resolver が `uploads/assets/<group>/...` を返す
4. DB には `assets/<group>/...` を保存する

### 通常 file upload

1. service は `upload_kind="file"` を宣言する
2. group は既定値を参照し、必要時のみ override する
3. resolver が `uploads/files/<group>/...` を返す
4. メタデータには `files/<group>/...` を保存する

## 7. 実装時のチェックポイント

- asset と file が同じ directory に混ざらない
- group 未指定時は `general` または project の既定値へ落ちる
- purge / verify / serving が保存 path から逆算できる
- UI や API response からも `assets/...` / `files/...` が識別できる

## 8. 事前に決めておきたいこと

mine-py 側で実装に入る前に、次が決まっていると作業しやすいです。

1. ドメイン名から既定 group を引く場所
2. override を許可する呼び出し箇所
3. 通常 file upload の DB 管理対象テーブル
4. 実ファイル移動と DB 更新の実行順序
