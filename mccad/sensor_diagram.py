"""Bounded, descriptive connectivity for the desktop. No CAD or netlist edits."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

Label = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^\S(?:[^\r\n]*\S)?$")]


class Block(Strict):
    label: Label
    role: Literal["sensor", "controller", "power", "actuator", "device", "unknown"]
    occurrence: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Exact CAD occurrence ID of the sensor or its proposed host part.",
    )
    proposed_mount: bool = Field(
        default=False, description="True for a host part rather than a modeled sensor."
    )


class Link(Strict):
    source: Label
    target: Label
    signal: Label


class SensorDiagram(Strict):
    blocks: list[Block] = Field(min_length=2, max_length=128)
    links: list[Link] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def connected(self):
        names = {b.label for b in self.blocks}
        if len(names) != len(self.blocks):
            raise ValueError("Give each diagram block a unique label")
        ends = set()
        for link in self.links:
            if link.source == link.target:
                raise ValueError("Use two different blocks for each link")
            ends.update((link.source, link.target))
        if names != ends or all(b.role == "unknown" for b in self.blocks):
            raise ValueError("Connect every block by label, including at least one device")
        return self
