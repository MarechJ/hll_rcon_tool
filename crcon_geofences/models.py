"""Immutable native geometry and reference data. World coordinates are centimetres."""

import math
import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Game = Literal["hll", "hllv"]
Side = Literal["allies", "axis"]
StartEdge = Literal["west", "east", "north", "south"]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
SectorIndex = Annotated[int, Field(strict=True, ge=0)]
Position = tuple[Number, Number, Number]
Cell = Annotated[str, StringConstraints(pattern=r"^[A-Z]+[1-9][0-9]*(?:\.[1-9])?$")]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Rectangle(Model):
    """Axis-aligned world rectangle, including its edges; Z is not constrained."""

    x_min: Number
    y_min: Number
    x_max: Number
    y_max: Number

    @model_validator(mode="after")
    def positive_area(self) -> Self:
        if self.x_min >= self.x_max or self.y_min >= self.y_max:
            raise ValueError("Rectangle must have positive width and height")
        if not math.isfinite(self.x_max - self.x_min) or not math.isfinite(
            self.y_max - self.y_min
        ):
            raise ValueError("Rectangle dimensions must be finite")
        return self

    def contains(self, x: float, y: float) -> bool:
        return self.x_min <= x <= self.x_max and self.y_min <= y <= self.y_max

    def distance_to_edge(self, x: float, y: float) -> float:
        """Unsigned Euclidean distance to this rectangle's perimeter, in cm."""
        if self.contains(x, y):
            return min(x - self.x_min, self.x_max - x, y - self.y_min, self.y_max - y)
        return math.hypot(
            max(self.x_min - x, 0, x - self.x_max),
            max(self.y_min - y, 0, y - self.y_max),
        )


class Grid(Model):
    """A1 starts at origin; columns increase X, rows increase Y independently."""

    origin_x: Number
    origin_y: Number
    cell_width_cm: Annotated[Number, Field(gt=0)]
    cell_height_cm: Annotated[Number, Field(gt=0)]
    columns: PositiveInt
    rows: PositiveInt

    @property
    def bounds(self) -> Rectangle:
        return Rectangle(
            x_min=self.origin_x,
            y_min=self.origin_y,
            x_max=self.origin_x + self.columns * self.cell_width_cm,
            y_max=self.origin_y + self.rows * self.cell_height_cm,
        )

    @model_validator(mode="after")
    def finite_extent(self) -> Self:
        try:
            _ = self.bounds  # Validate computed extents, including overflow.
        except OverflowError as error:
            raise ValueError("Grid dimensions must be finite") from error
        return self

    def cell_rectangle(self, cell: str) -> Rectangle:
        """Resolve A1 / AA12 / A1.7; numpad 7 is the upper-left ninth."""
        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)(?:\.([1-9]))?", cell)
        if not match:
            raise ValueError("Invalid grid cell")
        letters, row, pad = match.groups()
        column = 0
        for letter in letters:
            column = column * 26 + ord(letter) - ord("A") + 1
        column -= 1
        row = int(row) - 1
        if column >= self.columns or row >= self.rows:
            raise ValueError("Cell is outside the grid")
        width, height = self.cell_width_cm, self.cell_height_cm
        x = self.origin_x + column * width
        y = self.origin_y + row * height
        if pad:
            n = int(pad) - 1
            width /= 3
            height /= 3
            x += (n % 3) * width
            y += (2 - n // 3) * height
        return Rectangle(x_min=x, y_min=y, x_max=x + width, y_max=y + height)


class Objective(Model):
    """One candidate. Points do not imply radii, shapes, or live selection."""

    id: Identifier
    name: Identifier
    hardcap_position: Position | None = None
    softcap_position: Position | None = None
    softcap_bounds: Rectangle | None = None


class Sector(Model):
    """Source index is independent of candidate count and team-relative order."""

    index: SectorIndex
    bounds: Rectangle | None = None
    objectives: tuple[Objective, ...] = ()

    @model_validator(mode="after")
    def unique_objectives(self) -> Self:
        ids = [objective.id for objective in self.objectives]
        if len(ids) != len(set(ids)):
            raise ValueError("Objective IDs must be unique within a sector")
        return self


class StartingEdges(Model):
    allies: StartEdge | None = None
    axis: StartEdge | None = None


class MapReference(Model):
    """Supplied reference metadata, independent of live player or objective state."""

    game: Game
    map_id: Identifier
    layer_id: Identifier
    game_mode: Identifier
    grid: Grid | None = None
    starting_edges: StartingEdges = StartingEdges()
    sectors: tuple[Sector, ...] = ()

    @model_validator(mode="after")
    def unique_sectors(self) -> Self:
        indices = [sector.index for sector in self.sectors]
        if len(indices) != len(set(indices)):
            raise ValueError("Source sector indices must be unique")
        return self


class Zone(Model):
    """Union of rectangles, cells and/or one-based sectors from a team's home."""

    id: Identifier
    mode: Literal["allow", "deny"] = "allow"
    rectangles: tuple[Rectangle, ...] = ()
    cells: tuple[Cell, ...] = ()
    sectors: tuple[PositiveInt, ...] = ()

    @model_validator(mode="after")
    def has_geometry(self) -> Self:
        if not (self.rectangles or self.cells or self.sectors):
            raise ValueError("A zone needs geometry")
        if len(set(self.sectors)) != len(self.sectors):
            raise ValueError("Sector selectors must be unique")
        return self


class Boundary(Model):
    """Stored geometry only. No enforcement, scheduling or player exemptions."""

    id: Identifier
    game: Game
    map_id: Identifier | None = None
    game_modes: tuple[Identifier, ...] = ()
    layer_ids: tuple[Identifier, ...] = ()
    zones: Annotated[tuple[Zone, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_zones(self) -> Self:
        ids = [zone.id for zone in self.zones]
        if len(ids) != len(set(ids)):
            raise ValueError("Zone IDs must be unique within a boundary")
        return self


class ResolvedZone(Model):
    id: Identifier
    mode: Literal["allow", "deny"]
    rectangles: Annotated[tuple[Rectangle, ...], Field(min_length=1)]


class ResolvedBoundary(Model):
    id: Identifier
    game: Game
    map_id: Identifier
    layer_id: Identifier
    game_mode: Identifier
    zones: Annotated[tuple[ResolvedZone, ...], Field(min_length=1)]


class BoundaryResolution(Model):
    boundary_id: Identifier
    boundary: ResolvedBoundary | None = None
    reason: str | None = None


class ReferenceResult(Model):
    reference: MapReference | None = None
    reason: str | None = None


class ObjectiveSelection(Model):
    """Resolution of a supplied live selection, not an inference from the catalog."""

    objective: Objective | None = None
    reason: str | None = None


class Evaluation(Model):
    boundary_id: Identifier
    state: Literal["permitted", "prohibited", "unavailable"]
    reason: str
    zone_ids: tuple[str, ...] = ()
    distance_to_boundary_m: Number | None = None

    @property
    def permitted(self) -> bool | None:
        if self.state == "unavailable":
            return None
        return self.state == "permitted"
