"""Tests for model loading during lazy application initialization."""


def test_app_loads_models_before_router_discovery(monkeypatch):
    from repom import utility

    import fast_domain

    events = []
    lifespan = object()
    app = object()

    def load_models(*, context):
        events.append(("models", context))

    def load_lifecycle_hooks():
        events.append("lifecycle")
        return lifespan

    def load_routers():
        events.append("routers")
        return []

    def create_app(**kwargs):
        events.append("create_app")
        assert kwargs == {"routers": [], "lifespan": lifespan}
        return app

    monkeypatch.setattr(fast_domain, "_app", None)
    monkeypatch.setattr(utility, "load_models", load_models)
    monkeypatch.setattr(fast_domain, "load_lifecycle_hooks", load_lifecycle_hooks)
    monkeypatch.setattr(fast_domain, "load_routers", load_routers)
    monkeypatch.setattr(fast_domain, "create_app", create_app)

    assert fast_domain.app is app
    assert events == [
        ("models", "app_initialization"),
        "lifecycle",
        "routers",
        "create_app",
    ]
