"""Integration Tests for Arq Redis lifecycle."""

import subprocess
from pathlib import Path
import pytest


@pytest.mark.skip(reason="Requires Docker Desktop running and proper environment setup")
class TestArqRedisLifecycle:
    """Arq Redis ライフサイクル統合テスト（実際の invoke コマンド実行）

    注※: このテストは Docker Desktop が起動している環境でのみ実行可能です。
    手動で以下を実行して確認してください：

    ```bash
    poetry run invoke redis.generate    # docker-compose.yml 生成
    poetry run invoke redis.start       # Redis 起動
    poetry run invoke redis.stop        # Redis 停止  
    poetry run invoke redis.remove      # Redis 削除
    ```
    """

    def test_invoke_redis_generate_creates_docker_compose(self):
        """invoke redis.generate で docker-compose.yml が生成される"""
        # 生成前に削除
        from repom.config import config
        compose_file = Path(config.data_path) / "redis" / "docker-compose.generated.yml"
        if compose_file.exists():
            compose_file.unlink()

        # invoke redis.generate 実行
        result = subprocess.run(
            ["poetry", "run", "invoke", "redis.generate"],
            capture_output=True,
            text=True,
            cwd=str(Path.cwd())
        )

        # 成功確認
        assert result.returncode == 0, f"Command failed: {result.stderr}"

        # ファイル生成確認
        assert compose_file.exists(), f"File not created: {compose_file}"

        # YAML 内容確認
        content = compose_file.read_text()
        assert "services:" in content
        assert "redis:" in content
        assert "fast_domain_redis" in content

    def test_invoke_redis_generate_creates_redis_conf(self):
        """invoke redis.generate で redis.conf が生成される"""
        from repom.config import config
        redis_conf = Path(config.data_path) / "redis" / "redis_init" / "redis.conf"
        if redis_conf.exists():
            redis_conf.unlink()

        # invoke redis.generate 実行
        result = subprocess.run(
            ["poetry", "run", "invoke", "redis.generate"],
            capture_output=True,
            text=True,
            cwd=str(Path.cwd())
        )

        # 成功確認
        assert result.returncode == 0, f"Command failed: {result.stderr}"

        # ファイル生成確認
        assert redis_conf.exists(), f"File not created: {redis_conf}"

        # 内容確認
        content = redis_conf.read_text()
        assert "databases 16" in content
        assert "appendonly yes" in content

    def test_invoke_redis_start_and_stop(self):
        """invoke redis.start でコンテナ起動、invoke redis.stop で停止"""
        # 前準備: docker-compose.yml を生成
        result = subprocess.run(
            ["poetry", "run", "invoke", "redis.generate"],
            capture_output=True,
            text=True,
            cwd=str(Path.cwd())
        )
        assert result.returncode == 0

        # redis.start
        result = subprocess.run(
            ["poetry", "run", "invoke", "redis.start"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(Path.cwd())
        )
        assert result.returncode == 0, f"redis.start failed: {result.stderr}"
        assert "✅" in result.stdout or "ready" in result.stdout.lower()

        # redis.stop
        result = subprocess.run(
            ["poetry", "run", "invoke", "redis.stop"],
            capture_output=True,
            text=True,
            cwd=str(Path.cwd())
        )
        assert result.returncode == 0, f"redis.stop failed: {result.stderr}"

    def test_invoke_redis_remove(self):
        """invoke redis.remove でコンテナが削除される"""
        # 削除実行
        result = subprocess.run(
            ["poetry", "run", "invoke", "redis.remove"],
            capture_output=True,
            text=True,
            cwd=str(Path.cwd())
        )
        assert result.returncode == 0, f"redis.remove failed: {result.stderr}"
