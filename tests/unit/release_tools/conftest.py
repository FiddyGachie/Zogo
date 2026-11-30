from __future__ import annotations

import hypothesis
import pytest

hypothesis.settings.register_profile(
    "zogo",
    deadline=None,
    max_examples=100,
    print_blob=True,
)
hypothesis.settings.load_profile("zogo")


@pytest.fixture
def hypothesis_profile() -> hypothesis.settings:
    return hypothesis.settings.load_profile("zogo")
