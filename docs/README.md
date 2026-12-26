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

## ベンチマークの記録

- [Invoke capture memory benchmark](benchmarks/invoke_capture_memory.md)

## Issue と cross-project proposal

issue と他プロジェクトへの proposal はローカル Markdown では管理しません。
`project = "fast-domain"` の issuekit API が正本です。Issue Markdown はローカルに保管しません。

- 手順の確認: `issuekit protocol --role <role>`
- 状態の確認: `issuekit info`, `issuekit queue`
- 他プロジェクトへの提案:
  `issuekit propose --to <project> --title <title> --body <body>`

proposal は対象プロジェクトの API 受信箱へ送ります。廃止済みの
`docs/proposals/` は再作成しないでください。

reviewer が commit する運用と、`issuekit setup check` が `.pre-commit-config.yaml` について出す報告の扱いは、[AGENTS.md](../AGENTS.md) の「4. issue の運用」を参照してください。
