# Fixture: B4 pass — no dynamic calls or subprocess
from pydantic import BaseModel


def compute(x: int, y: int) -> int:
    return x + y
