"""Policy-critical pure functions (spec/02 §4.2, KER-032). No I/O, no state, no imports from the rest of the kernel.

Deny-by-default: anything malformed (pattern, pointer, operator, operand type) makes a match fail.
"""

from __future__ import annotations

import re
from typing import Any

_SEGMENT = r"[a-z0-9_]+"
_EXACT = re.compile(rf"^{_SEGMENT}(\.{_SEGMENT})*$")
_PREFIX = re.compile(rf"^{_SEGMENT}(\.{_SEGMENT})*\.\*$")
_ARRAY_INDEX = re.compile(r"^(0|[1-9][0-9]*)$")

MISSING = object()
OPS = frozenset({"eq", "in", "absent", "empty", "max_len", "prefix"})


def is_valid_glob(pattern: Any) -> bool:
    """A glob is either an exact capability id or a dotted prefix ending in `.*`. Nothing fancier (spec/02 §4.2)."""
    return isinstance(pattern, str) and bool(_EXACT.match(pattern) or _PREFIX.match(pattern))


def glob_match(pattern: str, capability_id: str) -> bool:
    if not is_valid_glob(pattern) or not isinstance(capability_id, str) or not _EXACT.match(capability_id):
        return False
    if pattern.endswith(".*"):
        prefix = pattern[:-1]  # keep the trailing dot: "calendar.*" must not match "calendarx.y"
        return capability_id.startswith(prefix) and len(capability_id) > len(prefix)
    return pattern == capability_id


def globs_overlap(a: str, b: str) -> bool:
    """True if some concrete capability id is matched by both globs (used for the domain-overlap cross-check)."""
    if not (is_valid_glob(a) and is_valid_glob(b)):
        return False
    a_wild, b_wild = a.endswith(".*"), b.endswith(".*")
    if not a_wild and not b_wild:
        return a == b
    if a_wild and b_wild:
        pa, pb = a[:-1], b[:-1]
        return pa.startswith(pb) or pb.startswith(pa)
    wild, exact = (a, b) if a_wild else (b, a)
    return glob_match(wild, exact)


def resolve_pointer(doc: Any, pointer: Any) -> Any:
    """RFC 6901 lookup. Returns MISSING for absent paths and for malformed pointers."""
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return MISSING
    cur = doc
    for raw in pointer[1:].split("/"):
        if re.search(r"~(?![01])", raw):
            return MISSING
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if token not in cur:
                return MISSING
            cur = cur[token]
        elif isinstance(cur, list):
            if not _ARRAY_INDEX.match(token):
                return MISSING
            idx = int(token)
            if idx >= len(cur):
                return MISSING
            cur = cur[idx]
        else:
            return MISSING
    return cur


def _kind(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int | float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return "other"


def json_equal(a: Any, b: Any) -> bool:
    """Deep JSON equality. Unlike Python `==`, `true != 1` and `1 != "1"`."""
    ka, kb = _kind(a), _kind(b)
    if ka != kb or ka == "other":
        return False
    if ka == "array":
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b, strict=True))
    if ka == "object":
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    return a == b


def eval_constraint(constraint: Any, args: Any) -> bool:
    if not isinstance(constraint, dict):
        return False
    op = constraint.get("op")
    if op not in OPS:
        return False
    pointer = constraint.get("pointer")
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return False
    actual = resolve_pointer(args, pointer)
    value = constraint.get("value", MISSING)
    if op == "absent":
        return actual is MISSING
    if op == "empty":
        return actual is MISSING or actual is None or actual == "" or (isinstance(actual, list) and not actual)
    if actual is MISSING or value is MISSING:
        return False
    if op == "eq":
        return json_equal(actual, value)
    if op == "in":
        return isinstance(value, list) and any(json_equal(actual, v) for v in value)
    if op == "max_len":
        return isinstance(actual, str) and _kind(value) == "number" and isinstance(value, int) and len(actual) <= value
    # op == "prefix"
    return isinstance(actual, str) and isinstance(value, str) and actual.startswith(value)


def all_constraints_match(constraints: Any, args: Any) -> bool:
    """An order's constraint list matches only if every predicate holds. A malformed list never matches."""
    if constraints is None:
        return True
    if not isinstance(constraints, list):
        return False
    return all(eval_constraint(c, args) for c in constraints)
