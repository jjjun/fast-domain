"""Repository fixture that fails unless model preload ran first."""

import os


if os.environ.get("FAST_DOMAIN_TEST_ARQ_MODELS_LOADED") != "1":
    raise RuntimeError("models were not preloaded before task package import")
