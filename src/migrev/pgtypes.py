"""What Postgres does to existing rows when a column changes type."""

import re
from enum import StrEnum, auto

_ALIASES = {
    "int": "integer",
    "int2": "smallint",
    "int4": "integer",
    "int8": "bigint",
    "decimal": "numeric",
    "character varying": "varchar",
    "character": "char",
    "float8": "double precision",
    "float4": "real",
    "bool": "boolean",
    "timestamptz": "timestamp with time zone",
    "timestamp without time zone": "timestamp",
}
_INTEGERS = ["smallint", "integer", "bigint"]
_FRACTIONAL = {"numeric", "real", "double precision"}


class Change(StrEnum):
    NONE = auto()  # catalog only
    REWRITE = auto()
    NARROW = auto()  # existing values may be rejected or lose precision


def _split(type_name: str) -> tuple[str, list[int]]:
    text = " ".join(type_name.lower().split())
    match = re.fullmatch(r"([^()]+?)\s*(?:\(([\d\s,]+)\))?((?: with| without)[^()]+)?", text)
    if match is None:
        return text, []
    base = match.group(1) + (match.group(3) or "")
    params = [int(p) for p in (match.group(2) or "").split(",") if p.strip()]
    return _ALIASES.get(base, base), params


def classify(old_type: str | None, new_type: str) -> Change:
    if not old_type:
        return Change.REWRITE
    (old, old_params), (new, new_params) = _split(old_type), _split(new_type)
    if (old, old_params) == (new, new_params):
        return Change.NONE

    if old in {"varchar", "text"} and new in {"varchar", "text"}:
        if new == "text" or not new_params:
            return Change.NONE
        fits = old == "varchar" and old_params and old_params[0] <= new_params[0]
        return Change.NONE if fits else Change.NARROW

    if old == new == "numeric":
        if not new_params:
            return Change.NONE
        if not old_params:
            return Change.NARROW
        old_scale, new_scale = [*old_params, 0][1], [*new_params, 0][1]
        if new_scale < old_scale or new_params[0] - new_scale < old_params[0] - old_scale:
            return Change.NARROW
        return Change.NONE if new_scale == old_scale else Change.REWRITE

    if old == new and len(old_params) == len(new_params) == 1:
        return Change.NARROW if new_params[0] < old_params[0] else Change.REWRITE

    if old in _INTEGERS and new in _INTEGERS:
        narrower = _INTEGERS.index(new) < _INTEGERS.index(old)
        return Change.NARROW if narrower else Change.REWRITE

    narrowing = (
        (old in _FRACTIONAL and new in _INTEGERS)
        or (old, new) == ("double precision", "real")
        or (old.startswith("timestamp") and new == "date")
    )
    if narrowing:
        return Change.NARROW
    return Change.NONE if (old, new) == ("cidr", "inet") else Change.REWRITE
