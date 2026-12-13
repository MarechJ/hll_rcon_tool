"""Exercise HTTP wrappers and authoritative map preview without external services."""

import importlib
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest


@pytest.fixture(scope="module")
def web():
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "rconweb"))
    import rconweb

    # Also support pytest having already imported the outer repository package.
    rconweb.__path__.append(str(root / "rconweb" / "rconweb"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "rconweb.settings")
    os.environ.setdefault("DEBUG", "1")
    import django
    from django.test import override_settings

    with patch("api.apps.ApiConfig.ready"):
        django.setup()
        # CLI imports configure Django only for Channels. Install the web apps
        # within a normal test settings override, restoring that CLI configuration.
        actual = importlib.import_module("rconweb.settings")
        with override_settings(INSTALLED_APPS=actual.INSTALLED_APPS):
            yield importlib.import_module("api.geofences")


@pytest.fixture
def http(web, monkeypatch, service):
    from django.test import RequestFactory

    audit = []

    @contextmanager
    def session():
        yield SimpleNamespace(add=audit.append)

    monkeypatch.setattr("api.auth.check_api_key", lambda request: None)
    monkeypatch.setattr("api.audit_log.enter_session", session)
    monkeypatch.setattr(web, "service", lambda: service)

    def request(endpoint, data=None, permissions=(), method=None, raw=False):
        method = method or ("get" if data is None else "post")
        factory = RequestFactory()
        req = getattr(factory, method)(
            f"/api/{endpoint}",
            data=data if raw else json.dumps(data) if data is not None else None,
            content_type="application/json",
        )
        req.user = SimpleNamespace(
            is_authenticated=True,
            username="admin",
            get_username=lambda: "admin",
            has_perm=lambda perm: perm in permissions,
            has_perms=lambda perms: set(perms) <= set(permissions),
        )
        response = getattr(web, endpoint)(req)
        return response.status_code, json.loads(response.content)

    return request, audit


def test_view_authority_enforced_on_status_and_reference(http):
    request, _ = http
    assert request("get_geofence_status")[0] == 403
    code, payload = request(
        "get_geofence_status", permissions=["api.can_view_geofences"]
    )
    assert code == 200 and payload["result"]["runner"]["state"] == "not_running"
    code, payload = request(
        "get_geofence_reference", permissions=["api.can_view_geofences"]
    )
    assert code == 200
    layer = next(
        candidate
        for candidate in payload["result"]["layers"]
        if candidate["layer_id"] == "carentan_warfare"
    )
    assert layer["grid"]["columns"] == 10 and len(layer["sectors"]) == 5


def test_strict_validation_http_error_preserves_locations(http):
    request, _ = http
    code, result = request(
        "validate_geofence_document",
        {"document": '{"enabled":true,"enabled":false}'},
        ["api.can_view_geofences"],
    )
    assert code == 400 and "Duplicate" in result["result"]["errors"][0]["message"]
    code, result = request(
        "validate_geofence_document",
        {"document": '{\n"enabled":\n}'},
        ["api.can_view_geofences"],
    )
    assert code == 400 and result["result"]["errors"][0]["line"] == 3


def test_preview_team_relative_native_geometry_and_scope(http, boundary):
    request, _ = http
    protection = {
        "key": {"source": "manual", "protection_id": "last"},
        "label": "Last",
        "boundary": {
            **boundary.model_dump(mode="json"),
            "zones": [{"id": "last", "mode": "deny", "sectors": [5]}],
        },
    }
    code, result = request(
        "preview_geofence_boundary",
        {"protection": protection, "layer_id": "carentan_warfare"},
        ["api.can_view_geofences"],
    )
    assert code == 200
    a, b = (
        result["result"][team]["boundary"]["zones"][0]["rectangles"][0]
        for team in ("allies", "axis")
    )
    assert a["x_min"] > b["x_min"]
    protection["boundary"]["game"] = "hllv"
    assert (
        request(
            "preview_geofence_boundary",
            {"protection": protection, "layer_id": "carentan_warfare"},
            ["api.can_view_geofences"],
        )[0]
        == 400
    )


def test_save_checks_edit_and_control_permissions_and_audits(http, web, monkeypatch):
    request, audit = http
    observed = []

    def save(scope, config, **kwargs):
        observed.append(kwargs)
        if not kwargs["can_control"]:
            raise PermissionError("Control required")
        return {"config": config, "revision": "new"}

    monkeypatch.setattr(web, "save_configuration", save)
    data = {"document": '{"enabled":true,"dry_run":false}', "revision": "old"}
    assert request("set_geofence_config", data, ["api.can_control_geofences"])[0] == 403
    assert not observed
    assert request("set_geofence_config", data, ["api.can_change_geofences"])[0] == 403
    assert (
        request(
            "set_geofence_config",
            data,
            ["api.can_change_geofences", "api.can_control_geofences"],
        )[0]
        == 200
    )
    assert observed[-1] == {"expected_revision": "old", "can_control": True}
    assert audit[-1].username == "admin" and audit[-1].command == "set_geofence_config"


def test_controls_preserve_manual_config_and_reject_stale_loaded_version(
    http, web, monkeypatch
):
    request, _ = http
    from rcon.user_config.geofences import GeoFenceUserConfig

    config = GeoFenceUserConfig().model_dump(mode="json")
    monkeypatch.setattr(
        web,
        "load_configuration",
        lambda scope: {"config": config, "revision": "current"},
    )
    writes = []

    def save(scope, value, **kwargs):
        writes.append(value)
        return {"config": value, "revision": "new"}

    monkeypatch.setattr(web, "save_configuration", save)
    data = {"enabled": True, "dry_run": True, "revision": "stale"}
    assert (
        request("set_geofence_controls", data, ["api.can_control_geofences"])[0] == 409
    )
    assert not writes
    data["revision"] = "current"
    assert (
        request("set_geofence_controls", data, ["api.can_control_geofences"])[0] == 200
    )
    assert writes[0]["manual"] == config["manual"] and writes[0]["enabled"] is True


def test_override_requires_live_authority_and_retains_source(http, requested, service):
    request, _ = http
    requested()
    data = {
        "target": {"source": "seeding", "protection_id": "mid"},
        "mode": "force_off",
        "persistent": True,
    }
    assert (
        request("set_geofence_override", data, ["api.can_change_geofences"])[0] == 403
    )
    assert (
        request("set_geofence_override", data, ["api.can_control_geofences"])[0] == 200
    )
    registry = service.registry()
    assert len(registry.requests) == 1 and registry.overrides[0].by == "admin"
    data["persistent"] = "false"
    assert (
        request("set_geofence_override", data, ["api.can_control_geofences"])[0] == 400
    )


def test_permissions_migration_matches_models(web):
    from django.apps import apps
    from django.db.migrations.autodetector import MigrationAutodetector
    from django.db.migrations.loader import MigrationLoader
    from django.db.migrations.state import ProjectState

    loader = MigrationLoader(None)
    changes = MigrationAutodetector(
        loader.project_state(), ProjectState.from_apps(apps)
    ).changes(graph=loader.graph)
    assert "api" not in changes


def test_malformed_outer_mutation_body_returns_bad_request(http):
    request, _ = http
    code, _ = request(
        "set_geofence_config", '{"document":', ["api.can_change_geofences"], raw=True
    )
    assert code == 400


def test_vietnam_uses_faction_names_and_scoped_metadata(http, monkeypatch):
    request, _ = http
    monkeypatch.setenv("HLL_GAME", "hllv")
    code, result = request(
        "get_geofence_reference", permissions=["api.can_view_geofences"]
    )
    assert code == 200 and result["result"]["game"] == "hllv"
    layer = result["result"]["layers"][0]
    assert layer["team_names"] == {"allies": "United States", "axis": "NVA"}
    assert layer["team_icons"] == {"allies": "us", "axis": "nva"}
    assert layer["grid"]["cell_width_cm"] > 0 and layer["grid"]["cell_height_cm"] > 0


def test_preview_accepts_geometry_only_and_returns_clean_validation_errors(
    http, boundary
):
    request, _ = http
    data = {
        "boundary": boundary.model_dump(mode="json"),
        "layer_id": "carentan_warfare",
    }
    code, payload = request(
        "preview_geofence_boundary", data, ["api.can_view_geofences"]
    )
    assert code == 200 and payload["result"]["allies"]["boundary"] is not None
    data["boundary"]["zones"][0]["rectangles"] = []
    code, payload = request(
        "preview_geofence_boundary", data, ["api.can_view_geofences"]
    )
    assert code == 400 and payload["result"]["errors"]
    assert "pydantic.dev" not in payload["error"]
    assert "input_value" not in json.dumps(payload)
