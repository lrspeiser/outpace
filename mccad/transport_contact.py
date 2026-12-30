"""CAD-linked three-dimensional ball transport with repeatable contact diagnostics."""

from dataclasses import dataclass
from hashlib import sha256
from math import atan, cos, pi, sin
from random import Random
from typing import Literal
from xml.etree import ElementTree as ET

import numpy as np
from pydantic import Field

from .mixtape_pin import SOURCE, qualification_profile
from .study import digest
from .validation import Strict

PROFILE = qualification_profile()["transport"]
FLOOR = tuple(PROFILE["floor"])
RAMPS = {side: tuple(refs) for side, refs in PROFILE["ramps"].items()}
PINCH = tuple(PROFILE["pinch"])
SEPARATOR = PROFILE["separator"]


class TransportTrial(Strict):
    design: Literal["stock", "cassette"] = "stock"
    seed: int = Field(default=971, ge=0, le=2**31 - 1)
    load: Literal["single", "pair", "crowded", "tray"] = "pair"
    scenario: Literal["nominal", "rim_stop", "reverse"] = "nominal"
    friction: float = Field(default=0.65, ge=0.1, le=1.3)
    roller_surface_m_s: float = Field(default=0.65, ge=0.1, le=2)
    belt_surface_m_s: float = Field(default=0.6, ge=0.1, le=2)
    compliance_s: float = Field(default=0.012, ge=0.008, le=0.03)


@dataclass
class Model:
    xml: str
    provenance: dict
    controls: dict[str, float]
    gates: dict[str, tuple[float, float, float]]
    initial: list[tuple[float, float, float]]


def values(*numbers):
    return " ".join(f"{n:.9g}" for n in numbers)


def roller_reference(rows, identifier):
    a, b = np.array(rows[identifier]["bounds"]).reshape((2, 3)) / 1000
    center = (a + b) / 2
    width = b - a
    if width[0] <= min(width[1], width[2]) or not np.all(width > 0):
        raise ValueError(f"unexpected CAD envelope for roller {identifier}")
    return center.tolist(), float(min(width[1:]) / 2), float(width[0] / 2)


def initial_balls(trial):
    random = Random(trial.seed)
    if trial.load not in PROFILE["layouts"][trial.design]["loads"]:
        raise ValueError("Load is unavailable for this transport layout")
    starts = PROFILE["loads"][trial.load]
    return [
        (x + random.uniform(-0.007, 0.007), y + random.uniform(-0.007, 0.007), z)
        for x, y, z in starts
    ]


def build(tree, trial, timestep=0.001, facets=0):
    if tree["source"] != SOURCE:
        raise ValueError("transport model requires the pinned Mixtape source")
    if timestep <= 0 or trial.compliance_s < 4 * timestep:
        raise ValueError("contact time constant must span at least four steps")
    if facets and (facets < 12 or facets > 96):
        raise ValueError("roller proxies require 12 to 96 facets")
    rows = {row["id"]: row for row in tree["instances"]}
    document = ET.Element("mujoco", model=PROFILE["model"])
    ET.SubElement(document, "compiler", angle="radian", autolimits="true")
    ET.SubElement(
        document,
        "option",
        timestep=str(timestep),
        integrator="implicitfast",
        cone="elliptic",
        iterations="100",
        gravity="0 0 -9.81",
    )
    ET.SubElement(document, "size", memory="32M")
    default = ET.SubElement(document, "default")
    ET.SubElement(
        default,
        "geom",
        condim="6",
        friction=values(trial.friction, 0.004, 0.002),
        solref=values(trial.compliance_s, 1),
        solimp=".85 .95 .012 .5 2",
    )
    asset = ET.SubElement(document, "asset")
    world = ET.SubElement(document, "worldbody")
    actuators = ET.SubElement(document, "actuator")
    provenance, controls, gates = {}, {}, {}

    def box(name, ref, center, half_size, tilt=0.0, basis="assembly proxy"):
        geom = ET.SubElement(
            world,
            "geom",
            name=name,
            type="box",
            pos=values(*center),
            size=values(*half_size),
            euler=values(tilt, 0, 0),
        )
        provenance[name] = {"occurrence": ref, "kind": basis}
        return geom

    def roller(name, ref, sign=1, speed=1.0):
        center, radius, half = roller_reference(rows, ref)
        body = ET.SubElement(world, "body", name=name, pos=values(*center))
        axis = ET.SubElement(
            body, "joint", name=name, type="hinge", axis="1 0 0", damping=".025", armature=".0002"
        )
        if facets:
            mesh_name = "mesh_" + name
            # Same center and radius with inscribed convex prisms at two refinements.
            angles = [2 * pi * j / facets for j in range(facets)]
            points = [(x, radius * cos(a), radius * sin(a)) for x in (-half, half) for a in angles]
            ET.SubElement(
                asset,
                "mesh",
                name=mesh_name,
                vertex=" ".join(values(*p) for p in points),
                inertia="convex",
            )
            ET.SubElement(body, "geom", name=name, type="mesh", mesh=mesh_name, density="1600")
        else:
            ET.SubElement(
                body,
                "geom",
                name=name,
                type="cylinder",
                size=values(radius, half),
                euler=values(0, pi / 2, 0),
                density="1600",
            )
        ET.SubElement(
            actuators,
            "velocity",
            name=name,
            joint=axis.get("name"),
            kv=".20",
            forcelimited="true",
            forcerange="-2 2",
        )
        controls[name] = sign * speed * trial.roller_surface_m_s / radius
        provenance[name] = {
            "occurrence": ref,
            "kind": "inside roller envelope",
            "center_m": center,
            "radius_m": radius,
            "facets": facets,
        }

    def plane_run(name, ref, y0, z0, y1, z1, x, wide):
        angle = atan((z1 - z0) / (y1 - y0))
        box(
            name,
            ref,
            (x, (y0 + y1) / 2, (z0 + z1) / 2 - 0.005),
            (wide, abs(y1 - y0) / 2 / cos(angle), 0.005),
            angle,
            "interpolated support surface",
        )

    layout = PROFILE["layouts"][trial.design]
    for spec in PROFILE["boxes"]:
        box(*spec)
    for spec in PROFILE["planes"]:
        plane_run(*spec)
    for idx, ref in enumerate(FLOOR):
        roller(f"floor_{idx}", ref, 1)
    for i, ref in enumerate(PINCH):
        roller(f"pinch_{i}", ref, -1, 0.85)
    for side in layout["outlets"]:
        plane_run(*PROFILE["supports"][side])
        for index, ref in enumerate(RAMPS[side]):
            roller(f"{side}_ramp_{index}", ref, 1, 0.82)
        for spec in PROFILE["walls"][side]:
            box(*spec)
    if layout.get("separator"):
        item = rows[SEPARATOR]["bounds"]
        a, b = np.array(item).reshape((2, 3)) / 1000
        moving = ET.SubElement(world, "body", name="separator", pos=values(*((a + b) / 2)))
        ET.SubElement(
            moving,
            "joint",
            name="separator",
            type="hinge",
            axis="0 0 1",
            armature=".002",
            damping=".10",
        )
        ET.SubElement(
            moving,
            "geom",
            name="separator",
            type="box",
            size=values((b[0] - a[0]) * 0.47, 0.024, 0.016),
            density="900",
        )
        ET.SubElement(
            actuators,
            "velocity",
            name="separator",
            joint="separator",
            kv=".35",
            forcelimited="true",
            forcerange="-3 3",
        )
        controls["separator"] = 4.0
        provenance["separator"] = {
            "occurrence": SEPARATOR,
            "kind": "rotating separator bar envelope",
        }
    if "belt" in layout:
        belt = box(*layout["belt"])
        # Drive friction is applied below as a velocity-dependent force.
        belt.set("priority", "1")
        belt.set("friction", ".001 .001 .001")
        box(*layout["guide"])
    if "tray" in layout:
        plane_run(*layout["tray"])
        for spec in layout["sides"]:
            box(*spec)
        gate = layout["gate"]
        body = ET.SubElement(world, "body", name="tray_stop", mocap="true", pos=gate["position"])
        ET.SubElement(body, "geom", name="tray_stop", type="box", size=gate["size"])
        gates["tray_stop"] = tuple(map(float, gate["position"].split()))
        provenance["tray_stop"] = {"occurrence": gate["id"], "kind": "actuated gate envelope"}
    if "baffle" in layout:
        box(*layout["baffle"])
    starts = initial_balls(trial)
    for i, initial in enumerate(starts):
        body = ET.SubElement(world, "body", name=f"ball_{i}", pos=values(*initial))
        ET.SubElement(body, "freejoint", name=f"free_{i}")
        ET.SubElement(
            body,
            "geom",
            name=f"fuel_{i}",
            type="sphere",
            size=values(PROFILE["radius_m"]),
            mass=".215",
        )
    xml = ET.tostring(document, encoding="unicode")
    return Model(xml, provenance, controls, gates, starts)


def simulate(tree, trial, *, timestep=0.001, facets=0, duration=7.0, record=False):
    """Advance free rigid balls and deformable contact constraints without routing them."""
    import mujoco as mj

    assembly = build(tree, trial, timestep, facets)
    layout = PROFILE["layouts"][trial.design]
    model = mj.MjModel.from_xml_string(assembly.xml)
    data = mj.MjData(model)
    ids = {i: mj.mj_id2name(model, mj.mjtObj.mjOBJ_GEOM, i) for i in range(model.ngeom)}
    movers = {
        mj.mj_name2id(model, mj.mjtObj.mjOBJ_ACTUATOR, name): speed
        for name, speed in assembly.controls.items()
    }
    body_ids = [
        mj.mj_name2id(model, mj.mjtObj.mjOBJ_BODY, f"ball_{i}")
        for i in range(len(assembly.initial))
    ]
    geom_balls = {
        gid: body_ids.index(int(model.geom_bodyid[gid]))
        for gid in ids
        if ids[gid].startswith("fuel_")
    }
    qpos = [int(model.jnt_qposadr[model.body_jntadr[i]]) for i in body_ids]
    qvel = [int(model.jnt_dofadr[model.body_jntadr[i]]) for i in body_ids]
    events = [
        {"piece": i, "time_s": 0.0, "event": "accepted", "xyz_m": list(p)}
        for i, p in enumerate(assembly.initial)
    ]
    contacts = {}
    first_by_piece = {}
    final = {}
    last_progress = [0.0] * len(body_ids)
    last_pause = [np.asarray(p) for p in assembly.initial]
    last_contact = {}
    last_belt_force = {}
    peak = 0.0
    worst = None
    frames = []
    force = np.zeros(6)

    for step in range(round(duration / timestep)):
        time = float(data.time)
        reversing = trial.scenario == "reverse" and 2.5 <= time < 2.85
        direction = -1 if reversing else 1
        for actuator, value in movers.items():
            data.ctrl[actuator] = value * direction
        data.xfrc_applied[:] = 0
        for piece, normal in last_belt_force.items():
            v = float(data.qvel[qvel[piece]])
            # Tangential drive for this flat belt segment. Limit traction by the
            # solver normal force from the preceding time step.
            data.xfrc_applied[body_ids[piece], 0] = np.clip(
                (direction * trial.belt_surface_m_s - v) * 2.2,
                -min(2.0, normal * 0.85),
                min(2.0, normal * 0.85),
            )
        model.opt.gravity[1] = 3.0 if trial.scenario == "rim_stop" and 0.65 <= time < 0.9 else 0.0
        for joint, home in assembly.gates.items():
            body_id = mj.mj_name2id(model, mj.mjtObj.mjOBJ_BODY, joint)
            gate = layout["gate"]
            fraction = (
                np.clip((time - gate["open_s"]) / gate["travel_s"], 0, 1)
                if trial.load == gate["load"]
                else 0.0
            )
            data.mocap_pos[model.body_mocapid[body_id]] = home
            data.mocap_pos[model.body_mocapid[body_id], 2] += fraction * gate["lift_m"]
        mj.mj_step(model, data)
        now = float(data.time)
        last_belt_force = {}
        touched = set()
        for index in range(data.ncon):
            c = data.contact[index]
            names = [ids[c.geom1], ids[c.geom2]]
            pieces = [geom_balls[j] for j in (c.geom1, c.geom2) if j in geom_balls]
            if not pieces:
                continue
            mj.mj_contactForce(model, data, index, force)
            contact = {
                "geoms": names,
                "occurrences": [assembly.provenance.get(n, {}).get("occurrence", n) for n in names],
                "time_s": round(now, 6),
                "xyz_m": c.pos.tolist(),
                "normal_n": float(force[0]),
                "solver_overlap_mm": max(0.0, -float(c.dist) * 1000),
            }
            pair = tuple(sorted(names))
            if pair not in contacts or contacts[pair]["normal_n"] < force[0]:
                contacts[pair] = contact
            if peak < contact["solver_overlap_mm"]:
                peak = contact["solver_overlap_mm"]
                worst = contact
            for piece in pieces:
                if piece in final:
                    continue
                if piece not in first_by_piece:
                    first_by_piece[piece] = contact
                    events.append({"piece": piece, "event": "first_contact", **contact})
                touched.add(piece)
                last_contact[piece] = contact
                if "belt" in names:
                    last_belt_force[piece] = max(0.0, float(force[0]))
        positions = [data.qpos[i : i + 3].copy() for i in qpos]
        for piece, p in enumerate(positions):
            if piece in final:
                continue
            x, y, z = map(float, p)
            if np.linalg.norm(p - last_pause[piece]) > 0.025:
                last_pause[piece] = p
                last_progress[piece] = now
            side = "right" if x > 0 else "left"
            live_outlet = side in layout["outlets"]
            if (
                live_outlet
                and abs(abs(x) - PROFILE["end_x"]) < 0.09
                and y < PROFILE["end_y"]
                and 0.146 < z < 0.42
            ):
                final[piece] = {"event": "delivered", "outlet": side}
            elif z < -0.09 or abs(x) > 0.55 or abs(y) > 0.8:
                final[piece] = {"event": "lost"}
            elif (
                piece in touched
                and now - last_progress[piece] > 1.4
                and (trial.scenario != "reverse" or now >= 3.35)
            ):
                final[piece] = {"event": "jam", "contact": last_contact[piece]}
            if piece in final:
                final[piece].update({"piece": piece, "time_s": round(now, 6), "xyz_m": p.tolist()})
                events.append(final[piece])
        if record and step % max(1, round(0.025 / timestep)) == 0:
            frames.append(
                {
                    "time_s": round(now, 6),
                    "xyz_m": [p.tolist() for p in positions],
                    "terminal": {str(i): value["event"] for i, value in final.items()},
                }
            )
        if len(final) == len(body_ids):
            break
    for piece, j in enumerate(qpos):
        if piece not in final:
            final[piece] = {
                "piece": piece,
                "event": "retained",
                "time_s": round(float(data.time), 6),
                "xyz_m": data.qpos[j : j + 3].tolist(),
            }
            events.append(final[piece])
    if len(final) != len(assembly.initial) or not all(
        np.all(np.isfinite(frame)) for frame in (data.qpos, data.qvel)
    ):
        raise ValueError("nonfinite simulation or inconsistent piece counts")
    return {
        "source": tree["source"],
        "model_sha256": sha256(assembly.xml.encode()).hexdigest(),
        "case_sha256": digest(trial.model_dump(mode="json")),
        "trial": trial.model_dump(mode="json"),
        "solver": "MuJoCo " + mj.__version__,
        "timestep_s": timestep,
        "roller_facets": facets,
        "acceptance": "digital_only",
        "contact_geometry": assembly.provenance,
        "worst_contact": worst,
        "max_solver_overlap_mm": peak,
        "events": events,
        "first_contacts": first_by_piece,
        "peak_contacts": list(contacts.values()),
        "final": [final[j] for j in range(len(final))],
        "frames": frames,
        "scope": "Uncalibrated dynamic proxies with free rigid balls and soft contacts. Rotor speeds, traction and foam response require guarded measurements.",
    }, assembly.xml


def stability(coarse, fine, *, time_tolerance_s=0.15):
    a, b = coarse["final"], fine["final"]
    if len(a) != len(b) or coarse["case_sha256"] != fine["case_sha256"]:
        raise ValueError("stability compares one identical trial")
    decisions = [
        (x["event"], x.get("outlet")) == (y["event"], y.get("outlet"))
        for x, y in zip(a, b, strict=True)
    ]
    errors = [
        abs(x["time_s"] - y["time_s"])
        for x, y, same in zip(a, b, decisions, strict=True)
        if same and x["event"] in {"delivered", "jam", "lost"}
    ]
    return {
        "same_terminal_decisions": all(decisions),
        "maximum_event_delta_s": max(errors, default=None),
        "within_tolerance": all(decisions) and max(errors, default=0) <= time_tolerance_s,
        "timing_tolerance_s": time_tolerance_s,
    }
