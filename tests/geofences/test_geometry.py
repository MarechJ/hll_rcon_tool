import math

import pytest
from pydantic import ValidationError

from crcon_geofences import (
    Boundary,
    Grid,
    Rectangle,
    StartingEdges,
    Zone,
    evaluate_boundary,
    resolve_boundary,
)

from .conftest import make_reference


def rect(x1=0, y1=0, x2=1000, y2=1000):
    return Rectangle(x_min=x1, y_min=y1, x_max=x2, y_max=y2)


def compiled(reference, *zones):
    return resolve_boundary(
        Boundary(id="boundary", game=reference.game, zones=zones), reference
    )


@pytest.mark.parametrize("mode", ("allow", "deny"))
@pytest.mark.parametrize(
    "point,inside",
    (
        ((0, 0), True),
        ((500, 500, 999), True),
        ((1000, 1000), True),
        ((1001, 500), False),
    ),
)
def test_rectangle_evaluation_and_distance(reference, mode, point, inside):
    result = evaluate_boundary(
        compiled(reference, Zone(id="zone", mode=mode, rectangles=(rect(),))), point
    )
    assert result.permitted is (inside if mode == "allow" else not inside)
    assert result.zone_ids == (("zone",) if mode == "allow" or inside else ())
    assert result.distance_to_boundary_m is not None


def test_allow_union_and_deny_subtraction(reference):
    boundary = compiled(
        reference,
        Zone(id="left", rectangles=(rect(),)),
        Zone(id="right", rectangles=(rect(2000, 0, 3000, 1000),)),
        Zone(id="forbidden", mode="deny", rectangles=(rect(200, 200, 400, 400),)),
    )
    assert evaluate_boundary(boundary, (2500, 500)).zone_ids == ("right",)
    denied = evaluate_boundary(boundary, (300, 300))
    assert denied.state == "prohibited" and denied.zone_ids == ("forbidden",)
    missing = evaluate_boundary(boundary, (1500, 500))
    assert missing.reason == "outside_allowed_zones"
    assert missing.zone_ids == ("left", "right")
    assert missing.boundary_id == "boundary"
    assert missing.distance_to_boundary_m is None


def test_multiple_denied_zones_preserve_all_reasons(reference):
    boundary = compiled(
        reference,
        Zone(id="seeding", mode="deny", rectangles=(rect(),)),
        Zone(id="lastcap", mode="deny", rectangles=(rect(200, 200, 400, 400),)),
    )
    assert evaluate_boundary(boundary, (300, 300)).zone_ids == ("seeding", "lastcap")


@pytest.mark.parametrize("mode,point", (("allow", (1100, 500)), ("deny", (50, 500))))
def test_tolerance_favours_player(reference, mode, point):
    boundary = compiled(reference, Zone(id="zone", mode=mode, rectangles=(rect(),)))
    assert evaluate_boundary(boundary, point).permitted is False
    assert evaluate_boundary(boundary, point, tolerance_cm=100).permitted is True


def test_tolerance_can_remove_narrow_deny_area(reference):
    boundary = compiled(reference, Zone(id="zone", mode="deny", rectangles=(rect(),)))
    result = evaluate_boundary(boundary, (500, 500), tolerance_cm=500)
    assert result.permitted is True
    assert result.distance_to_boundary_m is None


def test_distance_is_unsigned_metres_to_effective_edge(reference):
    boundary = compiled(reference, Zone(id="zone", rectangles=(rect(),)))
    assert evaluate_boundary(boundary, (500, 500)).distance_to_boundary_m == 5
    assert evaluate_boundary(boundary, (1300, 1400)).distance_to_boundary_m == 5
    assert evaluate_boundary(boundary, (1000, 1000)).distance_to_boundary_m == 0
    assert (
        evaluate_boundary(boundary, (500, 500), tolerance_cm=100).distance_to_boundary_m
        == 6
    )


def test_compound_distance_does_not_report_internal_edge(reference):
    boundary = compiled(
        reference,
        Zone(id="union", rectangles=(rect(), rect(500, 0, 1500, 1000))),
    )
    result = evaluate_boundary(boundary, (990, 500))
    assert result.permitted is True
    assert result.distance_to_boundary_m is None


@pytest.mark.parametrize(
    "point",
    (
        None,
        (),
        (1,),
        (1, 2, 3, 4),
        (True, 0),
        ("1", 0),
        (math.nan, 0),
        (0, math.inf),
        (0, 0, math.nan),
        (10**1000, 0),
    ),
)
def test_invalid_positions_are_unavailable(reference, point):
    result = evaluate_boundary(
        compiled(reference, Zone(id="zone", rectangles=(rect(),))), point
    )
    assert result.state == "unavailable"
    assert result.permitted is None
    assert result.reason == "invalid_position"


@pytest.mark.parametrize("tolerance", (-1, True, "1", math.inf, math.nan, 10**1000))
def test_invalid_tolerance_is_unavailable(reference, tolerance):
    result = evaluate_boundary(
        compiled(reference, Zone(id="zone", rectangles=(rect(),))),
        (0, 0),
        tolerance_cm=tolerance,
    )
    assert result.reason == "invalid_tolerance"
    assert result.permitted is None


@pytest.mark.parametrize(
    "kwargs",
    (
        {"x_max": 0},
        {"y_max": -1},
        {"x_min": math.nan},
        {"x_min": True},
        {"x_min": -1e308, "x_max": 1e308},
    ),
)
def test_invalid_rectangles_are_rejected(kwargs):
    fields = {"x_min": 0, "y_min": 0, "x_max": 1000, "y_max": 1000}
    fields.update(kwargs)
    with pytest.raises(ValidationError):
        Rectangle(**fields)


def test_geometry_models_reject_policy_and_are_immutable():
    with pytest.raises(ValidationError):
        Zone(id="zone")
    with pytest.raises(ValidationError):
        Boundary(
            id="boundary",
            game="hll",
            zones=(Zone(id="z", rectangles=(rect(),)),),
            grace_seconds=10,
        )
    with pytest.raises(ValidationError):
        rect().x_min = 2


def test_grid_origin_rectangular_cells_and_numpad(reference):
    boundary = compiled(reference, Zone(id="cells", cells=("B2.7",)))
    shape = boundary.boundary.zones[0].rectangles[0]
    assert shape.x_min == 1100
    assert shape.y_min == -1800
    assert shape.x_max == pytest.approx(1100 + 100 / 3)
    assert shape.y_max == pytest.approx(-1800 + 200 / 3)
    assert evaluate_boundary(boundary, (1110, -1790)).permitted is True
    assert evaluate_boundary(boundary, (1110, -1660)).permitted is False


def test_grid_supports_more_than_ten_rows_and_columns(reference):
    grid = Grid(
        origin_x=0,
        origin_y=0,
        cell_width_cm=100,
        cell_height_cm=200,
        columns=27,
        rows=12,
    )
    shape = grid.cell_rectangle("AA12.3")
    assert shape.x_min == pytest.approx(2600 + 200 / 3)
    assert shape.y_min == pytest.approx(2200 + 400 / 3)
    assert shape.x_max == pytest.approx(2700)
    assert shape.y_max == pytest.approx(2400)


@pytest.mark.parametrize("cell", ("A0", "a1", "A1.0", "A1.10", "0A", "A-1"))
def test_invalid_cells_rejected(cell):
    with pytest.raises(ValidationError):
        Zone(id="bad", cells=(cell,))


def test_cells_outside_actual_grid_are_unavailable(reference):
    boundary = compiled(reference, Zone(id="bad", cells=("A21",)))
    assert boundary.reason == "cell_outside_grid"
    assert evaluate_boundary(boundary, (0, 0)).permitted is None


@pytest.mark.parametrize("game", ("hll", "hllv"))
@pytest.mark.parametrize("counts", ((2, 2, 2, 2, 2), (3, 3, 3, 3, 3), (1, 2, 4, 2, 1)))
@pytest.mark.parametrize("vertical", (False, True))
@pytest.mark.parametrize("team", ("allies", "axis"))
def test_relative_sectors_ignore_objective_counts_and_source_indices(
    game, counts, vertical, team
):
    reference = make_reference(game, counts, vertical)
    definition = Boundary(
        id="lastcap",
        game=game,
        zones=(Zone(id="enemy_home", mode="deny", sectors=(5,)),),
    )
    boundary = resolve_boundary(definition, reference, team=team)
    assert boundary.reason is None
    index = 4 if team == "allies" else 0
    selected = boundary.boundary.zones[0].rectangles[0]
    assert selected == reference.sectors[index].bounds
    centre = (
        (selected.x_min + selected.x_max) / 2,
        (selected.y_min + selected.y_max) / 2,
    )
    assert evaluate_boundary(boundary, centre).permitted is False


def test_sector_shapes_preserve_irregular_playable_footprint(reference):
    sectors = list(reference.sectors)
    sectors[-1] = sectors[-1].model_copy(
        update={"bounds": rect(5000, -1000, 6000, 1000)}
    )
    reference = reference.model_copy(update={"sectors": tuple(sectors)})
    definition = Boundary(
        id="lastcap",
        game="hll",
        zones=(Zone(id="enemy_home", mode="deny", sectors=(5,)),),
    )
    boundary = resolve_boundary(definition, reference, team="allies")
    assert evaluate_boundary(boundary, (5500, 1500)).permitted is True
    assert evaluate_boundary(boundary, (5500, 500)).permitted is False


def test_non_five_sector_layers_support_actual_count():
    reference = make_reference(counts=(1, 4, 1))
    definition = Boundary(id="last", game="hll", zones=(Zone(id="last", sectors=(3,)),))
    assert resolve_boundary(definition, reference, team="allies").boundary is not None
    invalid = definition.model_copy(update={"zones": (Zone(id="last", sectors=(5,)),)})
    assert (
        resolve_boundary(invalid, reference, team="allies").reason
        == "sector_outside_layout"
    )


def test_missing_sector_data_does_not_disable_custom_boundary(reference):
    reference = reference.model_copy(
        update={"sectors": (), "grid": None, "starting_edges": StartingEdges()}
    )
    assert (
        compiled(reference, Zone(id="custom", rectangles=(rect(),))).boundary
        is not None
    )
    missing_grid = compiled(reference, Zone(id="grid", cells=("A1",)))
    assert missing_grid.reason == "missing_grid_geometry"
    definition = Boundary(
        id="sector", game="hll", zones=(Zone(id="sector", sectors=(1,)),)
    )
    assert (
        resolve_boundary(definition, reference, team="allies").reason
        == "unknown_starting_edge"
    )


def test_ambiguous_sector_order_is_unavailable(reference):
    sectors = list(reference.sectors)
    sectors[1] = sectors[1].model_copy(update={"bounds": sectors[0].bounds})
    reference = reference.model_copy(update={"sectors": tuple(sectors)})
    definition = Boundary(
        id="sector", game="hll", zones=(Zone(id="sector", sectors=(1,)),)
    )
    assert (
        resolve_boundary(definition, reference, team="allies").reason
        == "ambiguous_sector_order"
    )


@pytest.mark.parametrize(
    "field,value,reason",
    (
        ("game", "hllv", "game_mismatch"),
        ("map_id", "another", "map_mismatch"),
        ("game_modes", ("offensive",), "game_mode_mismatch"),
        ("layer_ids", ("another",), "layer_mismatch"),
    ),
)
def test_applicability_is_checked(reference, field, value, reason):
    fields = {
        "id": "boundary",
        "game": "hll",
        "zones": (Zone(id="zone", rectangles=(rect(),)),),
    }
    fields[field] = value
    result = resolve_boundary(Boundary(**fields), reference)
    assert result.reason == reason
    assert evaluate_boundary(result, (0, 0)).state == "unavailable"


def test_missing_or_unknown_map_reference_is_unavailable(reference):
    definition = Boundary(
        id="b", game="hll", zones=(Zone(id="z", rectangles=(rect(),)),)
    )
    assert resolve_boundary(definition, None).reason == "missing_map_reference"
    assert (
        resolve_boundary(
            definition, reference.model_copy(update={"map_id": "unknown"})
        ).reason
        == "unknown_map"
    )
