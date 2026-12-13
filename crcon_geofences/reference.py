"""Offline adapter for the existing hllrcon metadata; no RCON client is created."""

from typing import TYPE_CHECKING, Protocol

from crcon_geofences.models import (
    Game,
    Grid,
    MapReference,
    Objective,
    Rectangle,
    ReferenceResult,
    Sector,
    StartingEdges,
)

if TYPE_CHECKING:
    from hllrcon import AnyLayer

_START_EDGES = {
    "left to right": "west",
    "right to left": "east",
    "top to bottom": "north",
    "bottom to top": "south",
}


class GameContext(Protocol):
    """Satisfied by CRCON's GameProfile without importing its service package."""

    @property
    def game(self) -> str: ...


def reference_from_layer(game: Game, layer: "AnyLayer") -> ReferenceResult:
    """Adapt supplied catalog data, preserving source sector and objective IDs.

    Sector/softcap rectangles come directly from metadata bounds, never candidate
    counts. Softcap points are rectangle centres at Z=0; hardcap centres retain Z.
    The caller is responsible for supplying a registered layer for the given game;
    use get_map_reference for catalog-checked lookup.
    """
    if game not in ("hll", "hllv"):
        return ReferenceResult(reason="unknown_game")
    try:
        if layer.map.id.casefold() == "unknown":
            return ReferenceResult(reason="unknown_map")
        raw_grid = layer.grid
        (min_x, min_y), (max_x, max_y) = raw_grid.size
        origin_x, origin_y = raw_grid.grid_to_world_from((min_x, min_y))
        grid = Grid(
            origin_x=origin_x,
            origin_y=origin_y,
            cell_width_cm=raw_grid.scale,
            cell_height_cm=raw_grid.scale,
            columns=max_x - min_x + 1,
            rows=max_y - min_y + 1,
        )

        def bounds(item):
            try:
                x_min, y_min = raw_grid.grid_to_world_from(item.grid_from)
                x_max, y_max = raw_grid.grid_to_world_to(item.grid_to)
                return Rectangle(x_min=x_min, y_min=y_min, x_max=x_max, y_max=y_max)
            except (AttributeError, TypeError, ValueError, OverflowError):
                # Unknown footprints do not invalidate unrelated custom geometry.
                return None

        sectors = []
        for index, sector in enumerate(layer.sectors):
            objectives = []
            for capture in sector.capture_zones:
                softcap = bounds(capture)
                objectives.append(
                    Objective(
                        id=capture.strongpoint.id,
                        name=capture.strongpoint.name,
                        hardcap_position=capture.strongpoint.center,
                        softcap_position=(
                            softcap.x_min + (softcap.x_max - softcap.x_min) / 2,
                            softcap.y_min + (softcap.y_max - softcap.y_min) / 2,
                            0,
                        )
                        if softcap is not None
                        else None,
                        softcap_bounds=softcap,
                    )
                )
            sectors.append(
                Sector(index=index, bounds=bounds(sector), objectives=objectives)
            )
        reference = MapReference(
            game=game,
            map_id=layer.map.id,
            layer_id=layer.id,
            game_mode=layer.game_mode.id.lower(),
            grid=grid,
            sectors=sectors,
            starting_edges=StartingEdges(
                allies=_START_EDGES.get(layer.map.allies_direction.value),
                axis=_START_EDGES.get(layer.map.axis_direction.value),
            ),
        )
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return ReferenceResult(reason="invalid_map_metadata")
    return ReferenceResult(reference=reference)


def get_map_reference(context: Game | GameContext, layer_id: str) -> ReferenceResult:
    """Look up a registered layer in the explicit game's catalog, entirely offline.

    Accepts a game ID or CRCON GameProfile. Never calls by_id, whose dynamic
    fallback can invent geometry for an unknown map. No WW2 fallback for Vietnam.
    """
    game = context if isinstance(context, str) else context.game
    if game not in ("hll", "hllv"):
        return ReferenceResult(reason="unknown_game")
    if not isinstance(layer_id, str):
        return ReferenceResult(reason="unknown_layer")
    import hllrcon

    catalog = hllrcon.HLLLayer if game == "hll" else hllrcon.HLLVLayer
    layer = next(
        (
            candidate
            for candidate in catalog.all()
            if candidate.id.casefold() == layer_id.casefold()
        ),
        None,
    )
    if layer is None:
        return ReferenceResult(reason="unknown_layer")
    return reference_from_layer(game, layer)
