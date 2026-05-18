# Issue: config_hook / logging などの共通基盤を独立パッケージとして公開する調査と方針策定

## ステータス
- **作成日**: 2026-05-18
- **優先度**: 中（実装は workspace 横断調整が必要なため段階的に進める）
- **複雑度**: 高（repom / fast-domain / mine-py の 3 パッケージを跨ぐ contract 変更）

## 背景

現状、`Config` 基底クラス・`CONFIG_HOOK` ローダ・日次ログ handler などの「ドメインに依存しない共通基盤」は repom リポジトリの中に同居している。

- [submod/repom/repom/_/config_hook.py](../../../submod/repom/repom/_/config_hook.py): `Config` dataclass・`load_hook_function` / `get_config_from_hook`・`ConfigHookLoadError`
- [submod/repom/repom/logging.py](../../../submod/repom/repom/logging.py): `DateNamedDailyFileHandler` / `make_timed_rotating_handler` / `get_logger` / SQLAlchemy logger 設定

これらは「Repository pattern + ORM ユーティリティ」という repom 本来の責務とは独立した、より低レイヤーの基盤コードである。にもかかわらず repom 配下に置かれているため、以下の歪みが発生している。

- fast-domain は repom を submod として抱え、`from repom.logging import get_logger` / `from repom._.config_hook import Config` を直接 import している（[src/fast_domain/config.py](../../../src/fast_domain/config.py) ほか）。
- mine-py の各 service / task も `from repom.logging import get_logger` を直接 import している（`src/domains/zoo_media/...`, `src/domains/ani_yt/...` ほか 10 ファイル以上）。
- issue [#114](../completed/114_repom_logging_migration.md) / [#115](../completed/115_remove_fast_domain_logging_wrapper.md) で「fast-domain 独自の logging wrapper を廃止し、repom logging を共通基盤として使う」方針に統一済み。
- issue [#137](../completed/137_consolidate_config_base_class_into_repom.md) で「fast-domain 側 `Config` 基底クラスを撤去し、repom 側に一本化」した。

つまり共通化方針自体はすでに「repom 側に集約する」として進行しているが、概念的には repom = ORM/Repository、共通基盤 = config_hook + logging で責務が異なる。共通基盤を独立パッケージ化することで、

1. repom 本体の責務を ORM/Repository に絞り込める
2. 共通基盤を ORM 非依存の他プロジェクト（例: 純粋な CLI ツール、非 SQLAlchemy 系の subproject）でも再利用できる
3. repom / fast-domain / mine-py のいずれの開発者にとっても「ここを直すと共通基盤が動く」という入口が明確になり、開発が楽になる

という効果が見込める、というのが本 issue の出発点である。

## 問題説明

### 何が問題か

共通基盤コードが repom リポジトリの内部に同居しているため、以下のような実害が発生している。

1. **責務境界の不明瞭さ**: `repom/_/config_hook.py` の `Config` は repom 固有の `RepomConfig` の親クラスでありながら、fast-domain / mine-py の `FastDomainConfig` / プロジェクト Config も同じ親を使う。"repom internal" と "shared base" の区別がリポジトリ構造に表れていない。
2. **共通基盤の修正が「repom の修正」として扱われる**: 例えば日次ログのファイル命名規則 (`<区分>_<YYYY-MM-DD>.log`) は proposal [#009](../../proposals/009_repom_logging_active_daily_file_handler.md) で repom リリースとして合意された。本来は ORM と無関係の改善だが、repom リリースに乗せる必要がある。
3. **upstream 依存の重さ**: ORM/Repository は不要だが config_hook の仕組みは欲しい、というプロジェクトでも repom 全体（SQLAlchemy / alembic / pydantic / inflect / dotenv 含む）を依存に取らざるを得ない。
4. **mine-py が submod 経由で repom と fast-domain を二重に抱える**: `mine-py/submod/fast-domain/submod/repom/...` という入れ子になっており、共通基盤の参照経路が長い。
5. **共通基盤の test が repom test suite に紛れる**: `submod/repom/tests/unit_tests/test_config_hook.py` / `test_logging.py` は repom の DB テストと同じ suite にある。

### 現行の依存関係（調査結果）

| 共通基盤モジュール | 直接依存先 | repom 内部依存 |
|---|---|---|
| `repom/_/config_hook.py` | `dotenv`, stdlib (`os`, `shutil`, `importlib`, `pathlib`, `time`, `dataclasses`, `typing`) | なし |
| `repom/logging.py` | stdlib (`logging`, `datetime`, `pathlib`) | `from repom.config import config`（runtime late import）|

→ `_/config_hook.py` は外部依存が dotenv のみで、独立パッケージ化に技術的な障壁はない。
→ `logging.py` は `repom.config` を runtime import しているが、これは「config から `log_file_path` と `enable_sqlalchemy_echo` を読む」という結合のみ。これは「Config protocol を共通基盤側で定義し、consumer が config を渡す」形に整理できる。

### consumer 側の利用箇所

#### fast-domain

- [src/fast_domain/config.py](../../../src/fast_domain/config.py): `from repom._.config_hook import Config, get_config_from_hook`
- [src/fast_domain/info/service.py](../../../src/fast_domain/info/service.py), [src/fast_domain/invoke/service.py](../../../src/fast_domain/invoke/service.py), [src/fast_domain/invoke/api/routes.py](../../../src/fast_domain/invoke/api/routes.py), [src/fast_domain/invoke/registry.py](../../../src/fast_domain/invoke/registry.py), [src/fast_domain/routes.py](../../../src/fast_domain/routes.py), [src/fast_domain/__init__.py](../../../src/fast_domain/__init__.py): `from repom.logging import get_logger`

#### mine-py

- `src/mine_py/config.py`, `src/_/ConfigHook.py`: config_hook 系
- `src/_/SlackClient.py`, `src/domains/ani_niconico/services/...`, `src/domains/ani_yt/services/...`, `src/domains/ani_wiki/services/...`, `src/domains/zoo_media/services/...`, `src/domains/zoo_media/api/zoo_media_routes.py`, `src/domains/zoo_media/tasks/zoo_media.py`: `from repom.logging import get_logger`

#### repom 自身

- `repom/config.py`, `repom/database.py`, `repom/utility.py`, `repom/scripts/db_*.py` などが `repom.logging` / `repom._.config_hook` を内部利用

## 期待される動作

共通基盤を独立パッケージとして github 上に公開し、repom / fast-domain / mine-py の 3 パッケージはこの独立パッケージに依存する形にする。

### パッケージ名（候補）

仮称: `py-base-config` / `py-runtime-base` / `shared-base` などプロジェクト群の命名規則に合わせて検討する。本 issue の調査フェーズで決定する。

### スコープ（第一弾）

最小スコープとして以下を切り出す:

1. `Config` dataclass（`exec_env`, `auto_create_dirs`, `data_path`, `log_path`, `log_file`, `log_file_path`, `init()`, `cleanup()`, `clone()`）
2. `ConfigHookLoadError` / `load_hook_function` / `get_config_from_hook`
3. `DateNamedDailyFileHandler` / `make_timed_rotating_handler`
4. `get_logger`（ただし「consumer が `log_file_path` を渡す」形に refactor し、`repom.config` への暗黙参照を解除する）
5. SQLAlchemy logger 設定 helper（`enable_sqlalchemy_echo` / `sqlalchemy_echo_level` を引数で受け取る形へ）

### スコープ外（第一弾では含めない）

- Postgres / pgAdmin / Redis container config（これは repom の責務に残す。ただし将来切り出す可能性は残す）
- repository pattern / ORM / alembic 関連（repom 本体に残す）
- fast-domain 固有の `config_hooks/assets.py` 等の apply helper（fast-domain 内に残す）

## 実装計画

### Phase 1: 調査・設計フェーズ（本 issue）

1. **共通基盤の境界を確定**
   - 上記「スコープ（第一弾）」に挙げた API を実際に切り出した場合の interface 設計を起こす
   - `get_logger` の `repom.config` への暗黙依存を、`configure_logging(log_file_path, sqlalchemy_echo=...)` のような明示的初期化関数に置き換える方針案を作る
2. **パッケージ名 / GitHub 公開方針の決定**
   - github 上の repository 名・PyPI 公開有無・private/public・ライセンスを決める
   - mine-py workspace 上での配置方法（submod / uv workspace member / PyPI package）を決める
3. **proposals 起票**
   - repom 向け proposal: 「共通基盤の切り出しに伴う repom 側の変更点」（`repom._.config_hook` / `repom.logging` を新パッケージへ移動し、repom はそれを依存として再 export）
   - mine-py 向け proposal: 「`from repom.logging` → `from <new_pkg>.logging` へ全 import を移行」

### Phase 2: 実装フェーズ（別 issue 化）

1. 新パッケージリポジトリの作成と初版リリース
2. repom 側で新パッケージを依存に加え、`repom._.config_hook` と `repom.logging` を新パッケージへの薄い re-export に置き換え（後方互換のため一定期間維持）
3. fast-domain 側の import を `repom.*` から `<new_pkg>.*` に切り替え
4. mine-py 側の import を `repom.*` から `<new_pkg>.*` に切り替え
5. 後方互換 re-export の削除タイミングを別 issue で扱う

## 完了基準（本 issue = Phase 1）

- 切り出し対象 API の interface 設計が `docs/proposals/` の新規 proposal として文書化されている
- パッケージ名・公開方針（GitHub repo 名 / public-private / PyPI 公開有無）が決定し、proposal に記載されている
- repom 向け / mine-py 向け proposal が起票されている
- Phase 2 で扱う具体的な移行作業の issue（fast-domain 側）が active に切り出されている
- `get_logger` の `repom.config` 依存を解除する具体的な refactor 案がある

## 関連 issue / proposals

- [#114 repom logging handler migration](../completed/114_repom_logging_migration.md)
- [#115 remove fast-domain logging wrapper](../completed/115_remove_fast_domain_logging_wrapper.md)
- [#137 Config 基底クラスを repom 側に一本化する](../completed/137_consolidate_config_base_class_into_repom.md)
- [proposal #009 repom logging active daily file handler](../../proposals/009_repom_logging_active_daily_file_handler.md)
- [proposal #022 repom remove unused imports in config_hook](../../proposals/022_repom_remove_unused_imports_in_config_hook.md)

## 関連ドキュメント

- [docs/guides/config_hook.md](../../guides/config_hook.md)
- [docs/guides/logging_guide.md](../../guides/logging_guide.md)
- [submod/repom/repom/_/config_hook.py](../../../submod/repom/repom/_/config_hook.py)
- [submod/repom/repom/logging.py](../../../submod/repom/repom/logging.py)
