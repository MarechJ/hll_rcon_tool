from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from rcon.rcon import PERMA_BAN, TEMP_BAN, HLLRcon, HLLVRcon, Rcon


@pytest.fixture
def ban():
    return {
        "userId": "0002d4b746ad452d8209dd98a9ef2c5c",
        "timeOfBanning": "2026-12-13T10:18:21.652Z",
        "durationHours": 2,
        "banReason": "test",
        "adminName": "Fragger",
    }


@pytest.mark.parametrize("type_", (TEMP_BAN, PERMA_BAN))
@pytest.mark.parametrize(
    "controller, key, other_key",
    (
        (HLLRcon, "userName", "username"),
        (HLLVRcon, "username", "userName"),
    ),
)
@pytest.mark.parametrize("name", ("Player", "", None))
def test_ban_name_variants(ban, type_, controller, key, other_key, name):
    client = object.__new__(controller)
    expected = name or ""
    result = client._struct_ban({**ban, key: name, other_key: "Other game"}, type_)
    assert result["name"] == expected
    assert result["type"] == type_
    assert result["player_id"] == ban["userId"]
    assert result["ban_time"] == ban["timeOfBanning"]
    assert result["reason"] == "test"
    assert result["by"] == "Fragger"
    assert result["raw"] == (
        f'{ban["userId"]} : nickname "{expected}" banned for 2 hours '
        'on 2026.12.13-10.18.21 for "test" by admin "Fragger"'
    )


@pytest.mark.parametrize("controller", (HLLRcon, HLLVRcon))
def test_missing_ban_name_is_empty(ban, controller):
    result = object.__new__(controller)._struct_ban(ban, TEMP_BAN)
    assert result["name"] == ""
    assert 'nickname ""' in result["raw"]


@pytest.mark.parametrize(
    "controller, key, player_id",
    (
        (HLLRcon, "userName", "76561198011213174"),
        (HLLVRcon, "username", "0002d4b746ad452d8209dd98a9ef2c5c"),
    ),
)
@pytest.mark.parametrize("name", ("", "Player"))
def test_ban_lists_and_player_lookup_accept_server_payloads(
    ban, controller, key, player_id, name
):
    client = object.__new__(controller)
    client.exchange = Mock(
        return_value=SimpleNamespace(
            content_dict={"banList": [{**ban, key: name, "userId": player_id}]}
        )
    )
    # Bypass only caching: exercise transport parsing and both ban-list paths.
    client.get_temp_bans = lambda: Rcon.get_temp_bans.__wrapped__(client)
    client.get_perma_bans = lambda: Rcon.get_perma_bans.__wrapped__(client)

    results = client.get_bans()
    assert [result["type"] for result in results] == [TEMP_BAN, PERMA_BAN]
    assert all(result["name"] == name for result in results)
    assert client.get_ban(player_id) == results
    assert client.get_ban("another-player") == []
    client.exchange.assert_any_call("GetTemporaryBans", 2)
    client.exchange.assert_any_call("GetPermanentBans", 2)
