def _parse_asset_ids(asset_ids: str) -> list[int]:
    if asset_ids is None or not str(asset_ids).strip():
        raise ValueError("asset_ids is required")

    parsed_ids: list[int] = []
    for raw_value in str(asset_ids).split(","):
        value = raw_value.strip()
        if not value:
            continue

        asset_id = int(value)
        if asset_id <= 0:
            raise ValueError("asset_ids must contain positive integers")
        parsed_ids.append(asset_id)

    if not parsed_ids:
        raise ValueError("asset_ids is required")

    return parsed_ids
