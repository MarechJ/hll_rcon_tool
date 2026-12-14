import importlib
import sys
from datetime import timedelta
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from rcon.utils import parse_port


def test_prefixed_port_returns_none():
    # default.env documents prefixing with 127.0.0.1: to disable public HTTP access
    assert parse_port("127.0.0.1:7010") is None


def test_plain_port_is_parsed():
    assert parse_port("7010") == 7010


def test_unset_port_returns_none():
    assert parse_port(None) is None
    assert parse_port("") is None


def _stub_module(monkeypatch, name, **attrs):
    module = ModuleType(name)
    module.__dict__.update(attrs)
    monkeypatch.setitem(sys.modules, name, module)
    return module


@pytest.fixture
def views(monkeypatch):
    # rconweb/api/views.py pulls in Django auth models and rconweb/settings,
    # which need the manage.py project layout. Stub those modules so the
    # view function can be imported and called directly.
    _stub_module(
        monkeypatch,
        "rconweb.settings",
        SECRET_KEY="test",
        TAG_VERSION="test",
    )
    _stub_module(
        monkeypatch,
        "rconweb.api.auth",
        AUTHORIZATION=None,
        RconJsonResponse=MagicMock(),
        api_response=lambda result=None, failed=True, command=None, **kw: {
            "result": result,
            "failed": failed,
            "command": command,
        },
        login_required=lambda *a, **k: lambda f: f,
    )
    _stub_module(
        monkeypatch,
        "rconweb.api.audit_log",
        auto_record_audit=lambda *a, **k: lambda f: f,
        record_audit=MagicMock(),
    )
    _stub_module(
        monkeypatch,
        "rconweb.api.decorators",
        permission_required=lambda *a, **k: lambda f: f,
        require_content_type=lambda *a, **k: lambda f: f,
        require_http_methods=lambda methods: lambda f: f,
    )
    _stub_module(monkeypatch, "rconweb.api.multi_servers", forward_command=MagicMock())
    _stub_module(monkeypatch, "rconweb.api.utils", _get_data=MagicMock())
    sys.modules.pop("rconweb.api.views", None)
    return importlib.import_module("rconweb.api.views")


@pytest.fixture
def get_public_info(monkeypatch, views):
    api = MagicMock()
    api.get_name.return_value = "test server"
    api.get_gamestate.return_value = {
        "current_map": "carentan",
        "next_map": "foy",
        "allied_score": 1,
        "axis_score": 2,
        "num_allied_players": 3,
        "num_axis_players": 4,
        "allied_morale": 50,
        "axis_morale": 50,
        "initial_morale": 50,
        "time_remaining": timedelta(0),
    }
    api.get_slots.return_value = {"current_players": 7, "max_players": 100}
    api.get_votemap_status.return_value = None
    api.get_server_config.return_value = None

    maps_history = MagicMock()
    maps_history.return_value.get_current_map.return_value = None

    user_config = MagicMock()
    user_config.load_from_db.return_value.short_name = "TS"

    monkeypatch.setattr(views, "rcon_api", api)
    monkeypatch.setattr(views, "MapsHistory", maps_history)
    monkeypatch.setattr(views, "RconServerSettingsUserConfig", user_config)

    def call(http_port, https_port):
        monkeypatch.setenv("PUBLIC_STATS_PORT", http_port)
        monkeypatch.setenv("PUBLIC_STATS_PORT_HTTPS", https_port)
        response = views.get_public_info(SimpleNamespace(method="GET"))
        assert response["failed"] is False, response
        return response["result"]["name"]

    return call


def test_get_public_info_prefixed_ports_return_none(get_public_info):
    name = get_public_info("127.0.0.1:7010", "127.0.0.1:7011")
    assert name["public_stats_port"] is None
    assert name["public_stats_port_https"] is None


def test_get_public_info_plain_ports_are_ints(get_public_info):
    name = get_public_info("7010", "7011")
    assert name["public_stats_port"] == 7010
    assert name["public_stats_port_https"] == 7011
