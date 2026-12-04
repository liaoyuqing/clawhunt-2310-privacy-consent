"""Policy version comparison rules."""

from __future__ import annotations

import pytest

from app.privacy.versioning import InvalidVersion, compare_versions, is_older, parse_version


def test_numeric_segment_comparison():
    assert parse_version("v1.10") == (1, 10)
    assert compare_versions("v1.10", "v1.9") == 1
    assert compare_versions("v1.0", "v1.0.0") == 0
    assert compare_versions("v1.0", "v1.1") == -1


def test_is_older_helpers():
    assert is_older("v1.0", "v1.1") is True
    assert is_older("v1.1", "v1.0") is False
    assert is_older("v1.1", "v1.1") is False


@pytest.mark.parametrize("value", ["", "1.0.0-beta", "v", "v1.x", "v1..0", "vv1.0"])
def test_invalid_versions_are_rejected(value):
    with pytest.raises(InvalidVersion):
        parse_version(value)
