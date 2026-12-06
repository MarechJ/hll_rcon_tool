"""Geometry fixtures require no CRCON service initialisation or live servers."""

import pytest

from crcon_geofences import (
    Grid,
    MapReference,
    Objective,
    Rectangle,
    Sector,
    StartingEdges,
)


def make_reference(game="hll", counts=(1, 2, 4, 2, 1), vertical=False):
    sectors = []
    for index, count in enumerate(counts):
        bounds = Rectangle(
            x_min=1000 if vertical else 1000 + index * 1000,
            x_max=5000 if vertical else 2000 + index * 1000,
            y_min=-2000 + index * 1000 if vertical else -2000,
            y_max=-1000 + index * 1000 if vertical else 2000,
        )
        sectors.append(
            Sector(
                index=10 + index * 3,
                bounds=bounds,
                objectives=tuple(
                    Objective(
                        id=f"s{index}:o{n}",
                        name=f"Sector {index}, objective {n}",
                        hardcap_position=(index * 1000 + n * 50, 500, 100),
                        softcap_position=(0, 0, 0),
                        softcap_bounds=bounds,
                    )
                    for n in range(count)
                ),
            )
        )
    return MapReference(
        game=game,
        map_id="test_map",
        layer_id="test_layer",
        game_mode="warfare",
        grid=Grid(
            origin_x=1000,
            origin_y=-2000,
            cell_width_cm=100,
            cell_height_cm=200,
            columns=40 if vertical else len(counts) * 10,
            rows=len(counts) * 5 if vertical else 20,
        ),
        starting_edges=StartingEdges(
            allies="north" if vertical else "west",
            axis="south" if vertical else "east",
        ),
        sectors=sectors,
    )


@pytest.fixture
def reference():
    return make_reference()
