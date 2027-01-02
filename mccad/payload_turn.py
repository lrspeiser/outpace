"""Screen free rolling loads on a level moving carrier using a saved CAD run."""

import math
from typing import Literal
from xml.etree import ElementTree as ET

import numpy as np

from .delivery import signed_bytes
from .project_parts import json_file, stored_result


def _vec(v):
    return " ".join(f"{float(x):.10g}" for x in np.ravel(v))


def _sphere_radius(feature):
    if feature["op"] == "sphere":
        return feature["radius"]
    if feature["op"] == "revolve" and feature.get("angle_deg") == 360:
        points = np.asarray(feature["profile"])
        radius = np.linalg.norm(points, axis=1)
        # Only solid, axis-centred profiles that follow a full semicircle.
        r = max(radius)
        if (
            len(points) >= 12
            and min(radius) > 0.998 * r
            and np.min(points[:, 1]) < -0.999 * r
            and np.max(points[:, 1]) > 0.999 * r
            and max(points[:, 0]) > 0.998 * r
            and min(points[:, 0]) >= 0
            and np.max(np.linalg.norm(np.diff(points, axis=0), axis=1)) < r * 0.4
        ):
            return r
    raise ValueError("This rolling-load test needs solid round payloads in CAD.")


def _convex_prism(f):
    if f["op"] not in {"extrude", "extrude_yz"} or f.get("holes"):
        return False
    p = np.array(f["profile"])
    edge = np.roll(p, -1, axis=0) - p
    cross = edge[:, 0] * np.roll(edge[:, 1], -1) - edge[:, 1] * np.roll(edge[:, 0], -1)
    return min(cross) >= 0 or max(cross) <= 0


def _build(root, manifest, loads, floor, friction, dt):
    import mujoco as mj

    plan = json_file(root, manifest, "plan.json")
    props = json_file(root, manifest, "properties.json")
    if not plan or not props:
        raise ValueError(
            "This test needs a completed native CAD assembly with physical properties."
        )
    graph = plan["model"]
    places = plan["placements"]
    roles = props.get("reference_roles", {})
    if not loads:
        loads = sorted(k for k, v in roles.items() if v == "payload")
    if (
        not 1 <= len(loads) <= 8
        or len(set(loads)) != len(loads)
        or any(roles.get(k) != "payload" or k not in places for k in loads)
    ):
        raise ValueError("Choose 1–8 distinct round occurrences tagged payload in the active CAD.")
    fixed = sorted(set(places) - set(roles))
    if (
        not fixed
        or len(fixed) > 512
        or set(loads) != {k for k, v in roles.items() if v == "payload"}
    ):
        raise ValueError("Include all free payloads and use a carrier with up to 512 fixed pieces.")

    def feature(k):
        part = graph["occurrences"][k]["part"]
        return graph["features"][graph["parts"][part]["body"]]

    bounds = props["bounds_mm"]
    centres = np.array([(np.array(bounds[k][:3]) + bounds[k][3:]) / 2 for k in loads])
    radii = np.array([_sphere_radius(feature(k)) for k in loads])
    if min(radii) < 5 or max(radii) > 1000:
        raise ValueError("This time step supports round loads of radius 5 to 1000 mm.")
    options = []
    for k in fixed:
        if feature(k)["op"] != "box" or not np.allclose(places[k]["rotation"], np.eye(3)):
            continue
        x, y, _, u, v, z = bounds[k]
        if all(
            x <= a <= u and y <= b <= v and abs(c - r - z) < 0.2
            for (a, b, c), r in zip(centres, radii)
        ):
            options.append(k)
    if floor is None and len(options) == 1:
        floor = options[0]
    if floor not in options:
        raise ValueError(
            f"Choose a level rectangular support under every load. Candidates: {options}"
        )

    xml = ET.Element("mujoco")
    ET.SubElement(
        xml,
        "option",
        timestep=str(dt),
        gravity="0 0 -9.81",
        integrator="implicitfast",
        cone="elliptic",
        iterations="60",
    )
    ET.SubElement(
        ET.SubElement(xml, "default"),
        "geom",
        friction=f"{friction} 0.001 0.0001",
        condim="3",
        solref=f"{max(dt * 2, min(0.004, min(radii) * 0.00006))} 1",
        solimp=".95 .99 .001",
    )
    assets = ET.SubElement(xml, "asset")
    scene = ET.SubElement(xml, "worldbody")
    hulls, meshes, files = [], {}, {}
    for k in fixed:
        f = feature(k)
        part = graph["occurrences"][k]["part"]
        pose = places[k]
        r = np.array(pose["rotation"])
        q = np.empty(4)
        mj.mju_mat2Quat(q, r.flatten())
        centre = (np.array(bounds[k][:3]) + bounds[k][3:]) / 2000
        if f["op"] == "box":
            shape = {"type": "box", "size": _vec(np.array(f["size"]) / 2000)}
        elif f["op"] == "cylinder":
            shape = {"type": "cylinder", "size": _vec([f["radius"] / 1000, f["height"] / 2000])}
        else:
            # Keep non-primitives in the test. Flag any outcome relying on their hulls.
            if part not in meshes:
                name = f"solid{len(meshes)}"
                raw = signed_bytes(root, manifest, "part-" + part + ".stl")
                if len(raw) > 8_000_000 or sum(map(len, files.values())) + len(raw) > 32_000_000:
                    raise ValueError("Reduce mesh detail for the contact test.")
                files[name + ".stl"] = raw
                ET.SubElement(assets, "mesh", name=name, file=name + ".stl", scale=".001 .001 .001")
                meshes[part] = name
            shape = {"type": "mesh", "mesh": meshes[part]}
            centre = np.array(pose["origin"]) / 1000
            if not _convex_prism(f):
                hulls.append(k)
        ET.SubElement(scene, "geom", name=k, pos=_vec(centre), quat=_vec(q), **shape)
    masses = []
    for k, p, r in zip(loads, centres, radii):
        m = props["occurrences"][k]["mass_g"] / 1000
        if not 0 < m <= 500:
            raise ValueError("Check the assigned payload mass.")
        masses.append(m)
        body = ET.SubElement(scene, "body", name=k, pos=_vec(p / 1000))
        ET.SubElement(body, "freejoint")
        ET.SubElement(body, "geom", name=k, type="sphere", size=str(r / 1000), mass=str(m))
    model = mj.MjModel.from_xml_string(ET.tostring(xml, encoding="unicode"), assets=files or None)
    return model, loads, floor, centres, radii, np.array(masses), bounds, hulls


def solve(
    root,
    manifest,
    *,
    loads=None,
    floor=None,
    speed=2.5,
    radius=1.25,
    direction="left",
    forward="-y",
    friction=0.4,
    dt=0.0005,
):
    """Prescribe a quarter turn, including entry/exit transitions, in the carrier frame."""
    import mujoco as mj

    if (
        direction not in ("left", "right")
        or forward not in ("+x", "-x", "+y", "-y")
        or not 0.25 <= speed <= 6
        or not 0.4 <= radius <= 6
        or speed**2 / radius > 15
        or radius / speed > 3
        or not 0.05 <= friction <= 1.5
    ):
        raise ValueError(
            "Choose a level turn up to 15 m/s², radius/speed ≤ 3 s and friction 0.05–1.5."
        )
    model, loads, floor, start, radii, mass, bounds, hulls = _build(
        root, manifest, loads, floor, friction, dt
    )
    state = mj.MjData(model)
    mj.mj_forward(model, state)
    if any(c.dist < -0.00025 for c in state.contact):
        raise ValueError(
            "Initial collision in the rolling test. Check seating and any convex mesh proxies."
        )
    v = np.zeros(2)
    v["xy".index(forward[1])] = speed * (1 if forward[0] == "+" else -1)
    # Linear yaw-rate ramps. The integral of omega is exactly a quarter revolution.
    omega = (1 if direction == "left" else -1) * speed / radius
    ramp = min(0.25, 0.30 * math.pi / 2 / abs(omega))
    duration = math.pi / 2 / abs(omega) + ramp
    end = duration + 0.45
    x, y, _, u, w, z = bounds[floor]
    left = {}
    first = {}
    peak = 0
    frames = []
    count = round(end / dt)
    sample = set(np.linspace(0, count, 65, dtype=int))
    pos = state.qpos.reshape(-1, 7)
    vel = state.qvel.reshape(-1, 6)
    yaw = 0
    ids = [model.body(k).id for k in loads]
    names = [model.geom(i).name for i in range(model.ngeom)]
    for step in range(count + 1):
        t = step * dt
        coords = pos[:, :3] * 1000
        if step in sample:
            frames.append(
                [round(t, 4), round(math.degrees(yaw), 2), *np.round(coords.flatten(), 2).tolist()]
            )
        for k, (a, b, c), r in zip(loads, coords, radii):
            if (a < x or a > u or b < y or b > w or c < z - 0.5) and k not in left:
                left[k] = round(t, 4)
        for contact in state.contact:
            peak = max(peak, -contact.dist * 1000)
            for i in contact.geom:
                name = names[i]
                if name not in loads:
                    first.setdefault(name, round(t, 4))
        if step == count:
            break
        # Translation, centrifugal, Coriolis and Euler terms for a level turning frame.
        mid = t + dt / 2
        rate = omega * max(0, min(1, mid / ramp, (duration - mid) / ramp))
        alpha = omega / ramp * (1 if mid < ramp else -1 if duration - ramp < mid < duration else 0)
        yaw += dt * rate
        px, py = pos[:, 0], pos[:, 1]
        vx, vy = vel[:, 0], vel[:, 1]
        state.xfrc_applied[ids, 0] = mass * (
            rate * v[1] + rate**2 * px + 2 * rate * vy + alpha * py
        )
        state.xfrc_applied[ids, 1] = mass * (
            -rate * v[0] + rate**2 * py - 2 * rate * vx - alpha * px
        )
        mj.mj_step(model, state)
        if not np.isfinite(state.qpos).all() or any(warning.number for warning in state.warning):
            raise ValueError("Unstable contact solve. No result reported.")
    proxies = sorted(set(hulls) & set(first))
    if peak > min(radii) * 0.03:
        raise ValueError("Contact penetration is too large to interpret this result.")
    return {
        "run": manifest["run"],
        "engine": f"MuJoCo {mj.__version__}",
        "loads": loads,
        "floor": floor,
        "speed": speed,
        "radius": radius,
        "direction": direction,
        "forward": forward,
        "friction": friction,
        "peak_lateral_m_s2": round(speed**2 / radius, 3),
        "timestep_s": dt,
        "start_mm": start.tolist(),
        "radius_mm": radii.tolist(),
        "mass_g": (mass * 1000).round(3).tolist(),
        "retained": len(loads) - len(left),
        "first_exit_s": left,
        "first_contact_s": first,
        "proxy_contacts": proxies,
        "hull_count": len(hulls),
        "peak_penetration_mm": round(peak, 4),
        "turn_seconds": round(duration, 4),
        "frames": frames,
        "criterion": "Each centre must stay above the support footprint throughout the turn and 0.45 s coast.",
        "limits": "Level rigid load screen. Assumed friction, no deformation, drive slip or bounce calibration. Complex fixed parts use convex hulls.",
    }


def register(server, current):
    @server.tool()
    def test_payload_turn(
        run: str,
        speed_m_s: float = 2.5,
        radius_m: float = 1.25,
        direction: Literal["left", "right"] = "left",
        forward: Literal["+x", "-x", "+y", "-y"] = "-y",
        friction: float = 0.4,
        floor: str | None = None,
    ) -> dict:
        """Replay a 90° turn with all spherical payloads on a level rectangular support in the current native CAD. +Z up. Reads actual parts, poses and mass. Forward is the local direction of travel. Use matching values across versions. The floor ID can be inferred. Reports first exit from the support, not loss from the entire vehicle. Assumptions are screening values. The replay appears in chat."""
        request = current()
        if run != request.run:
            raise ValueError("CAD changed. Read manufacturing_parts for the current run.")
        root, manifest = stored_result(request.run)
        if (
            manifest.get("project") != request.project
            or manifest.get("branch", "main") != request.branch
            or manifest.get("iteration_phase")
            or manifest.get("status") not in {"preview", "exploratory"}
        ):
            raise ValueError("Open the completed CAD on this project and branch.")
        return solve(
            root,
            manifest,
            speed=speed_m_s,
            radius=radius_m,
            direction=direction,
            forward=forward,
            friction=friction,
            floor=floor,
        )
