"""Data-only simulator plugins. The desktop replays the exact resolved model in a receipt."""

import math
import operator
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Label = Annotated[str, Field(min_length=1, max_length=64)]
Unit = Annotated[str, Field(max_length=18)]
Settings = Annotated[dict[Key, float], Field(max_length=20)]
Operation = Literal[
    "add", "sub", "mul", "div", "pow", "min", "max", "round", "floor", "sin_deg", "cos_deg", "if"
]
# Keep in sync with the offline reader in desktop/Simulation/study.js.
OPS = {
    "add": operator.add,
    "sub": operator.sub,
    "mul": operator.mul,
    "div": operator.truediv,
    "pow": math.pow,
    "min": min,
    "max": max,
    "floor": math.floor,
    "round": lambda x: math.floor(x + 0.5),
    "sin_deg": lambda x: math.sin(math.radians(x)),
    "cos_deg": lambda x: math.cos(math.radians(x)),
    "if": lambda test, yes, no: yes if test else no,
}


class Control(Strict):
    id: Key
    label: Label
    unit: Unit = ""
    kind: Literal["slider", "toggle"] = "slider"
    min: float = 0
    max: float = 1
    step: float = 1
    value: float

    def check(self, value):
        if not self.min <= value <= self.max or not math.isclose(
            (value - self.min) / self.step,
            round((value - self.min) / self.step),
            rel_tol=0,
            abs_tol=1e-7,
        ):
            raise ValueError(f"Outside range or off step for {self.id}")

    @model_validator(mode="after")
    def bounds(self):
        if self.kind == "toggle" and (self.min, self.max, self.step) != (0, 1, 1):
            raise ValueError("Toggles use 0 or 1")
        if not (
            -1e12 <= self.min < self.max <= 1e12
            and self.step > 0
            and 1 <= (self.max - self.min) / self.step <= 1000000
        ):
            raise ValueError("Invalid control range or step")
        self.check(self.max)
        self.check(self.value)
        return self


class Calculation(Strict):
    id: Key
    op: Operation
    args: list[Key | float] = Field(min_length=1, max_length=3)


class Readout(Strict):
    ref: Key
    label: Label
    unit: Unit = ""
    digits: int = Field(default=2, ge=0, le=6)


class Preset(Strict):
    label: Label
    values: Settings


class Study(Strict):
    title: Label
    assumptions: str = Field(min_length=1, max_length=500)
    controls: list[Control] = Field(min_length=1, max_length=20)
    calculations: list[Calculation] = Field(min_length=1, max_length=120)
    outputs: list[Readout] = Field(min_length=1, max_length=16)
    presets: list[Preset] = Field(default_factory=list, max_length=12)

    def check(self, values):
        controls = {c.id: c for c in self.controls}
        for key, value in values.items():
            if key not in controls:
                raise ValueError(f"Unknown control {key}")
            controls[key].check(value)

    @model_validator(mode="after")
    def validate_graph(self):
        seen = set()
        for control in self.controls:
            if control.id in seen:
                raise ValueError("Duplicate control")
            seen.add(control.id)
        for node in self.calculations:
            arity = (
                3
                if node.op == "if"
                else 1
                if node.op in {"floor", "round", "sin_deg", "cos_deg"}
                else 2
            )
            if (
                node.id in seen
                or len(node.args) != arity
                or any(isinstance(arg, str) and arg not in seen for arg in node.args)
            ):
                raise ValueError(
                    f"Invalid arguments, forward reference or duplicate ID at {node.id}"
                )
            seen.add(node.id)
        if any(o.ref not in seen for o in self.outputs) or len(
            {o.ref for o in self.outputs}
        ) != len(self.outputs):
            raise ValueError("Missing or duplicate output")
        for preset in self.presets:
            self.check(preset.values)
        if len(self.model_dump_json().encode()) > 48000:
            raise ValueError("Study too large")
        return self

    def evaluate(self, values):
        self.check(values)
        state = {c.id: values.get(c.id, c.value) for c in self.controls}
        for node in self.calculations:
            args = [state[a] if isinstance(a, str) else a for a in node.args]
            try:
                result = float(OPS[node.op](*args))
                if not math.isfinite(result):
                    raise ValueError
            except (ArithmeticError, ValueError) as exc:
                raise ValueError(f"Undefined result at {node.id}") from exc
            state[node.id] = result
        return {o.ref: state[o.ref] for o in self.outputs}


class InteractiveCase(Strict):
    engine: Literal["interactive"]
    template: Key | None = None
    model: Study | None = None
    values: Settings = Field(default_factory=dict)


@cache
def templates():
    return {
        p.stem: Study.model_validate_json(p.read_bytes())
        for p in sorted(Path(__file__).with_name("simulators").joinpath("studies").glob("*.json"))
    }


def capability():
    return {
        "engine": "interactive",
        "version": "1",
        "available_on_host": True,
        "installed": True,
        "supports": "Editable formula studies. Pass template and optional values by control ID, or supply a complete model. Assumed inputs, no CAD verification.",
        "templates": {
            k: {"title": s.title, "controls": {c.id: c.unit or c.kind for c in s.controls}}
            for k, s in templates().items()
        },
    }


def run(case: InteractiveCase):
    if (case.template is None) == (case.model is None):
        raise ValueError("Supply either template or model")
    model = case.model or templates().get(case.template)
    if model is None:
        raise ValueError("Unknown template. See simulator_catalog.")
    outputs = model.evaluate(case.values)
    resolved = model.model_copy(deep=True)
    for control in resolved.controls:
        control.value = case.values.get(control.id, control.value)
    return {"engine": "interactive", "model": resolved.model_dump(mode="json"), "outputs": outputs}


def receipt(result):
    model = Study.model_validate(result["model"])
    fields = [
        {"label": o.label, "value": f"{result['outputs'][o.ref]:.{o.digits}f} {o.unit}".strip()}
        for o in model.outputs
    ]
    return {
        "tool": "run_simulator",
        "topic": "simulate",
        "title": model.title,
        "component": False,
        "summary": " · ".join(f"{f['label']} {f['value']}" for f in fields[:3])[:220],
        "fields": fields,
        "limited": False,
        "interactiveStudy": model.model_dump_json(),
    }
