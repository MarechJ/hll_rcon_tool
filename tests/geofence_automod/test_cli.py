import json

import pytest
from click.testing import CliRunner
from pydantic import ValidationError

from rcon.geofences.cli import geofences
from rcon.geofences.models import Protection, ProtectionKey, Settings
from rcon.user_config.geofences import GeoFenceUserConfig


def test_example_is_disabled_and_dry_run():
    result = CliRunner().invoke(geofences, ["example"])
    assert result.exit_code == 0, result.output
    config = GeoFenceUserConfig.model_validate_json(result.output)
    assert not config.enabled and config.dry_run
    assert config.manual[0].key.source == "manual"


def test_configure_validates_before_explicit_save(monkeypatch, service, rcon, tmp_path):
    monkeypatch.setattr("rcon.geofences.cli._service", lambda: (rcon, service))
    saves = []
    monkeypatch.setattr(
        GeoFenceUserConfig,
        "save_to_db",
        lambda data, dry_run=False: saves.append((data, dry_run)),
    )
    runner = CliRunner()
    path = tmp_path / "config.json"
    path.write_text(json.dumps(Settings().model_dump(mode="json")))
    assert runner.invoke(geofences, ["configure", str(path)]).exit_code == 0
    assert runner.invoke(geofences, ["configure", str(path), "--apply"]).exit_code == 0
    assert [dry_run for _, dry_run in saves] == [True, False]


def test_override_is_explicitly_targeted(
    monkeypatch, service, requested, rcon, settings, reference
):
    requested()
    monkeypatch.setattr("rcon.geofences.cli._service", lambda: (rcon, service))
    result = CliRunner().invoke(
        geofences, ["override", "seeding", "mid", "force_off", "--persistent"]
    )
    assert result.exit_code == 0, result.output
    assert not service.resolve(settings, reference, "round")[0]
    assert service.registry().overrides[0].target == ProtectionKey(
        source="seeding", protection_id="mid"
    )


def test_manual_configuration_rejects_duplicate_ownership_and_wrong_game(boundary):
    p = Protection(
        key=ProtectionKey(source="manual", protection_id="one"),
        label="One",
        boundary=boundary,
    )
    with pytest.raises(ValidationError):
        Settings(manual=(p, p))
    with pytest.raises(ValidationError):
        Settings(
            manual=(
                p.model_copy(
                    update={"key": ProtectionKey(source="seeding", protection_id="one")}
                ),
            )
        )
    with pytest.raises(ValidationError):
        GeoFenceUserConfig.model_validate(
            {"manual": [p.model_dump(mode="json")]}, context={"game": "hllv"}
        )
