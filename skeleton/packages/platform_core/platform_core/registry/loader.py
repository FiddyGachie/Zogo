"""Entry-point loader for the ``zogo.apps`` group (Requirement 8.8, 8.17, 8.18, 8.21).

This is the only module that may call ``importlib.metadata.entry_points`` and load an entry
point. It reads installed distribution metadata for allowlisted groups only and never imports a
module named by a manifest field or a request value.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Protocol

from platform_core.registry.manifest import ManifestError
from platform_core.registry.registry import AppDefinition, AppRegistry

ALLOWED_ENTRY_POINT_GROUPS: frozenset[str] = frozenset({"zogo.apps"})


class _DistributionLike(Protocol):
    @property
    def name(self) -> str: ...


class EntryPointLike(Protocol):
    """The part of ``importlib.metadata.EntryPoint`` the loader uses."""

    @property
    def name(self) -> str: ...

    @property
    def group(self) -> str: ...

    @property
    def dist(self) -> _DistributionLike | None: ...

    def load(self) -> object: ...


Discover = Callable[[str], Iterable[EntryPointLike]]


@dataclass(frozen=True)
class LoadFailure:
    """One entry point that failed to load or returned an invalid definition."""

    distribution: str
    entry_point: str
    errors: tuple[str, ...]


@dataclass(frozen=True)
class AppLoadResult:
    """Loader outcome, consumed by startup (exit on failure) and the readiness ``apps`` check."""

    loaded: tuple[str, ...]
    failures: tuple[LoadFailure, ...]

    @property
    def ok(self) -> bool:
        return not self.failures


def _default_discover(group: str) -> Iterable[EntryPointLike]:
    return entry_points(group=group)


PROVIDER_ENTRY_POINT_GROUPS: frozenset[str] = frozenset({"zogo.purge"})


def load_provider_factories(group: str) -> dict[str, Callable[[], object]]:
    """Load the factories registered in an allowlisted non-app group, by entry point name.

    Only groups in ``PROVIDER_ENTRY_POINT_GROUPS`` are accepted (``ValueError`` otherwise), so
    callers cannot discover arbitrary groups. A failing entry point propagates its exception.
    """
    if group not in PROVIDER_ENTRY_POINT_GROUPS:
        raise ValueError(f"entry point group not allowed: {group}")
    factories: dict[str, Callable[[], object]] = {}
    for ep in _default_discover(group):
        produced = ep.load()
        if not callable(produced):
            raise TypeError(f"entry point {ep.name} in {group} is not callable")
        factories[ep.name] = produced
    return factories


def load_apps(
    registry: AppRegistry,
    groups: frozenset[str] = ALLOWED_ENTRY_POINT_GROUPS,
    *,
    discover: Discover = _default_discover,
) -> AppLoadResult:
    """Load every ``AppDefinition`` declared in the allowlisted entry-point groups.

    Raises ``ValueError`` if ``groups`` contains a group outside ``ALLOWED_ENTRY_POINT_GROUPS``.
    Every entry point is attempted. A failure (load error, wrong return type, invalid manifest,
    duplicate app) is recorded with the distribution name, entry point name and error strings,
    and never stops the others, so the caller can log all of them and exit non-zero.
    ``discover`` exists for tests; production uses installed distribution metadata.
    """
    disallowed = sorted(groups - ALLOWED_ENTRY_POINT_GROUPS)
    if disallowed:
        raise ValueError(f"entry point group not allowed: {', '.join(disallowed)}")
    loaded: list[str] = []
    failures: list[LoadFailure] = []
    for group in sorted(groups):
        for ep in sorted(discover(group), key=lambda e: (e.dist.name if e.dist else "", e.name)):
            dist = ep.dist.name if ep.dist is not None else "<unknown>"
            if ep.group not in ALLOWED_ENTRY_POINT_GROUPS:
                failures.append(LoadFailure(dist, ep.name, ("entry point group not allowed",)))
                continue
            try:
                produced = ep.load()
                definition = produced() if callable(produced) else produced
                if not isinstance(definition, AppDefinition):
                    raise ManifestError(
                        "invalid_manifest", ["entry point did not return an AppDefinition"]
                    )
                manifest = registry.register_definition(definition)
            except ManifestError as exc:
                failures.append(
                    LoadFailure(dist, ep.name, (f"{exc.code}: {', '.join(exc.details)}",))
                )
            except Exception as exc:  # noqa: BLE001 - any failure in app code must be reported
                failures.append(LoadFailure(dist, ep.name, (f"{type(exc).__name__}: {exc}",)))
            else:
                loaded.append(manifest.app_id)
    return AppLoadResult(tuple(loaded), tuple(failures))
