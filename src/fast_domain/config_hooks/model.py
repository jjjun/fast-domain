from dataclasses import dataclass


def apply_model_settings(config: dataclass) -> None:
    """Apply model-related settings (shared between FastDomainConfig and MineDbConfig)."""
    # FastDomainConfig は feature 宣言ベースで解決し、
    # その他の config は従来の最小互換（auth/invoke/assets）を維持する。
    if hasattr(config, "model_locations"):
        if hasattr(config, "get_model_locations") and callable(
            getattr(config, "get_model_locations")
        ):
            config.model_locations = config.get_model_locations()
        else:
            for location in [
                "fast_domain.auth",
                "fast_domain.invoke",
            ]:
                if location not in config.model_locations:
                    config.model_locations.append(location)
            if hasattr(config, "assets") and config.assets.enable:
                if config.assets.model_location not in config.model_locations:
                    config.model_locations.append(config.assets.model_location)

    if hasattr(config, "allowed_package_prefixes"):
        config.allowed_package_prefixes.update({"src.", "repom.", "fast_domain."})

    if hasattr(config, "model_excluded_dirs"):
        config.model_excluded_dirs.update({"base", "mixin", "__pycache__"})
