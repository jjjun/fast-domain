import subprocess
import sys

import pytest

STRATEGY_MODULES = [
    "audio_strategy",
    "video_strategy",
    "image_strategy",
    "link_strategy",
    "youtube_strategy",
]


@pytest.mark.parametrize("strategy_module", STRATEGY_MODULES)
def test_strategy_module_imports_in_fresh_interpreter(strategy_module):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import fast_domain.assets.strategies.{strategy_module}",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_services_then_strategies_import_in_fresh_interpreter():
    strategy_imports = "\n".join(
        f"import fast_domain.assets.strategies.{strategy_module}"
        for strategy_module in STRATEGY_MODULES
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import fast_domain.assets.services\n{strategy_imports}",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
