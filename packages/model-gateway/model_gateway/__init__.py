"""Provider-neutral model gateway."""

from .errors import ModelGatewayError
from .fake import FakeModelGateway, ScriptExhaustedError
from .interfaces import (
    ModelGateway,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
    ToolDeclaration,
    Usage,
)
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
