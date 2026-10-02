import os

from fast_domain.arq.worker_builder import build_worker_settings


def test_build_worker_settings_preloads_models_before_importing_task_package(monkeypatch):
    monkeypatch.delenv("FAST_DOMAIN_TEST_ARQ_MODELS_LOADED", raising=False)

    def fake_load_models(*, context: str) -> None:
        assert context == "arq_worker"
        os.environ["FAST_DOMAIN_TEST_ARQ_MODELS_LOADED"] = "1"

    monkeypatch.setattr("repom.utility.load_models", fake_load_models)

    worker_settings = build_worker_settings(
        ["tests.fixtures.arq_model_preload_pkg.tasks.arq_defs"]
    )

    assert [function.name for function in worker_settings.functions] == ["sample_job"]
