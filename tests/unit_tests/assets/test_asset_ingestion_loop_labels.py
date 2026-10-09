from fast_domain.assets.services.asset_ingestion_loops import _ingest_error_label


def test_ingest_error_label_drops_url_userinfo():
    label = _ingest_error_label(
        "primary",
        "https://user:secret@example.com/path",
    )

    assert label == "primary, url_host=example.com"
    assert "user" not in label
    assert "secret" not in label
