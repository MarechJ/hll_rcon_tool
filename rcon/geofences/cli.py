"""Operator controls sharing the canonical browser configuration contract."""

import json

import click

from crcon_geofences import Boundary, Zone
from rcon.cache_utils import get_redis_client
from rcon.geofences.documents import strict_json
from rcon.geofences.models import Protection, ProtectionKey, Response, Scope
from rcon.geofences.service import GeoFenceService
from rcon.rcon import get_rcon
from rcon.user_config.geofences import GeoFenceUserConfig
from rcon.user_config.utils import server_info_for_rcon, user_config_scope


def _service():
    rcon = get_rcon()
    info = server_info_for_rcon(rcon)
    return rcon, GeoFenceService(
        get_redis_client(), Scope(game=info.game, server_number=info.number)
    )


@click.group(name="geofences")
def geofences():
    """Configure manual protections and inspect the hosted GeoFence automod."""


@geofences.command(name="example")
def example():
    """Print a disabled, dry-run example for the current game."""
    from rcon.types import ServerInfo

    game = ServerInfo.from_env().game.value
    protection = Protection(
        key=ProtectionKey(source="manual", protection_id="example"),
        label="Enemy last sector",
        reason="Example configuration; edit before enabling.",
        boundary=Boundary(
            id="example",
            game=game,
            game_modes=("warfare",),
            zones=(Zone(id="last", mode="deny", sectors=(5,)),),
        ),
        response=Response(action="punish"),
    )
    click.echo(GeoFenceUserConfig(manual=(protection,)).model_dump_json(indent=2))


@geofences.command(name="configure")
@click.argument("file", type=click.File("r"))
@click.option(
    "--apply",
    is_flag=True,
    help="Persist this complete configuration after validation.",
)
def configure(file, apply):
    """Validate JSON; use --apply to save it for this game/server."""
    _, service = _service()
    data = strict_json(file.read())
    with user_config_scope(
        game=service.scope.game, server_number=service.scope.server_number
    ):
        GeoFenceUserConfig.save_to_db(data, dry_run=not apply)
    click.echo(
        "Saved GeoFence configuration"
        if apply
        else "Valid GeoFence configuration; no changes saved"
    )


@geofences.command(name="status")
def status():
    """Show configuration, current requests/overrides, and last enforcer status."""
    _, service = _service()
    settings = GeoFenceUserConfig.load_from_db(
        game=service.scope.game, server_number=service.scope.server_number
    )
    click.echo(
        json.dumps(
            {
                "scope": service.scope.model_dump(),
                "config": settings.model_dump(mode="json"),
                "registry": service.registry().model_dump(mode="json"),
                "enforcer": service.get_status(),
            },
            indent=2,
        )
    )


@geofences.command(name="override")
@click.argument("source")
@click.argument("protection_id")
@click.argument("mode", type=click.Choice(("automatic", "force_on", "force_off")))
@click.option(
    "--persistent", is_flag=True, help="Keep this override until explicitly cleared."
)
@click.option(
    "--definition",
    type=click.File("r"),
    help="Full Protection JSON required for force_on.",
)
@click.option("--by", default="GeoFence CLI", show_default=True)
def override(source, protection_id, mode, persistent, definition, by):
    """Override one source/protection; default expiry is the next verified round."""
    rcon, service = _service()
    target = ProtectionKey(source=source, protection_id=protection_id)
    replacement = (
        Protection.model_validate(strict_json(definition.read()))
        if definition
        else None
    )
    round_id = None
    if mode != "automatic" and not persistent:
        from rcon.geofences.runtime import GeoFenceAutomod

        _, round_id, _ = GeoFenceAutomod(rcon, service.redis)._context()
    service.set_manual_override(
        target,
        mode,
        by=by,
        round_id=round_id,
        persistent=persistent,
        replacement=replacement,
    )
    click.echo(f"GeoFence override {mode}: {target.value}")
