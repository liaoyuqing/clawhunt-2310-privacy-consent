"""Policy version comparison.

Versions follow the shape v<major>.<minor> (v1.0, v1.1, v1.10). Comparison is
numeric per segment, so v1.10 is newer than v1.9.
"""

from __future__ import annotations

import re

_VERSION_PATTERN = re.compile(r"^v?(\d+(?:\.\d+)*)$")
MAX_VERSION_LENGTH = 32


class InvalidVersion(ValueError):
    """Raised when a version string cannot be parsed."""


def parse_version(value: str) -> tuple[int, ...]:
    if not value or len(value) > MAX_VERSION_LENGTH:
        raise InvalidVersion(f"unsupported policy version: {value!r}")
    match = _VERSION_PATTERN.match(value.strip())
    if match is None:
        raise InvalidVersion(f"unsupported policy version: {value!r}")
    return tuple(int(part) for part in match.group(1).split("."))


def compare_versions(left: str, right: str) -> int:
    left_parts = parse_version(left)
    right_parts = parse_version(right)
    width = max(len(left_parts), len(right_parts))
    left_padded = left_parts + (0,) * (width - len(left_parts))
    right_padded = right_parts + (0,) * (width - len(right_parts))
    if left_padded < right_padded:
        return -1
    if left_padded > right_padded:
        return 1
    return 0


def is_older(candidate: str, reference: str) -> bool:
    return compare_versions(candidate, reference) < 0
