"""Entry point of the ``zogo.apps`` group: ``{{app_id}} = "{{package_name}}.app:get_app"``."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from fastapi import APIRouter
from platform_core.registry import AppDefinition, definition_from_package

from .registration import register_{{app_id}}
from .routes import build_router, create_store


@dataclass(frozen=True)
class ModuleObject:
    """One module of the Module_Allowlist.

    The platform reads three optional attributes by name: ``create_store`` (called once at API
    startup), ``build_router`` (its router is mounted under ``/api/v1``) and ``register_app``
    (called once per app with the registries).
    """

    name: str
    create_store: Callable[[], object] | None = None
    build_router: Callable[[], APIRouter] | None = None
    register_app: Callable[..., None] | None = None


# Every name must appear in manifest.yaml ``modules`` and vice versa.
MODULES: Final[Mapping[str, object]] = {
    name: ModuleObject(
        name,
        create_store=create_store if name == "{{app_id}}_routes" else None,
        build_router=build_router if name == "{{app_id}}_routes" else None,
        register_app=register_{{app_id}},
    )
    for name in (
        "{{app_id}}_routes",
        "{{app_id}}_tools",
        "{{app_id}}_mission_types",
        "{{app_id}}_agents",
        "{{app_id}}_verifiers",
        "{{app_id}}_policies",
    )
}


def get_app() -> AppDefinition:
    return definition_from_package(Path(__file__).resolve().parent, MODULES)
