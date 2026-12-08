import re
from datetime import UTC, datetime

import pytest

from kernel.face_schemas import new_id, new_ulid, now_ts
from kernel.face_schemas.ids import CROCKFORD

ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
PREFIXED = re.compile(r"^[a-z]{2,6}_[0-9A-HJKMNP-TV-Z]{26}$")
TS = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$")


def decode_ms(ulid: str) -> int:
    v = 0
    for ch in ulid:
        v = v * 32 + CROCKFORD.index(ch)
    return v >> 80


def test_ulid_format_and_timestamp():
    u = new_ulid(1_700_000_000_123)
    assert ULID.match(u)
    assert decode_ms(u) == 1_700_000_000_123
    assert len({new_ulid(5) for _ in range(100)}) == 100


def test_ulid_is_time_sortable():
    ids = [new_ulid(ms) for ms in (1, 2, 1000, 10**12, (1 << 48) - 1)]
    assert ids == sorted(ids)


def test_ulid_bounds():
    with pytest.raises(ValueError):
        new_ulid(1 << 48)


def test_prefixed_id():
    assert PREFIXED.match(new_id("apr"))
    for bad in ("A", "x", "toolong", "a_b"):
        with pytest.raises(ValueError):
            new_id(bad)


def test_now_ts_millisecond_utc():
    assert TS.match(now_ts())
    assert now_ts(datetime(2026, 12, 3, 13, 0, 0, 987654, tzinfo=UTC)) == "2026-12-03T13:00:00.987Z"
