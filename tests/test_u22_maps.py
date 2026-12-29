import pytest

from rcon.game import get_game_profile
from rcon.maps import Environment, GameMode, Team, parse_layer, parse_map_string


@pytest.mark.parametrize("environment", ("day", "dusk", "dawn"))
@pytest.mark.parametrize(
    "mode", ("warfare", "skirmish", "offensiverus", "offensiveger")
)
def test_lake_balaton_layers(environment, mode):
    layer = parse_layer(f"lakebalaton_{mode}_{environment}")
    assert layer.map.pretty_name == "Lake Balaton"
    assert layer.map.allies.name == "rus"
    assert layer.environment == Environment(environment)
    assert layer.image_name == f"lakebalaton-{environment}.webp"
    assert layer.game_mode == (
        GameMode.OFFENSIVE if mode.startswith("offensive") else GameMode(mode)
    )
    assert layer.attackers == {
        "offensiverus": Team.ALLIES,
        "offensiveger": Team.AXIS,
    }.get(mode)
    assert get_game_profile("hll").parse_layer(layer.id) == layer


@pytest.mark.parametrize(
    "layer_id, map_id",
    (
        ("HIL_L_1944_Conquest_Day", "hill400"),
        ("UTA_L_1944_Conquest_Day", "utahbeach"),
        ("smolensk_conquest_day", "smolensk"),
        ("tobruk_conquest_day", "tobruk"),
        ("KHA_L_1943_Conquest_Day", "kharkov"),
        ("kharkov_conquest_day", "kharkov"),
        ("lakebalaton_conquest_day", "lakebalaton"),
    ),
)
def test_u22_conquest_ids(layer_id, map_id):
    layer = parse_layer(layer_id)
    assert layer.map.id == map_id
    assert layer.id.lower() == layer_id.lower()
    assert layer.game_mode == GameMode.CONQUEST
    assert layer.attackers is None


def test_lake_balaton_match_log():
    assert parse_map_string("MATCH START LAKE BALATON DAWN RUS OFFENSIVE") == (
        "LAKE BALATON",
        Environment.DAWN,
        GameMode.OFFENSIVE,
    )
