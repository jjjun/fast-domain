# Issue: Invoke task 向け CLI parameter helper を追加する

## ステータス
- **作成日**: 2026-05-18
- **優先度**: 低
- **複雑度**: 低

## 問題説明
mine-py の domain task で、CLI option の小さな parser が重複している。

代表例:

- `parse_csv_values(raw: str | None) -> list[str]`
- `parse_csv_ints(raw: str | None) -> list[int]`
- `normalize_mode(mode, *, allowed_modes, label)`

これらは domain 固有処理ではなく、fast-domain の invoke / task 利用 project で共通化できる CLI validation helper である。新しい domain task を追加するたびに同じ parser をコピーすると、空値処理や mode 表記揺れの挙動が project ごとに drift しやすい。

## 期待される動作
fast-domain に Invoke task 用の小さな public helper module を追加する。

想定する公開先:

- `fast_domain.tasks.cli_helpers`

想定する helper:

- `parse_csv_values(raw: str | None) -> list[str]`
- `parse_csv_ints(raw: str | None) -> list[int]`
- `normalize_mode(mode: str, *, allowed_modes: set[str], label: str = "mode") -> str`

期待する挙動:

- `parse_csv_values(None)` は `[]`
- 空要素と whitespace-only 要素は除外する
- 各要素は `strip()` 済みで返す
- `parse_csv_ints()` は invalid integer を `ValueError` として返す
- `normalize_mode()` は `-` を `_` に変換し、小文字化して `allowed_modes` と照合する
- error message には元の入力値、label、利用可能 mode を含める

## 実装計画
1. `docs/guides/invoke/README.md` と現行 task package 構成を確認する。
2. `src/fast_domain/tasks/cli_helpers.py` を追加する。
3. unit test を `tests/unit_tests/tasks/` または既存の task/invoke test 配下に追加する。
4. invoke guide に consumer task からの利用例を短く追記する。

## 完了基準
- mine-py の `ani_dani` / `ani_niconico` task shared helper を置き換えられる。
- helper は invoke runtime や DB session に依存しない pure function である。
- CSV parsing と mode normalization の正常系 / 異常系 unit test がある。
- task discovery や feature declaration の挙動を変えない。

## 関連ドキュメント
- `docs/guides/invoke/README.md`
- `docs/guides/testing/README.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/047_fast_domain_task_cli_helpers.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_dani/tasks/_shared.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_niconico/tasks/_shared.py`
- `src/fast_domain/tasks/`
