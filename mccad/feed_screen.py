"""Continuous centerline transport screen for paired, uncalibrated case replay."""

import itertools
from dataclasses import dataclass
from math import dist, exp
from random import Random

from .mixtape_pin import qualification_profile
from .qualification import Event, Run, evaluate


@dataclass
class Piece:
    id: str
    release: float
    route: str
    friction: float
    s: float = 0.0
    v: float = 0.0
    dwell: float = 0.0
    terminal: bool = False
    placed: bool = False
    segment: int = 0


def length(path):
    running = 0
    offsets = [0.0]
    for p, q in itertools.pairwise(path):
        running += dist(p[0], q[0])
        offsets.append(running)
    return offsets


def simulate(design, seed, load, protocol, protocol_sha, source, step=0.002, outlet="both"):
    """Solve a one-degree-of-freedom surrogate. It cannot establish physical throughput."""
    count = protocol["intake_loads"][load]
    delay = protocol["accepted_to_command_delay_s"] + protocol["settling_motion_duration_s"]
    horizon = protocol["horizon_s"]
    rng = Random(seed)
    profile = qualification_profile()["feed"]
    geometry = profile["paths"]
    all_routes = profile["outlets"]
    setup = profile["designs"][design]
    cycle = setup["routes"].get(outlet, setup["routes"]["both"])
    pieces = []
    for idx in range(count):
        route = cycle[idx % len(cycle)]
        pieces.append(
            Piece(
                id=f"fuel-{idx + 1}",
                release=delay + idx * protocol["feed_interval_s"] + rng.uniform(0, 0.025),
                route=route,
                friction=rng.uniform(0.68, 1.28),
            )
        )
    paths = {key: length(path) for key, path in geometry.items()}
    events = [Event(ball=p.id, time_s=0, kind="accepted") for p in pieces]
    events += [
        Event(ball=p.id, time_s=protocol["settling_motion_duration_s"], kind="reseated")
        for p in pieces
    ]
    live = list(pieces)
    for tick in range(round(horizon / step)):
        t = tick * step
        if t < delay:
            continue
        if not live:
            break
        accepted_outlet = set()
        leaders = {}
        for p in sorted(
            live, key=lambda a: (len(geometry[a.route]) - a.segment, paths[a.route][-1] - a.s, a.id)
        ):
            if t < p.release:
                continue
            route = p.route
            end = paths[route][-1]
            if p.segment + 1 < len(paths[route]) - 1 and p.s >= paths[route][p.segment + 1]:
                p.segment += 1
                events.append(
                    Event(
                        ball=p.id,
                        time_s=t,
                        kind="contact",
                        geometry_id=geometry[route][p.segment][1],
                    )
                )
            final_leg = len(geometry[route]) - 1 - p.segment <= 2
            lane = all_routes[route] if final_leg else route
            remaining = end - p.s
            closest = leaders.get(lane)
            if closest is not None:
                maximum = max(0.0, remaining - closest - profile["spacing_m"])
            else:
                maximum = float("inf")
            # Bracket uncertain friction with a seed-locked proxy factor shared across designs.
            nominal = setup["speed"][route]
            nominal *= setup["multipliers"].get(route, {}).get(str(p.segment), 1)
            desired = nominal / (1.45 * p.friction)
            p.v = desired + (p.v - desired) * exp(-step / 0.125)
            advanced = min(p.v * step, maximum)
            p.s += advanced
            p.dwell = p.dwell + step if p.placed and advanced < step * 0.02 else 0.0
            if not p.placed and closest is not None and maximum <= 1e-12:
                p.dwell += max(0.0, t - p.release)
            p.placed |= p.s > 0
            leaders[lane] = end - p.s
            if p.s >= end and lane not in accepted_outlet:
                events.append(
                    Event(ball=p.id, time_s=t, kind="delivered", outlet=all_routes[route])
                )
                p.terminal = True
                accepted_outlet.add(lane)
            elif p.dwell > protocol["jam_dwell_s"]:
                events.append(
                    Event(
                        ball=p.id,
                        time_s=t,
                        kind="jammed",
                        geometry_id=geometry[route][p.segment][1],
                    )
                )
                p.terminal = True
        live = [p for p in live if not p.terminal]
    events.extend(Event(ball=p.id, time_s=horizon, kind="retained") for p in live)
    run = Run(
        design=design,
        seed=seed,
        load=load,
        source=source,
        protocol_sha256=protocol_sha,
        horizon_s=horizon,
        provenance="simulated",
        events=events,
    )
    result = evaluate(run)
    return run, result
