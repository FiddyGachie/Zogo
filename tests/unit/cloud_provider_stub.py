"""Counting stub transport for Cloud provider tests: no real network, no real credential.

``StubProvider`` answers the GitHub repository read and the GitLab token self-inspection and
project read from one handler, counts every request that reaches the transport, and builds a
``ProviderFactory`` over a ``ProviderHttpClient`` that uses it.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from urllib.parse import unquote

import httpx
from zogo_cloud.providers.factory import ProviderFactory
from zogo_cloud.providers.http_client import ProviderHttpClient
from zogo_cloud.settings import CloudSettings
from zogo_observability.redaction import Redactor

CANARY = "ghp_factory-canary-token-0123456789"

Handler = Callable[[httpx.Request], httpx.Response]


def default_handler(
    *, github_scopes: str | None = "", gitlab_scopes: Sequence[str] = ("read_api",)
) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raw = request.url.raw_path.split(b"?")[0].decode("ascii")
        if raw.startswith("/repos/"):
            owner, name = raw.split("/")[2:4]
            headers = {} if github_scopes is None else {"x-oauth-scopes": github_scopes}
            return httpx.Response(
                200,
                json={"full_name": f"{owner}/{name}", "default_branch": "trunk", "private": True},
                headers=headers,
            )
        if raw.endswith("/personal_access_tokens/self"):
            return httpx.Response(
                200,
                json={
                    "scopes": list(gitlab_scopes),
                    "active": True,
                    "revoked": False,
                    "expires_at": None,
                },
            )
        if "/api/v4/projects/" in raw:
            full_name = unquote(raw.split("/api/v4/projects/")[1].split("/")[0])
            return httpx.Response(
                200,
                json={
                    "path_with_namespace": full_name,
                    "default_branch": "main",
                    "visibility": "private",
                },
            )
        return httpx.Response(404, json={"message": "provider text"})

    return handler


class StubProvider:
    def __init__(
        self,
        settings: CloudSettings,
        handler: Handler | None = None,
        *,
        credential_refs: Sequence[str] = (),
        resolved_address: str = "93.184.216.34",
    ) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = handler or default_handler()

        def counting(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.handler(request)

        def transport(host: str, addresses: Sequence[str]) -> httpx.AsyncBaseTransport:
            return httpx.MockTransport(counting)

        async def no_sleep(seconds: float) -> None:
            return None

        environ: Mapping[str, str] = dict.fromkeys(credential_refs, CANARY)
        self.client = ProviderHttpClient(
            settings,
            resolver=lambda host: (resolved_address,),
            transport_factory=transport,
            redactor=Redactor(env={}),
            environ=environ,
            sleeper=no_sleep,
            rng=random.Random(5),  # noqa: S311
        )
        self.factory = ProviderFactory(settings, client=self.client)

    @property
    def count(self) -> int:
        return len(self.requests)
