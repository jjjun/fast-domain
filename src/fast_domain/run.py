"""Development entry point for running the FastAPI application with uvicorn."""
from __future__ import annotations

import os
from pathlib import Path
import uvicorn

from fast_domain.config import config as default_config
from fast_domain.logging_config import setup_logging


def main() -> None:
    """Launch the uvicorn development server."""
    # ロギング設定を初期化
    setup_logging(
        log_file_path=default_config.log_file_path,
        level=os.getenv("LOG_LEVEL", "INFO").upper(),  # 環境変数でログレベル制御
        console=True,  # コンソール出力も有効
    )

    # 開発環境かどうかを判定
    is_dev = os.getenv("EXEC_ENV", "dev") == "dev"

    # プロジェクトルートを取得
    project_root = Path(default_config.root_path)

    # 監視対象ディレクトリの候補
    reload_dir_candidates = [
        project_root / "src" / "fast_domain",  # fast-domain単体実行時
        project_root / "src",  # 親プロジェクトのsrcディレクトリ全体（ルーティング、モデルを含む）
    ]

    # 存在するディレクトリのみを監視対象にする
    reload_dirs = [str(d) for d in reload_dir_candidates if d.exists() and d.is_dir()]

    if is_dev:
        # 開発モード: ホットリロード有効
        uvicorn.run(
            "fast_domain:app",  # 文字列でインポートパス指定
            host="0.0.0.0",
            port=default_config.server_port,
            reload=True,
            reload_dirs=reload_dirs if reload_dirs else None,  # 空の場合はNone
        )
    else:
        # 本番モード: 通常起動
        from fast_domain import app
        # uvicorn.run(app, host="0.0.0.0", port=default_config.server_port)
        # note. 開発中のみ、本番環境でも開発の設定を使う
        uvicorn.run(
            "fast_domain:app",  # 文字列でインポートパス指定
            host="0.0.0.0",
            port=default_config.server_port,
            reload=True,
            reload_dirs=reload_dirs if reload_dirs else None,  # 空の場合はNone
        )


if __name__ == "__main__":
    main()
