from __future__ import annotations

from platform_core.apps.naming import app_env, app_setting_names


def status_desk_setting_names() -> object:
    return app_setting_names("status_desk")


def status_desk_env(variable: str) -> str:
    return app_env("status_desk", variable)
