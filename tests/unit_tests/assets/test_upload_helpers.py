import pytest
from fastapi import HTTPException

from fast_domain.assets.upload_helpers import parse_meta_field


def test_parse_meta_field_returns_empty_dict_for_blank_values():
    assert parse_meta_field(None) == {}
    assert parse_meta_field("") == {}


def test_parse_meta_field_returns_json_object():
    assert parse_meta_field('{"source": "admin", "count": 2}') == {
        "source": "admin",
        "count": 2,
    }


@pytest.mark.parametrize("raw", ["not-json", "[1, 2]", '"value"', "1"])
def test_parse_meta_field_rejects_non_object_payloads(raw):
    with pytest.raises(HTTPException) as exc_info:
        parse_meta_field(raw)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "meta must be a JSON object string"
