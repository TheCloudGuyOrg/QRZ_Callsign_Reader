from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Read-only copies of sample recordings and logs. Never modify these."""
    return FIXTURES
