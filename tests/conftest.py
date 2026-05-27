from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def xmltv_path() -> Path:
    return FIXTURES / "sample.xml"


@pytest.fixture
def xmltv_gz_path() -> Path:
    return FIXTURES / "sample.xml.gz"
