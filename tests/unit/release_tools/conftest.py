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
def hypothesis_profile() -> None:
    hypothesis.settings.load_profile("zogo")


def pytest_report_header(config: pytest.Config) -> str:
    seed = config.getoption("hypothesis_seed", default=None)
    return f"hypothesis profile=zogo max_examples=100 seed={seed if seed is not None else 'random'}"
