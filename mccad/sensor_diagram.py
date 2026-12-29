"""Bounded, descriptive connectivity for the desktop. No CAD or netlist edits."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

Label = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^\S(?:[^\r\n]*\S)?$")]


class Block(Strict):
    label: Label
    function_id: Label | None = None
    bus: Label | None = None
    address: Label | None = None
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
    source_port: Label | None = None
    target_port: Label | None = None
    branch: Label | None = None


class SensorDiagram(Strict):
    blocks: list[Block] = Field(min_length=2, max_length=128)
    links: list[Link] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def connected(self):
        names = {b.label for b in self.blocks}
        if len(names) != len(self.blocks):
            raise ValueError("Give each diagram block a unique label")

        def unique(rows, label):
            if len(rows) != len(set(rows)):
                raise ValueError(
                    f"Duplicate {label}. Use a distinct assignment or leave it unconfirmed."
                )

        unique([(b.function_id or b.label).strip().casefold() for b in self.blocks], "function ID")
        unique(
            [(b.bus.casefold(), b.address.casefold()) for b in self.blocks if b.bus and b.address],
            "bus address",
        )
        unique([(e.source, e.branch.casefold()) for e in self.links if e.branch], "power branch")
        unique(
            [(e.source, e.target, e.signal, e.source_port, e.target_port) for e in self.links],
            "connection",
        )
        ends = set()
        for link in self.links:
            if link.source == link.target:
                raise ValueError("Use two different blocks for each link")
            ends.update((link.source, link.target))
        if names != ends or all(b.role == "unknown" for b in self.blocks):
            raise ValueError("Connect every block by label, including at least one device")
        return self
