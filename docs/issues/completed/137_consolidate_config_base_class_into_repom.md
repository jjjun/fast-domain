# Issue: Config 基底クラスを repom 側に一本化する

## ステータス
- **作成日**: 2026-05-17
- **優先度**: 低（影響範囲が広いため、関連 issue #133〜#136 を先に消化してから着手する）
- **複雑度**: 高（fast-domain 単独ではなく mine-py workspace の 6 パッケージを跨ぐ調整が必要）

## 問題説明

fast-domain と repom の双方が、ほぼ同一の `Config` 基底クラスと `load_hook_function` / `get_config_from_hook` ヘルパーを実装している。

- fast-domain: [src/fast_domain/_/config_hook.py](../../../src/fast_domain/_/config_hook.py)
- repom: `repom/_/config_hook.py`

両者は元々同一実装だったが、ファイル比較した結果すでにドリフトしている:

| 項目 | fast-domain 側 | repom 側 |
|------|----------------|----------|
| `ConfigHookLoadError` 例外 | ✅ 定義あり（import 失敗・関数欠落・callable でない場合に raise） | ❌ なし（`print()` で警告し `None` を返す） |
| `_ensure_path_exists` の空文字スキップ | ❌ なし | ✅ `if not p: continue` あり |
| `log_path` / `log_file` / `log_file_path` properties | ❌ なし | ✅ あり（日次ログ handler が参照） |
| `init()` での log_path 自動作成 | ❌ なし | ✅ あり |

`FastDomainConfig` は `fast_domain._.config_hook.Config` を、`RepomConfig` は `repom._.config_hook.Config` を、それぞれ別の基底クラスとして継承している状態。

### 影響

- 同一概念に対する実装が 2 箇所に存在し、片方を直しても他方には反映されない（実際にすでにドリフト）。
- fast-domain 側の `ConfigHookLoadError` による hard-fail の改善が、repom 側には存在しない。
- repom 側の log_path / log_file プロパティを fast-domain で使うには、fast-domain 側にも同じプロパティを足す必要がある。

## 期待される動作

`repom._.config_hook.Config` を唯一の基底クラスとし、fast-domain はそれを継承して使う。

- `fast_domain._.config_hook.Config` を撤去する。
- `FastDomainConfig` は `repom._.config_hook.Config` を継承する。
- `ConfigHookLoadError` と hard-fail 挙動を repom 側に取り込む（warnings + None 返しを廃止）。

ハードフェイル化は破壊的変更を伴うため、repom 側 proposal で合意してから実施する。

## 実装計画

1. repom 側 proposal を起票し、以下の合意を得る:
   - `ConfigHookLoadError` 例外の追加
   - `load_hook_function` / `get_config_from_hook` の hard-fail 化（既存の warnings + None 返しから移行）
   - `_ensure_path_exists` の空文字スキップ追加（fast-domain 側差分を吸収）
2. repom 側変更がリリースされた後、fast-domain 側で:
   - [src/fast_domain/_/config_hook.py](../../../src/fast_domain/_/config_hook.py) を削除
   - [src/fast_domain/config.py](../../../src/fast_domain/config.py) の `from fast_domain._.config_hook import Config, get_config_from_hook` を `from repom._.config_hook import Config, get_config_from_hook` に置換
   - 撤去に伴う import の追従（`_` package の `__init__` 等）
3. 既存テストが green であることを確認:
   - `uv run pytest tests/unit_tests`
   - `uv run pytest tests/feature/config`
4. proposal #022（`repom/config_hook.py` の未使用 import 除去）と合流させると効率が良い

## 完了基準

- `fast_domain._.config_hook` モジュールが存在しない
- `FastDomainConfig` が `repom._.config_hook.Config` を直接継承している
- `ConfigHookLoadError` が repom 側で定義されており、fast-domain からは `from repom._.config_hook import ConfigHookLoadError` で参照できる
- CONFIG_HOOK 失敗時に hard-fail することが既存テストで確認できる
- `uv run pytest` が green

---

## 補足調査: mine-py 側の影響（2026-05-17 追記）

fast-domain を利用している `C:\Users\jj\Desktop\workspace_main\projects\mine-py` 側でも同じ Config 仕組みを使っているため、本 issue の着手前に下記の論点を整理しておく必要がある。 fast-domain 単独で `_/config_hook.py` を撤去するだけでは済まず、 mine-py workspace 全体の方針決定が前提となる。

### 1. mine-py には *第 4 の* `Config` 系統がある

[mine-py の `src/_/ConfigHook.py`](../../../../mine-py/src/_/ConfigHook.py) に独立した `Config` / `load_hook_function` / `get_config_from_hook` が定義されており、 fast-domain / repom のいずれとも異なるもう 1 系統。

| 項目 | mine-py `src/_/ConfigHook.py::Config` |
|------|----------------------------------------|
| `ConfigHookLoadError` | ❌ なし（`print()` で警告して `None` フォールバック） |
| `_ensure_path_exists` の空文字スキップ | ❌ なし |
| `log_path` / `log_file` / `log_file_path` | ❌ なし |
| その他 | `_data_path` field と `_get_or_default` メソッドの間に空行が無い軽微なフォーマット差異 |

これにより、 **同等実装が 4 系統存在しドリフトが進行している**: `repom._` / `fast_domain._` / `mine-py src/_` / mine-py 内 submod 個別コピー。

### 2. mine-py の `_/ConfigHook.py` は 6 パッケージで共有されている

`from _.ConfigHook import Config, get_config_from_hook` を使っているのは:

- [mine-py src/mine_py/config.py](../../../../mine-py/src/mine_py/config.py)
- [mine-py submod/sample/sample/config.py](../../../../mine-py/submod/sample/sample/config.py)
- [mine-py submod/py_anime/src/py_anime/config.py](../../../../mine-py/submod/py_anime/src/py_anime/config.py)
- [mine-py submod/py_cr_wrapper/py_cr_wrapper/config.py](../../../../mine-py/submod/py_cr_wrapper/py_cr_wrapper/config.py)
- [mine-py submod/py_file_loader/py_file_loader/config.py](../../../../mine-py/submod/py_file_loader/py_file_loader/config.py)
- [mine-py submod/py_ps/py_ps/config.py](../../../../mine-py/submod/py_ps/py_ps/config.py)

このうち `py_ps` / `py_anime` / `sample` などは `pyproject.toml` で repom に依存していない。 **「全部 repom の Config に統合」というシンプルな解決ができない** ことを意味する: これらに repom 依存を増やすのは過剰。

### 3. py_cr_wrapper 内に未使用の重複コピーがある

[mine-py submod/py_cr_wrapper/py_cr_wrapper/_/ConfigHook.py](../../../../mine-py/submod/py_cr_wrapper/py_cr_wrapper/_/ConfigHook.py) には `log_path` 付きの **新しい** Config が入っている。が、 py_cr_wrapper の `config.py` 自身は `from _.ConfigHook`（トップレベル `_`）で読み込むため、 mine-py ワークスペース下ではこの newer 版は実質デッドコード。**workspace 内ですらバージョン分裂が起きている**。

### 4. CONFIG_HOOK の hard-fail 化の影響

mine-py の `.env` は:

```
CONFIG_HOOK=mine_py.config_hook:hook_config
```

mine-py の hook は **1 つのフック関数で 7 種の Config をクラス名 dispatch している** ([mine-py src/mine_py/config_hook.py:59-134](../../../../mine-py/src/mine_py/config_hook.py#L59-L134))。本 issue で `get_config_from_hook` を hard-fail に変更すると:

- これまで `print("Warning: ...")` で握り潰されていた CONFIG_HOOK のタイポ・モジュール欠落が、起動時に例外で落ちるようになる（**改善**）
- ただし fast-domain / repom / mine-py の 3 系統が同じフックを呼ぶため、片方の変更で起動全体が止まる可能性がある（**運用上の意識合わせが必要**）

### 5. `config.init()` が二重呼ばれ

mine-py の hook は最終行で `config.init()` を呼ぶ（[mine-py src/mine_py/config_hook.py:136](../../../../mine-py/src/mine_py/config_hook.py#L136)）が、 `repom/config.py` と `fast_domain/config.py` は **`get_config_from_hook` の後ろで再度 `config.init()` を呼ぶ**。

→ RepomConfig と FastDomainConfig は `init()` が 2 回走る。

現状は `Path.mkdir(parents=True, exist_ok=True)` でべき等なので無害だが:

- 将来 `init()` でログハンドラ初期化など副作用のある処理を入れると壊れる
- 本 issue で `log_path` 自動作成が repom Config から fast-domain にも降ってくると、二重 mkdir のログがうるさくなる程度

**推奨**: mine-py 側の `config.init()` は hook 内で呼ばず、各プロジェクトの `config.py` 側に責務を戻す。これは mine-py 単体で完結する修正。

### 6. クラス名ベースの dispatch は本 issue を生き残る

[mine-py src/mine_py/config_hook.py](../../../../mine-py/src/mine_py/config_hook.py) は `type(config).__name__ == "FastDomainConfig"` で分岐している。 本 issue で `FastDomainConfig` の親クラスが `repom._.config_hook.Config` に変わってもクラス**名**は変わらないので、ここは壊れない。 ✅

### 7. ベース Config に新フィールドが増えた場合の挙動

mine-py の hook は RepomConfig 分岐で `config.log_path = ...` / `config.log_file = ...` を **直接 setter にアクセス**している（[mine-py src/mine_py/config_hook.py:67-68](../../../../mine-py/src/mine_py/config_hook.py#L67-L68)）。

`log_path` は現在 repom の Config にしかない。 **MinePyConfig 自身は `_/ConfigHook.py` の旧 Config を継承しているので `log_path` を持たない**。 MinePyConfig 分岐では `log_path` を触っていないため現状は OK。

→ 本 issue の対応として *MinePyConfig も含めた workspace 全体に log_path を欲しいなら* mine-py の `_/ConfigHook.py` を更新する必要がある。

### mine-py 側で起こすべき issue（着手前の前提条件）

本 issue を実施する前に、 mine-py 側で次の 3 つの方針を確定させる。

1. **`mine-py src/_/ConfigHook.py` を repom 系の Config と同期させる** （hard-fail / log_path / 空文字スキップ）。 repom を依存に持たないサブプロジェクト用に「repom の Config を真とし、 mine-py の `_` 配下にミラーする」 OR 「素直に repom Config を流用する（ py_ps 等のサブモジュールに repom 依存を追加）」のいずれを採るか確定する。
2. **hook 内の `config.init()` を撤去**し、各 `*/config.py` に init 責務を戻す（二重 init の解消）。
3. **py_cr_wrapper 内のデッド Config コピー削除**（workspace 内バージョン分裂の解消）。

これらは mine-py 側 `docs/issues/active/` に起票する形が望ましい（本 issue から相互参照する）。

### 段階的着手の推奨順

1. mine-py 側で上記 1〜3 の方針合意
2. repom 側 proposal 起票（`docs/proposals/025_repom_consolidate_config_base_class.md`）
3. repom 側で `ConfigHookLoadError` / `_ensure_path_exists` 空文字スキップ / hard-fail を取り込み
4. fast-domain `src/fast_domain/_/config_hook.py` を撤去し repom 系へ切り替え
5. mine-py 側の `_/ConfigHook.py` を repom 系と同期、 hook 内 `config.init()` 撤去、 py_cr_wrapper デッドコピー削除

## 関連ドキュメント

- fast-domain: [src/fast_domain/_/config_hook.py](../../../src/fast_domain/_/config_hook.py)
- fast-domain: [src/fast_domain/config.py](../../../src/fast_domain/config.py)
- repom 既存 proposal: [docs/proposals/022_repom_remove_unused_imports_in_config_hook.md](../../proposals/022_repom_remove_unused_imports_in_config_hook.md)
- 起票予定 proposal: `docs/proposals/025_repom_consolidate_config_base_class.md`
- mine-py: [src/_/ConfigHook.py](../../../../mine-py/src/_/ConfigHook.py)
- mine-py: [src/mine_py/config_hook.py](../../../../mine-py/src/mine_py/config_hook.py)
- mine-py: [src/mine_py/config.py](../../../../mine-py/src/mine_py/config.py)
- mine-py submod (要 ConfigHook 同期確認):
  - [submod/sample/sample/config.py](../../../../mine-py/submod/sample/sample/config.py)
  - [submod/py_anime/src/py_anime/config.py](../../../../mine-py/submod/py_anime/src/py_anime/config.py)
  - [submod/py_cr_wrapper/py_cr_wrapper/config.py](../../../../mine-py/submod/py_cr_wrapper/py_cr_wrapper/config.py)
  - [submod/py_file_loader/py_file_loader/config.py](../../../../mine-py/submod/py_file_loader/py_file_loader/config.py)
  - [submod/py_ps/py_ps/config.py](../../../../mine-py/submod/py_ps/py_ps/config.py)

---

## 完了メモ（2026-05-18）

- repom 側で `repom._.config_hook.Config` に `ConfigHookLoadError`、CONFIG_HOOK hard-fail、`log_path` / `log_file` / `log_file_path` を集約済み。
- fast-domain 側は `src/fast_domain/config.py` で `repom._.config_hook` から `Config` / `get_config_from_hook` を import するよう変更済み。
- fast-domain 側の重複実装 `src/fast_domain/_/config_hook.py` は削除済み。
- mine-py 側も repom 実装を取り込む提案と対応が進んでおり、この issue の fast-domain 側完了条件を満たした。
- 検証:
  - `uv run pytest tests/unit_tests/test_config_hook_standalone.py -q`
  - `uv run pytest tests/unit_tests -q`
  - `uv run pytest -q`
  - `tests/feature/config` は存在しないため未実行。
