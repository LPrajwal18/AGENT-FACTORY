"""5-field cron matching (minute hour day-of-month month day-of-week), with *, lists, ranges and steps."""

from __future__ import annotations

from datetime import datetime

BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))  # day-of-week 0 and 7 are Sunday


def _field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        rng, _, step = part.partition("/")
        a, b = (lo, hi) if rng == "*" else (int(rng.split("-")[0]), int(rng.split("-")[-1]))
        if step and "-" not in rng and rng != "*":
            b = hi  # "5/15" means from 5 to the end
        if not (lo <= a <= b <= hi):
            raise ValueError(f"cron field {part!r} out of {lo}-{hi}")
        out.update(range(a, b + 1, int(step or 1)))
    return out


def parse(expr: str) -> list[set[int]]:
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(f"cron needs 5 fields, got {expr!r}")
    fields = [_field(p, lo, hi) for p, (lo, hi) in zip(parts, BOUNDS)]
    if 7 in fields[4]:
        fields[4].add(0)
    return fields


def hit(fields: list[set[int]], expr: str, dt: datetime) -> bool:
    mi, h, dom, mon, dow = fields
    day_ok = dt.day in dom, (dt.isoweekday() % 7) in dow
    # classic cron: when both day fields are restricted, either one matching is enough
    restricted = expr.split()[2] != "*" and expr.split()[4] != "*"
    return dt.minute in mi and dt.hour in h and dt.month in mon and (any(day_ok) if restricted else all(day_ok))


def matches(expr: str, dt: datetime) -> bool:
    return hit(parse(expr), expr, dt)
