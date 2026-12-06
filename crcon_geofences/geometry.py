"""Pure boundary resolution and spatial queries; no service imports or side effects."""

import math
from collections.abc import Mapping, Sequence
from itertools import pairwise
from numbers import Real

from crcon_geofences.models import (
    Boundary,
    BoundaryResolution,
    Evaluation,
    MapReference,
    ObjectiveSelection,
    Rectangle,
    ResolvedBoundary,
    ResolvedZone,
    Side,
)


def _relative_sectors(reference: MapReference, team: Side | None):
    if team not in ("allies", "axis"):
        return (), "unknown_team"
    edge = getattr(reference.starting_edges, team)
    if edge is None:
        return (), "unknown_starting_edge"
    if not reference.sectors or any(s.bounds is None for s in reference.sectors):
        return (), "missing_sector_geometry"
    # Sector indices and objective counts carry no spatial ordering information.
    horizontal = edge in ("west", "east")
    ordered = sorted(
        reference.sectors,
        key=lambda s: s.bounds.x_min if horizontal else s.bounds.y_min,
        reverse=edge in ("east", "south"),
    )
    # Relative order is only defined for non-overlapping sectors along that axis.
    ascending = ordered if edge in ("west", "north") else list(reversed(ordered))
    for previous, current in pairwise(ascending):
        end = previous.bounds.x_max if horizontal else previous.bounds.y_max
        start = current.bounds.x_min if horizontal else current.bounds.y_min
        if end > start:
            return (), "ambiguous_sector_order"
    return ordered, None


def resolve_boundary(
    definition: Boundary,
    reference: MapReference | None,
    *,
    team: Side | None = None,
) -> BoundaryResolution:
    """Compile supplied geometry for one verified game/map/mode/layer and team."""
    reason = None
    if reference is None:
        reason = "missing_map_reference"
    elif reference.map_id.casefold() == "unknown":
        reason = "unknown_map"
    elif definition.game != reference.game:
        reason = "game_mismatch"
    elif definition.map_id is not None and definition.map_id != reference.map_id:
        reason = "map_mismatch"
    elif definition.game_modes and reference.game_mode not in definition.game_modes:
        reason = "game_mode_mismatch"
    elif definition.layer_ids and reference.layer_id not in definition.layer_ids:
        reason = "layer_mismatch"
    if reason:
        return BoundaryResolution(boundary_id=definition.id, reason=reason)

    sectors = ()
    if any(zone.sectors for zone in definition.zones):
        sectors, reason = _relative_sectors(reference, team)
        if reason:
            return BoundaryResolution(boundary_id=definition.id, reason=reason)
    zones = []
    for zone in definition.zones:
        rectangles = list(zone.rectangles)
        if zone.cells:
            if reference.grid is None:
                return BoundaryResolution(
                    boundary_id=definition.id, reason="missing_grid_geometry"
                )
            try:
                rectangles.extend(reference.grid.cell_rectangle(c) for c in zone.cells)
            except ValueError:
                return BoundaryResolution(
                    boundary_id=definition.id, reason="cell_outside_grid"
                )
        for index in zone.sectors:
            if index > len(sectors):
                return BoundaryResolution(
                    boundary_id=definition.id, reason="sector_outside_layout"
                )
            rectangles.append(sectors[index - 1].bounds)
        zones.append(ResolvedZone(id=zone.id, mode=zone.mode, rectangles=rectangles))
    return BoundaryResolution(
        boundary_id=definition.id,
        boundary=ResolvedBoundary(
            id=definition.id,
            game=reference.game,
            map_id=reference.map_id,
            layer_id=reference.layer_id,
            game_mode=reference.game_mode,
            zones=zones,
        ),
    )


def _tolerated(rectangle: Rectangle, margin: float) -> Rectangle | None:
    if margin == 0:
        return rectangle
    values = (
        rectangle.x_min - margin,
        rectangle.y_min - margin,
        rectangle.x_max + margin,
        rectangle.y_max + margin,
    )
    if not all(math.isfinite(v) for v in values):
        raise ValueError("Tolerance produces non-finite geometry")
    if values[0] >= values[2] or values[1] >= values[3]:
        return None
    return Rectangle(x_min=values[0], y_min=values[1], x_max=values[2], y_max=values[3])


def _finite_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def evaluate_boundary(
    boundary: BoundaryResolution | ResolvedBoundary,
    position: Sequence[float],
    *,
    tolerance_cm: float = 0,
) -> Evaluation:
    """Check XY, validating optional Z. No coordinate is a spawn sentinel here.

    Tolerance expands allow rectangles and contracts deny rectangles. Distance is
    to the effective perimeter for a single rectangle only; compound geometry
    returns None rather than an incorrect distance to an internal shape edge.
    """
    boundary_id = (
        boundary.boundary_id
        if isinstance(boundary, BoundaryResolution)
        else boundary.id
    )

    def unavailable(reason):
        return Evaluation(boundary_id=boundary_id, state="unavailable", reason=reason)

    if isinstance(boundary, BoundaryResolution):
        if boundary.boundary is None:
            return unavailable(boundary.reason or "unresolved_boundary")
        boundary = boundary.boundary
    if not _finite_number(tolerance_cm) or tolerance_cm < 0:
        return unavailable("invalid_tolerance")
    if (
        not isinstance(position, Sequence)
        or len(position) not in (2, 3)
        or any(not _finite_number(value) for value in position)
    ):
        return unavailable("invalid_position")
    x, y = position[:2]
    try:
        shapes = [
            (
                zone,
                tuple(
                    r
                    for rectangle in zone.rectangles
                    if (
                        r := _tolerated(
                            rectangle,
                            tolerance_cm if zone.mode == "allow" else -tolerance_cm,
                        )
                    )
                    is not None
                ),
            )
            for zone in boundary.zones
        ]
    except ValueError:
        return unavailable("invalid_tolerance")
    denied = tuple(
        zone.id
        for zone, rectangles in shapes
        if zone.mode == "deny" and any(r.contains(x, y) for r in rectangles)
    )
    allowed = tuple(
        zone.id
        for zone, rectangles in shapes
        if zone.mode == "allow" and any(r.contains(x, y) for r in rectangles)
    )
    allow_ids = tuple(zone.id for zone in boundary.zones if zone.mode == "allow")
    reason = (
        "denied_zone"
        if denied
        else "outside_allowed_zones"
        if allow_ids and not allowed
        else "permitted"
    )
    zone_ids = denied or (allow_ids if reason == "outside_allowed_zones" else allowed)
    distance = None
    if len(shapes) == 1 and len(shapes[0][1]) == 1:
        value = shapes[0][1][0].distance_to_edge(x, y) / 100
        if math.isfinite(value):
            distance = value
    return Evaluation(
        boundary_id=boundary.id,
        state="permitted" if reason == "permitted" else "prohibited",
        reason=reason,
        zone_ids=zone_ids,
        distance_to_boundary_m=distance,
    )


def resolve_objective(
    reference: MapReference,
    sector_index: int,
    selections: Mapping[int, str],
) -> ObjectiveSelection:
    """Resolve supplied live IDs without mutating or guessing from the catalog."""
    if isinstance(sector_index, bool) or not isinstance(sector_index, int):
        return ObjectiveSelection(reason="unknown_sector")
    sector = next((s for s in reference.sectors if s.index == sector_index), None)
    if sector is None:
        return ObjectiveSelection(reason="unknown_sector")
    selected = selections.get(sector_index)
    if selected is None:
        return ObjectiveSelection(reason="unknown_objective_selection")
    objective = next((o for o in sector.objectives if o.id == selected), None)
    if objective is None:
        return ObjectiveSelection(reason="unknown_objective")
    return ObjectiveSelection(objective=objective)
