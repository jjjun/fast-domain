# fast-domain Files Config 移行指示書

## 概要

fast-domain 側で、ファイルアップロード関連の設定は `FastDomainConfig` 直下から `config.files` 配下に移動されました。

変更前:

- `config.upload_path`
- `config.upload_general_path`

変更後:

- `config.files.upload_path`
- `config.files.upload_general_path`

あわせて、fast-domain 内部の旧 `FileUploadConfig` は廃止されています。

## 利用側プロジェクトで修正が必要な箇所

### 1. config hook

利用側の `CONFIG_HOOK` で次のような設定をしている場合は修正してください。

変更前:

```python
def hook_config(config):
    config.upload_path = "/app/data/uploads"
    config.upload_general_path = "/app/data/uploads/general"
    return config
```

変更後:

```python
def hook_config(config):
    config.files.upload_path = "/app/data/uploads"
    config.files.upload_general_path = "/app/data/uploads/general"
    return config
```

`upload_general_path` を明示しない場合は、`upload_path + "/general"` が既定値として解決されます。

### 2. アプリケーションコード

利用側コードで `fast_domain.config.config` を参照している箇所を修正してください。

変更前:

```python
from fast_domain.config import config

path = config.upload_path
general_path = config.upload_general_path
```

変更後:

```python
from fast_domain.config import config

path = config.files.upload_path or config.files.resolve_upload_path(config.data_path)
general_path = (
    config.files.upload_general_path
    or config.files.resolve_upload_general_path(config.data_path)
)
```

実運用上は `resolve_*` を使う方が安全です。未設定時の既定値解決まで含められるためです。

### 3. テストコード

モンキーパッチや fixture で upload path を差し替えている場合は修正してください。

変更前:

```python
from fast_domain.config import config

config.upload_path = str(tmp_path / "uploads")
```

変更後:

```python
from fast_domain.config import config

config.files.upload_path = str(tmp_path / "uploads")
config.files.upload_general_path = str(tmp_path / "uploads" / "general")
```

### 4. 旧 `FileUploadConfig` 参照

以下のような参照は削除または置換してください。

変更前:

```python
from fast_domain.files import FileUploadConfig
```

この API は廃止されています。利用側で upload path を知りたい場合は `fast_domain.config.config.files` を参照してください。

## まず検索してほしい文字列

利用側リポジトリで次を検索してください。

- `upload_path`
- `upload_general_path`
- `FileUploadConfig`
- `set_data_root`
- `reset_data_root`

このうち fast-domain の files 設定に関係するものは基本的に修正対象です。

## 推奨する置換方針

### 単純な設定参照

- `config.upload_path` → `config.files.upload_path`
- `config.upload_general_path` → `config.files.upload_general_path`

### 既定値込みで使う参照

- `config.upload_path` → `config.files.resolve_upload_path(config.data_path)`
- `config.upload_general_path` → `config.files.resolve_upload_general_path(config.data_path)`

## 注意点

### 1. `config.files.upload_path` は `None` の可能性がある

未設定時は `resolve_upload_path(config.data_path)` を使ってください。

### 2. `config.files.upload_general_path` も `None` の可能性がある

未設定時は `resolve_upload_general_path(config.data_path)` を使ってください。

### 3. `config.py` だけを見て最終値を判断しない

利用側が `CONFIG_HOOK` で上書きしている場合があります。最終設定は hook 適用後です。

## 動作確認項目

修正後は少なくとも以下を確認してください。

1. アプリ起動時に upload ディレクトリが期待通りに生成されること
2. ファイルアップロード API が成功すること
3. アップロード済みファイルの配信が成功すること
4. assets 機能を使っている場合、画像・音声・動画アセット作成が成功すること
5. purge や cleanup でアップロードディレクトリ参照が壊れていないこと

## fast-domain 側で完了している変更

fast-domain 本体では次の変更が完了しています。

- `FastDomainConfig.files: FileConfig` を追加
- `FastDomainConfig.upload_path` を削除
- `FastDomainConfig.upload_general_path` を削除
- `FileUploadConfig` を廃止
- files / assets / tests を `config.files.*` ベースへ移行

そのため、利用側で旧 API を使い続けると import error または attribute error になります。
