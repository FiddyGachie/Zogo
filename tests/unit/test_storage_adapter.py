"""Storage adapter tests (Requirement 13; Property 29).

One contract suite runs against the in-memory fake and the S3 adapter on moto's in-process fake
(no network, no real credentials). When ``ZOGO_STORAGE_CONTRACT_ENDPOINT`` is set it also runs
against that endpoint (R13.7).
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import EndpointConnectionError
from botocore.stub import Stubber
from hypothesis import given
from hypothesis import strategies as st
from moto import mock_aws
from mypy_boto3_s3.client import S3Client
from platform_core.permissions import Role
from platform_core.repositories.errors import NotFound
from platform_core.request_context import RequestContext
from platform_core.storage import (
    InMemoryStorageAdapter,
    InvalidStorageKeyError,
    S3StorageAdapter,
    StorageAdapter,
    StorageUnavailable,
    build_key,
    validate_relative_key,
)

BUCKET = "zogo-test-bucket"
REGION = "us-east-1"
ENVIRON = {
    "ZOGO_STORAGE_ACCESS_KEY_CLOUD": "AKIATESTCLOUD0000",
    "ZOGO_STORAGE_SECRET_KEY_CLOUD": "test-secret-cloud-0000",
    "ZOGO_STORAGE_ACCESS_KEY_HOME": "AKIATESTHOME00000",
    "ZOGO_STORAGE_SECRET_KEY_HOME": "test-secret-home-00000",
}
TENANT_A = UUID("00000000-0000-0000-0000-00000000000a")
TENANT_B = UUID("00000000-0000-0000-0000-00000000000b")


def make_ctx(tenant_id: UUID = TENANT_A, app_id: str | None = "cloud") -> RequestContext:
    return RequestContext(
        subject="sub",
        issuer="https://issuer.test",
        tenant_id=tenant_id,
        tenant_name="Tenant",
        app_id=app_id,
        role=Role.OWNER,
        correlation_id="corr-0001-test",
    )


def _fake_client(access_key: str, secret_key: str) -> S3Client:
    return boto3.client(
        "s3",
        region_name=REGION,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


@pytest.fixture(params=["memory", "s3_moto", "s3_contract"])
def adapter(request: pytest.FixtureRequest) -> Iterator[StorageAdapter]:
    if request.param == "memory":
        yield InMemoryStorageAdapter()
    elif request.param == "s3_moto":
        with mock_aws():
            _fake_client("x", "y").create_bucket(Bucket=BUCKET)
            yield S3StorageAdapter(
                endpoint=None, bucket=BUCKET, region=REGION, environ=ENVIRON,
                client_factory=_fake_client,
            )  # fmt: skip
    else:
        endpoint = os.environ.get("ZOGO_STORAGE_CONTRACT_ENDPOINT")
        if not endpoint:
            pytest.skip("ZOGO_STORAGE_CONTRACT_ENDPOINT is not set")
        yield S3StorageAdapter(
            endpoint=endpoint,
            bucket=os.environ["ZOGO_STORAGE_BUCKET"],
            region=os.environ.get("ZOGO_STORAGE_REGION", REGION),
            environ=os.environ,
        )


def test_put_get_roundtrip_and_checksum(adapter: StorageAdapter) -> None:
    ctx = make_ctx()
    rel = f"docs/{uuid4()}.bin"
    data = b"\x00\x01hello\xff"
    result = adapter.put(ctx, rel, data, "application/octet-stream")
    assert result.key == f"cloud/{TENANT_A}/{rel}"
    assert result.sha256 == hashlib.sha256(data).hexdigest()
    assert result.size == len(data)
    assert adapter.get(ctx, rel) == data


def test_empty_object_roundtrip(adapter: StorageAdapter) -> None:
    ctx = make_ctx()
    rel = f"empty/{uuid4()}"
    assert adapter.put(ctx, rel, b"", "text/plain").size == 0
    assert adapter.get(ctx, rel) == b""


def test_get_missing_raises_not_found(adapter: StorageAdapter) -> None:
    with pytest.raises(NotFound):
        adapter.get(make_ctx(), f"missing/{uuid4()}")


def test_delete_then_get_not_found_and_second_delete_not_found(adapter: StorageAdapter) -> None:
    ctx = make_ctx()
    rel = f"del/{uuid4()}"
    adapter.put(ctx, rel, b"x", "text/plain")
    adapter.delete(ctx, rel)
    with pytest.raises(NotFound):
        adapter.get(ctx, rel)
    with pytest.raises(NotFound):
        adapter.delete(ctx, rel)


def test_cross_tenant_access_is_not_found(adapter: StorageAdapter) -> None:
    rel = f"shared/{uuid4()}"
    adapter.put(make_ctx(TENANT_A), rel, b"secret-a", "text/plain")
    other = make_ctx(TENANT_B)
    with pytest.raises(NotFound):
        adapter.get(other, rel)
    with pytest.raises(NotFound):
        adapter.delete(other, rel)
    with pytest.raises(NotFound):
        adapter.signed_url(other, rel, "GET", 60)
    assert adapter.get(make_ctx(TENANT_A), rel) == b"secret-a"


def test_cross_app_access_is_not_found(adapter: StorageAdapter) -> None:
    rel = f"shared/{uuid4()}"
    adapter.put(make_ctx(app_id="cloud"), rel, b"c", "text/plain")
    with pytest.raises(NotFound):
        adapter.get(make_ctx(app_id="home"), rel)


def test_signed_url_get_and_put(adapter: StorageAdapter) -> None:
    ctx = make_ctx()
    rel = f"url/{uuid4()}"
    adapter.put(ctx, rel, b"x", "text/plain")
    get_url = adapter.signed_url(ctx, rel, "GET", 120)
    put_url = adapter.signed_url(ctx, rel, "PUT", 900)
    assert f"cloud/{TENANT_A}/{rel}" in get_url
    assert f"cloud/{TENANT_A}/{rel}" in put_url


@pytest.mark.parametrize("bad", [0, -1, 901, 10_000, True, False, 1.5, "60", None])
def test_signed_url_rejects_out_of_range_expiry(adapter: StorageAdapter, bad: Any) -> None:
    with pytest.raises(ValueError):
        adapter.signed_url(make_ctx(), "k", "GET", bad)


@pytest.mark.parametrize("seconds", [1, 900])
def test_signed_url_accepts_bounds(adapter: StorageAdapter, seconds: int) -> None:
    ctx = make_ctx()
    rel = f"bounds/{uuid4()}"
    assert adapter.signed_url(ctx, rel, "PUT", seconds)


def test_invalid_keys_rejected_before_any_io(adapter: StorageAdapter) -> None:
    ctx = make_ctx()
    for bad in ["", "../x", "a/../b", "/abs", "a\\b", "a\x00b", "x" * 513, "é" * 257]:
        with pytest.raises(InvalidStorageKeyError):
            adapter.put(ctx, bad, b"x", "text/plain")
        with pytest.raises(InvalidStorageKeyError):
            adapter.get(ctx, bad)
        with pytest.raises(InvalidStorageKeyError):
            adapter.delete(ctx, bad)
        with pytest.raises(InvalidStorageKeyError):
            adapter.signed_url(ctx, bad, "GET", 60)


def test_s3_signed_url_expiry_is_encoded() -> None:
    with mock_aws():
        _fake_client("x", "y").create_bucket(Bucket=BUCKET)
        s3 = S3StorageAdapter(
            endpoint=None, bucket=BUCKET, region=REGION, environ=ENVIRON,
            client_factory=_fake_client,
        )  # fmt: skip
        url = s3.signed_url(make_ctx(), "a.txt", "PUT", 77)
    query = parse_qs(urlparse(url).query)
    assert query["X-Amz-Expires"] == ["77"]


def test_per_app_credentials_selected_by_ctx_app_id() -> None:
    seen: list[tuple[str, str]] = []

    def factory(access: str, secret: str) -> S3Client:
        seen.append((access, secret))
        return _fake_client(access, secret)

    with mock_aws():
        _fake_client("x", "y").create_bucket(Bucket=BUCKET)
        s3 = S3StorageAdapter(
            endpoint=None, bucket=BUCKET, region=REGION, environ=ENVIRON, client_factory=factory
        )
        s3.put(make_ctx(app_id="cloud"), "a", b"1", "text/plain")
        s3.put(make_ctx(app_id="home"), "a", b"2", "text/plain")
        s3.put(make_ctx(app_id="cloud"), "b", b"3", "text/plain")
    assert seen == [
        ("AKIATESTCLOUD0000", "test-secret-cloud-0000"),
        ("AKIATESTHOME00000", "test-secret-home-00000"),
    ]


def test_missing_app_credentials_raise_storage_unavailable() -> None:
    s3 = S3StorageAdapter(
        endpoint="https://secret-endpoint.invalid",
        bucket=BUCKET,
        region=REGION,
        environ={},
        client_factory=_fake_client,
    )
    with pytest.raises(StorageUnavailable) as info:
        s3.get(make_ctx(), "a")
    assert "invalid" not in str(info.value)


def test_app_less_context_is_rejected() -> None:
    ctx = make_ctx(app_id=None)
    with pytest.raises(ValueError):
        build_key(ctx, "a")
    with pytest.raises(ValueError):
        InMemoryStorageAdapter().put(ctx, "a", b"x", "text/plain")


def _stubbed(configure: Callable[[Stubber], None]) -> S3StorageAdapter:
    client = _fake_client("a", "b")
    stubber = Stubber(client)
    configure(stubber)
    stubber.activate()
    return S3StorageAdapter(
        endpoint="https://private-endpoint.invalid",
        bucket=BUCKET,
        region=REGION,
        environ=ENVIRON,
        client_factory=lambda _a, _s: client,
    )


@pytest.mark.parametrize("status", [500, 503])
def test_provider_5xx_maps_to_storage_unavailable(status: int) -> None:
    def configure(stub: Stubber) -> None:
        stub.add_client_error(
            "put_object", service_error_code="InternalError", http_status_code=status
        )
        stub.add_client_error(
            "get_object", service_error_code="InternalError", http_status_code=status
        )
        stub.add_client_error(
            "head_object", service_error_code="InternalError", http_status_code=status
        )

    s3 = _stubbed(configure)
    ctx = make_ctx()
    with pytest.raises(StorageUnavailable) as info:
        s3.put(ctx, "a", b"x", "text/plain")
    assert "invalid" not in str(info.value)
    with pytest.raises(StorageUnavailable):
        s3.get(ctx, "a")
    with pytest.raises(StorageUnavailable):
        s3.delete(ctx, "a")


def test_access_denied_maps_to_storage_unavailable() -> None:
    s3 = _stubbed(
        lambda stub: stub.add_client_error(
            "get_object", service_error_code="AccessDenied", http_status_code=403
        )
    )
    with pytest.raises(StorageUnavailable):
        s3.get(make_ctx(), "a")


def test_connection_failure_maps_to_storage_unavailable() -> None:
    client = _fake_client("a", "b")

    def boom(**_: Any) -> None:
        raise EndpointConnectionError(endpoint_url="https://private-endpoint.invalid")

    client.meta.events.register("before-call.s3.PutObject", boom)
    s3 = S3StorageAdapter(
        endpoint="https://private-endpoint.invalid",
        bucket=BUCKET,
        region=REGION,
        environ=ENVIRON,
        client_factory=lambda _a, _s: client,
    )
    with pytest.raises(StorageUnavailable) as info:
        s3.put(make_ctx(), "a", b"x", "text/plain")
    assert "private-endpoint" not in str(info.value)
    assert info.value.__cause__ is None


def test_storage_unavailable_message_is_fixed() -> None:
    assert str(StorageUnavailable()) == "storage_unavailable"
    assert str(InvalidStorageKeyError()) == "invalid_storage_key"


# --- Property 29: key construction and validation -------------------------------------------

_OK_CHARS = st.characters(blacklist_characters="\\\x00", codec="utf-8")
_valid_keys = st.text(_OK_CHARS, min_size=1, max_size=200).filter(
    lambda s: ".." not in s and not s.startswith("/") and len(s.encode()) <= 512
)


@given(key=_valid_keys, tenant=st.uuids(), app=st.sampled_from(["cloud", "home", "abc_def"]))
def test_property_valid_keys_build_prefixed_key(key: str, tenant: UUID, app: str) -> None:
    ctx = replace(make_ctx(), tenant_id=tenant, app_id=app)
    assert validate_relative_key(key) == key
    assert build_key(ctx, key) == f"{app}/{tenant}/{key}"


@given(
    prefix=st.text(_OK_CHARS, max_size=20),
    suffix=st.text(_OK_CHARS, max_size=20),
    bad=st.sampled_from(["..", "\\", "\x00"]),
)
def test_property_keys_with_forbidden_content_rejected(prefix: str, suffix: str, bad: str) -> None:
    with pytest.raises(InvalidStorageKeyError):
        validate_relative_key(prefix + bad + suffix)
    with pytest.raises(InvalidStorageKeyError):
        validate_relative_key("/" + prefix + suffix)


@given(extra=st.integers(min_value=1, max_value=50))
def test_property_overlong_keys_rejected(extra: int) -> None:
    validate_relative_key("a" * 512)
    with pytest.raises(InvalidStorageKeyError):
        validate_relative_key("a" * (512 + extra))


@given(data=st.binary(max_size=2048), tenant=st.uuids())
def test_property_memory_roundtrip(data: bytes, tenant: UUID) -> None:
    store = InMemoryStorageAdapter()
    ctx = replace(make_ctx(), tenant_id=tenant)
    result = store.put(ctx, "k/obj", data, "application/octet-stream")
    assert store.get(ctx, "k/obj") == data
    assert result.sha256 == hashlib.sha256(data).hexdigest()
