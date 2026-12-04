"""S3-compatible Storage_Adapter on boto3 (R13.1, R13.10, R13.11).

Each app uses its own credentials, read from ``ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`` and
``ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`` through ``app_setting_names`` and selected by
``ctx.app_id`` (R9.6). Provider errors, connection failures and missing credentials raise
``StorageUnavailable``, whose message holds no endpoint, bucket, key or credential.
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Literal

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from platform_core.apps.naming import app_setting_names
from platform_core.repositories.errors import NotFound
from platform_core.request_context import RequestContext
from platform_core.storage.adapter import (
    PutResult,
    StorageUnavailable,
    build_key,
    validate_expires_seconds,
)

if TYPE_CHECKING:
    from mypy_boto3_s3.client import S3Client

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


def _is_not_found(error: ClientError) -> bool:
    code = str(error.response.get("Error", {}).get("Code", ""))
    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in _NOT_FOUND_CODES or status == 404


class S3StorageAdapter:
    """boto3 adapter for any S3-compatible endpoint, with one cached client per app."""

    def __init__(
        self,
        *,
        endpoint: str | None,
        bucket: str,
        region: str,
        environ: Mapping[str, str],
        client_factory: Callable[[str, str], S3Client] | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._bucket = bucket
        self._region = region
        self._environ = environ
        self._client_factory = client_factory
        self._clients: dict[str, S3Client] = {}
        self._lock = threading.Lock()

    def _client(self, ctx: RequestContext) -> S3Client:
        if ctx.app_id is None:
            raise ValueError("storage requires an app-scoped request context")
        app_id = ctx.app_id
        with self._lock:
            cached = self._clients.get(app_id)
            if cached is not None:
                return cached
            names = app_setting_names(app_id)
            access_key = self._environ.get(names.storage_access_key, "")
            secret_key = self._environ.get(names.storage_secret_key, "")
            if not access_key or not secret_key:
                raise StorageUnavailable
            if self._client_factory is not None:
                client = self._client_factory(access_key, secret_key)
            else:
                client = boto3.client(
                    "s3",
                    endpoint_url=self._endpoint,
                    region_name=self._region,
                    aws_access_key_id=access_key,
                    aws_secret_access_key=secret_key,
                    config=Config(
                        signature_version="s3v4",
                        s3={"addressing_style": "path"},
                        retries={"max_attempts": 2, "mode": "standard"},
                        connect_timeout=5,
                        read_timeout=30,
                    ),
                )
            self._clients[app_id] = client
            return client

    def put(
        self, ctx: RequestContext, relative_key: str, data: bytes, content_type: str
    ) -> PutResult:
        key = build_key(ctx, relative_key)
        client = self._client(ctx)
        payload = bytes(data)
        try:
            client.put_object(Bucket=self._bucket, Key=key, Body=payload, ContentType=content_type)
        except (ClientError, BotoCoreError):
            raise StorageUnavailable from None
        return PutResult(key=key, sha256=hashlib.sha256(payload).hexdigest(), size=len(payload))

    def get(self, ctx: RequestContext, relative_key: str) -> bytes:
        key = build_key(ctx, relative_key)
        client = self._client(ctx)
        try:
            response = client.get_object(Bucket=self._bucket, Key=key)
            return response["Body"].read()
        except ClientError as error:
            if _is_not_found(error):
                raise NotFound from None
            raise StorageUnavailable from None
        except BotoCoreError:
            raise StorageUnavailable from None

    def _require_exists(self, client: S3Client, key: str) -> None:
        try:
            client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as error:
            if _is_not_found(error):
                raise NotFound from None
            raise StorageUnavailable from None
        except BotoCoreError:
            raise StorageUnavailable from None

    def delete(self, ctx: RequestContext, relative_key: str) -> None:
        key = build_key(ctx, relative_key)
        client = self._client(ctx)
        # S3 DELETE succeeds for absent keys, so check first to report NotFound (R13.8).
        self._require_exists(client, key)
        try:
            client.delete_object(Bucket=self._bucket, Key=key)
        except (ClientError, BotoCoreError):
            raise StorageUnavailable from None

    def signed_url(
        self,
        ctx: RequestContext,
        relative_key: str,
        method: Literal["GET", "PUT"],
        expires_seconds: int,
    ) -> str:
        validate_expires_seconds(expires_seconds)
        key = build_key(ctx, relative_key)
        if method not in ("GET", "PUT"):
            raise ValueError("method must be GET or PUT")
        client = self._client(ctx)
        if method == "GET":
            self._require_exists(client, key)
        try:
            return client.generate_presigned_url(
                "get_object" if method == "GET" else "put_object",
                Params={"Bucket": self._bucket, "Key": key},
                ExpiresIn=expires_seconds,
                HttpMethod=method,
            )
        except (ClientError, BotoCoreError):
            raise StorageUnavailable from None
