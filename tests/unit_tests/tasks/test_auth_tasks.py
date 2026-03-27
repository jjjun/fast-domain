from fast_domain.auth.tasks.auth import create_admin


def test_create_admin_task_delegates_to_script(monkeypatch):
    called = {}

    def fake_create_admin_user_sync():
        called["ok"] = True

    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.create_admin_user_sync",
        fake_create_admin_user_sync,
    )

    create_admin.body(object())

    assert called == {"ok": True}
