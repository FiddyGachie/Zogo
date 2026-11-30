"""Provider-neutral model gateway."""

from .interfaces import (
    ModelGateway,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
    ToolDeclaration,
    Usage,
)
from .errors import ModelGatewayError
from .fake import FakeModelGateway, ScriptExhaustedError
from .profiles import ModelProfile, ProfileRegistry, ProfileStatus

__all__ = [
    "ModelGateway",
    "ModelMessage",
    "ModelRequest",
    "ModelResponse",
    "ModelToolCall",
    "ToolDeclaration",
    "Usage",
    "ModelGatewayError",
    "FakeModelGateway",
    "ScriptExhaustedError",
    "ModelProfile",
    "ProfileRegistry",
    "ProfileStatus",
]
