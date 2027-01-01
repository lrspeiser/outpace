"""Shared, incremental resource claims in one assembly frame and one time frame."""

import math
from itertools import combinations, pairwise
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

Name = Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[^:\r\n|]+$")]
Text = Annotated[str, Field(min_length=1, max_length=650)]
Amount = Annotated[float, Field(ge=0, le=1e12)]
Point = Annotated[list[float], Field(min_length=3, max_length=3)]


class Limit(Strict):
    name: Name
    unit: Name
    available: Amount
    mode: Literal["sum", "peak"]


class Review(Strict):
    jobs: dict[Name, Annotated[str, Field(min_length=1, max_length=1000)]] = Field(
        min_length=2, max_length=4
    )
    together: str = Field(min_length=1, max_length=1000)
    limits: list[Limit] = Field(default_factory=list, max_length=12)
    reserve: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,32}$")
    timing: int = Field(default=0, ge=0, le=60000)

    @model_validator(mode="after")
    def unique(self):
        names = [v.name.casefold() for v in self.limits]
        if self.reserve:
            names.append("supply")
        if len(set(names)) != len(names) or len({k.casefold() for k in self.jobs}) != len(
            self.jobs
        ):
            raise ValueError("Give each subsystem and each limit a distinct name.")
        if any("://" in k for k in self.jobs):
            raise ValueError("Give each subsystem a short name.")
        return self


def parse(text):
    lines = text.strip().splitlines()
    if not lines or lines[0].lower() not in {"work in parallel", "/parallel"} or len(lines) == 1:
        return None
    jobs, limits, options = {}, [], {}
    for line in lines[1:]:
        if not line.strip():
            continue
        key, _, val = line.partition(":")
        key, val = key.strip(), val.strip()
        if not key or not val:
            raise ValueError("Use one line per subsystem with its name, a colon and a goal.")
        field = key.casefold()
        if field == "limit":
            pieces = [s.strip() for s in val.split("|")]
            if len(pieces) != 4:
                raise ValueError(
                    "Give the limit name, unit, capacity and sum or peak, separated by |."
                )
            name, unit, value, mode = pieces
            limits.append(Limit(name=name, unit=unit, available=float(value), mode=mode))
        elif field in {"together", "timing", "hold out"}:
            field = "reserve" if field == "hold out" else field
            if field in options:
                raise ValueError("Use one shared goal, time allowance and reserved run.")
            options[field] = int(val) if field == "timing" else val
        elif key in jobs:
            raise ValueError("Use distinct subsystem names.")
        else:
            jobs[key] = val
    return Review(jobs=jobs, limits=limits, **options)


class Window(Strict):
    start_ms: int = Field(ge=-3600000, le=3600000)
    duration_ms: int = Field(ge=1, le=7200000)

    def interval(self, timing):
        return self.start_ms - timing, self.start_ms + self.duration_ms + timing


class Claim(Window):
    name: Name
    unit: Name
    amount: Amount


class Zone(Window):
    minimum_mm: Point
    maximum_mm: Point

    @model_validator(mode="after")
    def valid_box(self):
        if not all(a < b for a, b in zip(self.minimum_mm, self.maximum_mm)):
            raise ValueError("Use a nonempty axis-aligned envelope in assembly coordinates.")
        return self


class Proposal(Strict):
    change: Text
    evidence: Text
    objection: Text
    tradeoff: Text
    next_test: Text
    # A proposal is advisory even when all modeled limits pass.
    stance: Literal["agree", "object", "unknown"]
    claims: list[Claim] = Field(max_length=24)
    space: Literal["unchanged", "unknown", "reserved"]
    zones: list[Zone] = Field(max_length=8)

    @model_validator(mode="after")
    def validate_space(self):
        if (self.space == "reserved") != bool(self.zones):
            raise ValueError("Supply boxes only when reserving new space.")
        return self


def development(data):
    rows = data["control_runs"]
    model = data["source_model"]
    # Derive headroom from the development folds only. Keep the reserve out of
    # both proposal rounds, including in any capacity or calibration summary.
    return {
        "runs": len(rows),
        "low_v": min(r["low_v"] for r in rows),
        "limit_v": max(r["limit_v"] for r in rows),
        "fast_mohm": model["fast_mohm"] + (model["wire_mohm"] or 0),
        "slow_mohm": model["slow_mohm"],
        "tau_s": model["tau_s"],
    }


def pulse(claims, timing, circuit=None):
    # Enlarge each interval in both directions to bound every start offset.
    # This can overestimate the load. At constant load a passive first order
    # circuit is monotone, so both endpoints of each segment suffice.
    changes = {}
    for c in claims:
        a, b = c.interval(timing)
        for t, x in ((a, c.amount), (b, -c.amount)):
            changes[t] = changes.get(t, 0) + x
    amps = lag = drop = peak = 0.0
    times = sorted(changes)
    for a, b in pairwise(times):
        amps += changes[a]
        peak = max(peak, amps)
        if circuit:
            end = amps + (lag - amps) * math.exp((a - b) / 1000 / circuit["tau_s"])
            drop = max(
                drop, (amps * circuit["fast_mohm"] + max(lag, end) * circuit["slow_mohm"]) / 1000
            )
            lag = end
    return peak, drop


def check(review, plans, circuit=None):
    issues = []
    readings = []
    demands = {lim.name: lim.unit for lim in review.limits}
    if circuit:
        demands["supply"] = "A"
    if review.reserve and not circuit:
        issues.append("No calibrated power model.")
    if set(plans) != set(review.jobs):
        raise ValueError("Missing a subsystem proposal")
    for name, p in plans.items():
        if p.space == "unknown":
            issues.append(f"{name} has no verified space estimate.")
        if p.stance != "agree":
            issues.append(f"{name} has an open objection or unknown.")
        for c in p.claims:
            if demands.get(c.name) != c.unit:
                issues.append(f"{name} used an unrecognized resource or unit for {c.name}.")
        for key, unit in demands.items():
            if not any(c.name == key and c.unit == unit for c in p.claims):
                issues.append(f"{name} did not estimate {key} in {unit}.")
    for (n, p), (m, q) in combinations(plans.items(), 2):
        for a in p.zones:
            for b in q.zones:
                x, y = a.interval(review.timing)
                u, v = b.interval(review.timing)
                if (
                    x < v
                    and u < y
                    and all(
                        i <= l and k <= j
                        for i, j, k, l in zip(
                            a.minimum_mm, a.maximum_mm, b.minimum_mm, b.maximum_mm
                        )
                    )
                ):
                    issues.append(
                        f"{n} and {m} reserve overlapping space at {max(x, u)}–{min(y, v)} ms."
                    )
    valid = [c for p in plans.values() for c in p.claims if demands.get(c.name) == c.unit]
    for lim in review.limits:
        items = [c for c in valid if c.name == lim.name]
        value = (
            sum(c.amount for c in items) if lim.mode == "sum" else pulse(items, review.timing)[0]
        )
        note = f"{lim.name} · {value:.6g} of {lim.available:.6g} {lim.unit}"
        readings.append(note)
        if value > lim.available:
            issues.append(f"{lim.name} exceeds the shared limit.")
    result = {"readings": readings, "issues": issues}
    if circuit:
        items = [c for c in valid if c.name == "supply"]
        peak, drop = pulse(items, review.timing, circuit)
        floor = circuit["low_v"] - drop
        result.update(peak_a=peak, drop_v=drop, floor_v=floor)
        readings.append(
            f"Extra peak {peak:.2f} A · estimated floor {floor:.3f} V · limit {circuit['limit_v']:.3f} V"
        )
        if floor <= circuit["limit_v"]:
            issues.append("The combined pulses could cross the supply limit.")
    if not demands and sum(bool(p.zones) for p in plans.values()) < 2:
        issues.append("Add a shared limit or space claims from at least two subsystems to compare.")
    result["issues"] = list(dict.fromkeys(issues))
    return result


def regressions(before, after):
    flags = []
    for name, p in before.items():
        q = after[name]
        if p.space == "reserved" and q.space == "unchanged":
            flags.append(f"{name} dropped its space claim. Verify the design still fits.")
        for key, unit in {(c.name, c.unit) for c in p.claims}:

            def total(plan, key=key, unit=unit):
                return sum(
                    c.amount * c.duration_ms for c in plan.claims if (c.name, c.unit) == (key, unit)
                )

            if total(q) < total(p):
                flags.append(f"{name} reduced its {key} request. Verify performance under load.")
    return flags
