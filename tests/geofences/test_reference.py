from types import SimpleNamespace

import hllrcon
import pytest
from hllrcon.data.sectors import Grid as HLLGrid
from pydantic import ValidationError

from crcon_geofences import (
    Boundary,
    MapReference,
    Objective,
    Sector,
    Zone,
    get_map_reference,
    reference_from_layer,
    resolve_boundary,
    resolve_objective,
)


def supplied_layer(counts=(1, 2, 4, 2, 1)):
    """Explicit bounds, deliberately independent of the number of candidates."""
    grid = HLLGrid(scale=100, offset=(1000, -500), size=((-5, -2), (4, 1)))
    sectors = []
    for i, count in enumerate(counts):
        start, end = (-5 + 2 * i, -2), (-4 + 2 * i, 1)
        candidates = [
            SimpleNamespace(
                grid_from=start,
                grid_to=end,
                strongpoint=SimpleNamespace(
                    id=f"sector{i}:objective{n}",
                    name=f"Objective {i}/{n}",
                    center=(1000 + i * 100 + n, -500, 200 + n),
                ),
            )
            for n in range(count)
        ]
        sectors.append(
            SimpleNamespace(grid_from=start, grid_to=end, capture_zones=candidates)
        )
    return SimpleNamespace(
        id="same_layer_id",
        map=SimpleNamespace(
            id="same_map_id",
            allies_direction=SimpleNamespace(value="left to right"),
            axis_direction=SimpleNamespace(value="right to left"),
        ),
        game_mode=SimpleNamespace(id="Warfare"),
        grid=grid,
        sectors=sectors,
    )


@pytest.mark.parametrize("game", ("hll", "hllv"))
@pytest.mark.parametrize("counts", ((2, 2, 2, 2, 2), (3, 3, 3, 3, 3), (1, 2, 4, 2, 1)))
def test_adapter_preserves_rectangular_geometry_and_ragged_candidates(game, counts):
    reference = reference_from_layer(game, supplied_layer(counts)).reference
    assert reference is not None
    assert reference.game == game
    assert reference.grid.columns == 10 and reference.grid.rows == 4
    assert reference.grid.bounds.x_min == 500
    assert reference.grid.bounds.y_min == -700
    assert reference.grid.bounds.x_max == 1500
    assert reference.grid.bounds.y_max == -300
    assert [s.index for s in reference.sectors] == [0, 1, 2, 3, 4]
    assert [len(s.objectives) for s in reference.sectors] == list(counts)
    # Each sector remains 200 cm wide regardless of its candidate count.
    assert [s.bounds.x_max - s.bounds.x_min for s in reference.sectors] == [200] * 5
    middle = reference.sectors[2]
    assert len({o.softcap_position for o in middle.objectives}) == 1
    assert len({o.hardcap_position for o in middle.objectives}) == counts[2]
    assert len({o.id for o in middle.objectives}) == counts[2]
    assert reference.starting_edges.allies == "west"
    assert reference.starting_edges.axis == "east"
    assert MapReference.model_validate_json(reference.model_dump_json()) == reference


def test_supplied_zero_objective_location_is_valid(reference):
    objectives = reference.sectors[2].objectives
    assert all(o.softcap_position == (0, 0, 0) for o in objectives)
    selected = resolve_objective(
        reference,
        reference.sectors[2].index,
        {reference.sectors[2].index: objectives[1].id},
    )
    assert selected.objective == objectives[1]
    assert selected.objective.softcap_position == (0, 0, 0)


def test_selections_are_external_and_never_guessed(reference):
    before = reference.model_dump_json()
    index = reference.sectors[0].index
    assert len(reference.sectors[0].objectives) == 1
    # Even a single candidate does not prove the server selected it.
    assert (
        resolve_objective(reference, index, {}).reason == "unknown_objective_selection"
    )
    assert (
        resolve_objective(reference, index, {index: "missing"}).reason
        == "unknown_objective"
    )
    assert resolve_objective(reference, 999, {}).reason == "unknown_sector"
    assert resolve_objective(reference, True, {}).reason == "unknown_sector"
    assert reference.model_dump_json() == before


def test_sector_geometry_does_not_depend_on_objective_selection(reference):
    definition = Boundary(
        id="lastcap", game="hll", zones=(Zone(id="deny", mode="deny", sectors=(5,)),)
    )
    before = resolve_boundary(definition, reference, team="allies")
    for objective in reference.sectors[2].objectives:
        assert (
            resolve_objective(
                reference,
                reference.sectors[2].index,
                {reference.sectors[2].index: objective.id},
            ).objective
            == objective
        )
        assert resolve_boundary(definition, reference, team="allies") == before


def test_points_without_shapes_remain_points(reference):
    objective = Objective(
        id="point_only",
        name="Supplied point",
        hardcap_position=(0, 0, 0),
        softcap_position=(0, 0, 0),
    )
    sector = Sector(index=2, objectives=(objective,))
    assert sector.bounds is None
    assert objective.softcap_bounds is None
    incomplete = reference.model_copy(update={"sectors": (sector,)})
    definition = Boundary(
        id="sector", game="hll", zones=(Zone(id="deny", sectors=(1,)),)
    )
    assert (
        resolve_boundary(definition, incomplete, team="allies").reason
        == "missing_sector_geometry"
    )


def test_duplicate_ids_rejected_but_shared_locations_are_not(reference):
    objective = reference.sectors[0].objectives[0]
    with pytest.raises(ValidationError):
        Sector(index=0, objectives=(objective, objective))
    with pytest.raises(ValidationError):
        MapReference(
            game="hll",
            map_id="m",
            layer_id="l",
            game_mode="warfare",
            sectors=(Sector(index=0), Sector(index=0)),
        )
    assert Sector(
        index=0, objectives=(objective, objective.model_copy(update={"id": "another"}))
    )


def test_catalog_lookup_accepts_game_profile_context():
    layer = hllrcon.HLLLayer.all()[0]
    result = get_map_reference(SimpleNamespace(game="hll"), layer.id.upper())
    assert result.reference is not None
    assert result.reference.layer_id == layer.id


@pytest.mark.parametrize(
    "game,other", (("hll", hllrcon.HLLVLayer), ("hllv", hllrcon.HLLLayer))
)
def test_catalog_lookup_does_not_fall_back_to_other_game(game, other):
    result = get_map_reference(game, other.all()[0].id)
    assert result.reference is None and result.reason == "unknown_layer"
    assert get_map_reference(game, "unknown").reason == "unknown_layer"
    assert get_map_reference(game, "invented_warfare").reason == "unknown_layer"


def test_invalid_game_and_map_metadata_are_explicit():
    assert get_map_reference("another_game", "layer").reason == "unknown_game"
    assert get_map_reference("hll", None).reason == "unknown_layer"
    layer = supplied_layer()
    layer.map.id = "unknown"
    assert reference_from_layer("hll", layer).reason == "unknown_map"
    assert (
        reference_from_layer("hll", SimpleNamespace()).reason == "invalid_map_metadata"
    )


@pytest.mark.parametrize(
    "game,catalog", (("hll", hllrcon.HLLLayer), ("hllv", hllrcon.HLLVLayer))
)
def test_registered_metadata_adapts_without_geometry_guesses(game, catalog):
    for layer in catalog.all():
        result = get_map_reference(game, layer.id)
        assert result.reference is not None, (layer.id, result.reason)
        reference = result.reference
        assert len(reference.sectors) == len(layer.sectors)
        for source, native in zip(layer.sectors, reference.sectors, strict=True):
            assert len(native.objectives) == len(source.capture_zones)
            assert (
                native.bounds.x_min,
                native.bounds.y_min,
            ) == layer.grid.grid_to_world_from(source.grid_from)
            assert (
                native.bounds.x_max,
                native.bounds.y_max,
            ) == layer.grid.grid_to_world_to(source.grid_to)


def test_missing_footprints_do_not_block_unrelated_custom_geometry():
    layer = supplied_layer()
    del layer.sectors[0].grid_from
    del layer.sectors[0].capture_zones[0].grid_from
    reference = reference_from_layer("hll", layer).reference
    assert reference is not None
    assert reference.sectors[0].bounds is None
    assert reference.sectors[0].objectives[0].softcap_bounds is None
    assert reference.sectors[0].objectives[0].softcap_position is None
    definition = Boundary(
        id="custom", game="hll", zones=(Zone(id="cells", cells=("A1",)),)
    )
    assert resolve_boundary(definition, reference).boundary is not None
    relative = Boundary(
        id="relative", game="hll", zones=(Zone(id="sector", sectors=(1,)),)
    )
    assert (
        resolve_boundary(relative, reference, team="allies").reason
        == "missing_sector_geometry"
    )


def test_same_identifiers_remain_game_scoped():
    layer = supplied_layer()
    hll = reference_from_layer("hll", layer).reference
    hllv = reference_from_layer("hllv", layer).reference
    definition = Boundary(id="b", game="hll", zones=(Zone(id="z", cells=("A1",)),))
    assert resolve_boundary(definition, hll).boundary is not None
    assert resolve_boundary(definition, hllv).reason == "game_mismatch"
