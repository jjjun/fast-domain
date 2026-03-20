# mine-py 向け upload path / group 移行メモ

作成日: 2026-03-20
対象: mine-py 側で fast-domain の upload path 分離仕様へ追従する担当者

## 1. 今回の変更の要点

fast-domain 側で、通常 file upload と asset 登録ファイルの保存先を分離しました。

新しい物理配置:

```text
uploads/
  files/
    <group>/
  assets/
    <group>/
```

新しい DB 保存用相対 path:

- 通常 file upload: `files/<group>/...`
- asset 登録ファイル: `assets/<group>/...`

例:

- `files/anime/poster.png`
- `assets/anime/pv_001.mp4`

## 2. mine-py 側で行うこと

1. 各ドメインの既定 group を決める
2. 既存 DB の `storage_path` を新形式へ更新する
3. 実ファイルを新ディレクトリへ移動する
4. 切替後に fast-domain 側の新仕様だけを使う

今回の前提では、fast-domain 側で旧 path の後方互換は持ちません。

## 3. 既定 group の例

- `ani_video` -> `anime`
- `ani_wiki` -> `anime`
- `ani_dani` -> `anime`
- `voicescript` -> `voicescript`

この mapping は mine-py の `config_hook.py` またはその配下設定モジュールで一元管理する想定です。

## 4. 移行対象の整理

最低限、次を棚卸ししてください。

1. asset 管理テーブルで `storage_path` を持つレコード
2. 通常 file upload 用テーブルやメタデータ
3. 実ファイルの配置場所
4. どのドメインがどの group を使うべきか

## 5. path 変換ルール

### asset

旧:

```text
general/<filename>
audio/<filename>
video/<filename>
image/<filename>
```

新:

```text
assets/<group>/<filename>
```

注意:

- 旧 fast-domain 実装では asset 種別名が directory ではなく filename prefix にしか使われていないケースがあります
- そのため DB の `storage_path` と実ファイル配置を必ず実測確認してください

### file upload

旧:

```text
general/<filename>
```

新:

```text
files/<group>/<filename>
```

## 6. 推奨移行手順

1. 現行 DB の対象レコード一覧を出す
2. 対象ファイルの実在確認を行う
3. `old_path -> new_path` の対応表を作る
4. dry-run で差分一覧だけ出す
5. 実ファイルを移動する
6. DB の `storage_path` を更新する
7. アプリから read / purge / verify が通ることを確認する

## 7. dry-run で確認したい項目

- レコード件数
- ファイル存在有無
- 変換後 path の重複有無
- 変換後 directory の作成結果
- 失敗したファイル一覧

## 8. 切替後の確認

### asset

- asset detail API の `storage_path` が `assets/...` になっている
- purge が対象ファイルを削除できる
- verify が対象ファイルを解決できる

### file upload

- upload API の返却 path が `files/...` になっている
- file serving が新 path で配信できる

## 9. 注意点

1. fast-domain 側は旧 path を読みません
2. 切替前に DB とファイルの整合が取れている必要があります
3. 件数は少ない前提ですが、dry-run と結果確認ログは残してください
4. 物理ファイル移動と DB 更新の順序は不整合が起きないよう固定してください

## 10. 依頼事項

mine-py 側では、移行前に少なくとも次を共有してほしいです。

1. 対象レコード数
2. group mapping
3. `old_path -> new_path` の変換ルール
4. dry-run 結果
5. 本番移行手順
