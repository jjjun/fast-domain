from fast_domain.tasks import repom as repom_tasks


def test_debug_repository_delegates_target_resolution_to_repom(monkeypatch):
    captured = {}

    def fake_debug_repository_queries_cli(*, target):
        captured["target"] = target

    monkeypatch.setattr(
        repom_tasks,
        "debug_repository_queries_cli",
        fake_debug_repository_queries_cli,
    )

    repom_tasks.debug_repository.body(
        object(),
        repo="fast_domain.invoke.repository.TaskLogRepository",
    )

    assert captured == {
        "target": "fast_domain.invoke.repository:TaskLogRepository"
    }
