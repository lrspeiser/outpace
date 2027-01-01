import asyncio
import math

import pytest

from mccad import chat_tools, desktop_chat, team_review
from mccad.team_constraints import (
    Claim,
    Proposal,
    Zone,
    check,
    development,
    parse,
    pulse,
    regressions,
)

BRIEF = """Work in parallel
Pump: Deliver more water
Heater: Get hot faster
Together: Run both from the same supply.
Limit: Draw | W | 500 | peak
Limit: Mass | kg | 2 | sum"""


def proposal(start=0, demand=310, mass=0.9):
    return Proposal(
        change="Shorter cycle",
        evidence="Pump",
        objection="High draw",
        tradeoff="Time",
        next_test="Measure",
        stance="agree",
        space="unchanged",
        zones=[],
        claims=[
            Claim(name="Draw", unit="W", amount=demand, start_ms=start, duration_ms=100),
            Claim(name="Mass", unit="kg", amount=mass, start_ms=start, duration_ms=100),
        ],
    )


def test_limits():
    assert parse("How do we work in parallel?") is None
    assert parse("Work in parallel") is None
    for invalid in (
        BRIEF + "\nPump: Foo",
        BRIEF + "\nTiming: -1",
        BRIEF.replace("500", "nan"),
        BRIEF.replace("500", "-2"),
        BRIEF.replace("Heater:", "pump:"),
        BRIEF + "\nLimit: mass | g | 5 | sum",
    ):
        with pytest.raises(ValueError):
            parse(invalid)
    plan = parse(BRIEF)
    claims = {"Pump": proposal(), "Heater": proposal(100)}
    assert not check(plan, claims)["issues"]
    assert "Draw exceeds" in check(parse(BRIEF + "\nTiming: 1"), claims)["issues"][0]
    claims["Heater"] = proposal(100, mass=1.2)
    assert "Mass exceeds" in check(plan, claims)["issues"][0]
    claims["Pump"].claims[1].unit = "g"
    assert any("did not estimate" in i for i in check(plan, claims)["issues"])
    claims["Pump"].claims = []
    assert regressions({"Pump": proposal()}, claims)
    with pytest.raises(ValueError):
        check(plan, {"Pump": proposal()})


def test_envelopes():
    zone = Zone(minimum_mm=[1, 2, 3], maximum_mm=[5, 6, 7], start_ms=0, duration_ms=10)
    a, b = proposal(), proposal(100)
    for p in (a, b):
        p.space = "reserved"
        p.zones = [zone]
    plans = {"Pump": a, "Heater": b}
    assert "overlapping" in str(check(parse(BRIEF), plans))
    b.zones = [zone.model_copy(update={"start_ms": 10})]
    assert not check(parse(BRIEF), plans)["issues"]
    assert "overlapping" in str(check(parse(BRIEF + "\nTiming: 3"), plans))
    b.space = "unknown"
    b.zones = []
    assert check(parse(BRIEF), plans)["issues"]


def test_supply():
    data = {
        "control_runs": [{"low_v": 8, "limit_v": 7}],
        "source_model": {"wire_mohm": 1, "fast_mohm": 9, "slow_mohm": 5, "tau_s": 0.1},
    }
    model = development(data)
    data["held"] = {"limit_v": 30, "min_v": 0}
    assert model == development(data)
    c = Claim(name="supply", unit="A", amount=50, start_ms=0, duration_ms=100)
    assert pulse([c], 0, model) == pytest.approx((50, 0.5 + 0.25 * (1 - math.exp(-1))))
    other = c.model_copy(update={"start_ms": 100})
    assert pulse([c, other], 0, model)[1] > pulse([c], 0, model)[1]
    assert pulse([c, other], 1, model)[0] == 100
    plan = parse(BRIEF.split("Limit:")[0] + "Hold out: reserved")
    a, b = proposal(), proposal()
    a.claims, b.claims = [c], [c]
    assert check(plan, {"Pump": a, "Heater": b}, model)["issues"]
    b.claims = [other]
    assert not check(plan, {"Pump": a, "Heater": b}, model)["issues"]


def test_desktop_rounds(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    calls = []
    events = []
    started = []

    async def provider(request, executable, packet):
        calls.append(packet)
        started.append(packet["round"])
        for _ in range(5):
            if started.count(packet["round"]) == 2:
                break
            await asyncio.sleep(0.001)
        assert started.count(packet["round"]) == 2
        if packet["round"] == 1:
            assert "proposals" not in packet
            return proposal()
        assert set(packet["proposals"]) == {"Pump", "Heater"}
        assert packet["combined_check"]["issues"]
        return proposal(200 if packet["name"] == "Heater" else 0)

    monkeypatch.setattr(team_review, "propose", provider)
    monkeypatch.setattr(team_review, "parts", lambda ctx: {"occurrences": 5, "revision": "a" * 64})
    monkeypatch.setattr(desktop_chat, "emit", lambda kind, **kw: events.append((kind, kw)))
    request = desktop_chat.Prompt(
        action="prompt",
        text=BRIEF,
        provider="codex",
        turn="a" * 32,
        context=chat_tools.Context(project="heater", base="a" * 64),
    )
    asyncio.run(desktop_chat.run(request, None))
    assert started == [1, 1, 2, 2]
    posts = [p for e, p in events if e == "team_post"]
    assert len(posts) == 4 and len({p["topic"] for p in posts}) == 2
    assert "Ready for your review" in events[-1][1]["text"]
    assert events[-1][0] == "delta"
    assert all(p["project"] == "heater" and p["turn"] == request.turn for p in posts)


def test_profile_scope_and_pin(tmp_path, monkeypatch):
    ctx = chat_tools.Context(project="heater", base="a" * 64, team_role=True)
    (tmp_path / "context.json").write_text(ctx.model_dump_json())
    server = chat_tools.profile(tmp_path)
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == set(team_review.TOOLS)
    monkeypatch.setattr("mccad.revisions.read", lambda *a: {"revision": "b" * 64})
    with pytest.raises(ValueError, match="assembly changed"):
        team_review.parts(ctx)


def test_reserved_run_never_reaches_a_chat(tmp_path, monkeypatch):
    from mccad import assembly_simulation

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    events = []
    context = chat_tools.Context(
        project="step-cabinet", placement={"thread": "board_1", "revision": 0, "sha": "d" * 64}
    )
    power = {
        "control_runs": [{"low_v": 8, "limit_v": 7}],
        "source_model": {"wire_mohm": 0, "fast_mohm": 10, "slow_mohm": 5, "tau_s": 0.1},
        "held": {"name": "secret_test", "episodes": 1, "min_v": 6.5, "limit_v": 7},
    }

    async def provider(request, executable, packet):
        assert "secret_test" not in str(packet)
        assert "held" not in packet
        p = proposal()
        p.claims = [Claim(name="supply", unit="A", amount=1, start_ms=0, duration_ms=5)]
        return p

    monkeypatch.setattr(assembly_simulation, "simulate", lambda *args: power)
    monkeypatch.setattr(assembly_simulation, "receipt", lambda data: {"evidence": True})
    monkeypatch.setattr(team_review, "propose", provider)
    monkeypatch.setattr(team_review, "parts", lambda ctx: {"occurrences": 5, "revision": 0})
    monkeypatch.setattr(desktop_chat, "emit", lambda kind, **kw: events.append((kind, kw)))
    request = desktop_chat.Prompt(
        action="prompt",
        text=BRIEF.split("Limit:")[0] + "Hold out: secret_test",
        provider="codex",
        turn="b" * 32,
        context=context,
    )
    asyncio.run(desktop_chat.run(request, None))
    assert events[-2][0] == "work_result"
    assert "Hold for review" in events[-1][1]["text"]
    assert "6.500 V" in events[-1][1]["text"]


def test_failed_proposal_stops_peer_and_no_verdict(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    events = []
    cancelled = []

    async def provider(request, executable, packet):
        if packet["name"] == "Heater":
            raise ValueError("No CAD")
        try:
            await asyncio.sleep(20)
        finally:
            cancelled.append(True)

    monkeypatch.setattr(team_review, "propose", provider)
    monkeypatch.setattr(team_review, "parts", lambda ctx: {"occurrences": 5, "revision": "a" * 64})
    monkeypatch.setattr(desktop_chat, "emit", lambda kind, **kw: events.append(kind))
    request = desktop_chat.Prompt(
        action="prompt",
        text=BRIEF,
        provider="codex",
        turn="c" * 32,
        context=chat_tools.Context(project="pump", base="a" * 64),
    )
    with pytest.raises(ExceptionGroup):
        asyncio.run(desktop_chat.run(request, None))
    assert cancelled and "delta" not in events


def test_contact_registers_original(monkeypatch, tmp_path):
    from mccad import assembly_simulation as sim

    seen = []

    class Registered(Exception):
        pass

    def install(path, expected_sha, publish_review):
        seen.append((path, expected_sha, publish_review))
        raise Registered()

    monkeypatch.setattr("mccad.imports.install", install)
    monkeypatch.setattr(sim, "pinned", lambda pin: tmp_path)
    monkeypatch.setattr(sim, "contact_ready", lambda: True)
    ctx = chat_tools.Context(
        project="step-pump", placement={"thread": "board_1", "revision": 0, "sha": "a" * 64}
    )
    with pytest.raises(Registered):
        sim.contact(ctx.placement, {}, tmp_path)
    assert seen == [(tmp_path, "a" * 64, True)]
