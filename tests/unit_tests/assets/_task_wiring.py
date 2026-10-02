from fast_domain.assets.tasks.assets import verification


def invoke_task(task, body_kwargs):
    if task in (verification.verify, verification.verify_failed):
        return task(None, **body_kwargs)
    return task.body(None, **body_kwargs)


def assert_task_call(
    monkeypatch,
    *,
    task,
    patch_target: str,
    body_kwargs: dict,
    expected_kwargs: dict,
    expected_args: tuple = (),
) -> None:
    captured = {}
    result = {"status": "delegated"}

    def fake_execute(*args, **kwargs):
        captured.update(args=args, kwargs=kwargs)
        return result

    monkeypatch.setattr(patch_target, fake_execute)

    assert invoke_task(task, body_kwargs) == result
    assert captured == {"args": expected_args, "kwargs": expected_kwargs}
