import pytest

from fast_domain.assets.services.asset_source import normalize_asset_source
from fast_domain.exceptions import ValidationError


def test_normalize_asset_source_trims_whitespace():
    assert normalize_asset_source("  ani_dani  ") == "ani_dani"


@pytest.mark.parametrize("source", [None, "", " \t\n "])
def test_normalize_asset_source_rejects_blank_values(source):
    with pytest.raises(ValidationError, match="source is required"):
        normalize_asset_source(source)
