# Documentation - fast-domain

fast-domain の実装事実と推奨運用は
[Guides index](guides/README.md) に集約しています。設定名、feature 構成、
テスト方針を確認するときは、対象 feature の guide と現行実装を参照してください。

## 主な入口

- [Guides index](guides/README.md)
- [Testing guide](guides/testing/README.md)
- [Config hook guide](guides/config_hook.md)
- [Feature declaration guide](guides/feature/feature_declaration_guide.md)
- [Production guide](guides/production.md)

feature 別の auth、invoke、arq、assets、info、files、AI (MCP) や、CRUD
decorator の資料は Guides index からたどれます。共通基盤の仕様をこの
ディレクトリへ複製せず、basekit や repom が所有する内容は各プロジェクトの正本を
参照してください。

## Issue と cross-project proposal

issue と他プロジェクトへの proposal はローカル Markdown では管理しません。
`project = "fast-domain"` の issuekit API が正本です。Issue Markdown はローカルに保管せず、
`docs/issues/README.md` は issuekit scaffold のみです。

- 手順の確認: `issuekit protocol --role <role>`
- 状態の確認: `issuekit info`, `issuekit queue`
- 他プロジェクトへの提案:
  `issuekit propose --to <project> --title <title> --body <body>`

proposal は対象プロジェクトの API 受信箱へ送ります。廃止済みの
`docs/proposals/` は再作成しないでください。実装者の未ステージ変更を reviewer が commit する運用のため、
author-guard hook は意図的に導入していません。そのため `issuekit setup check` は
`.pre-commit-config.yaml` を `[STALE]` と報告します。
