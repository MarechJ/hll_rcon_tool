import inspect
import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

import click
import pydantic
from sqlalchemy import func as pg_func
from sqlalchemy import select, text

import rcon.expiring_vips.service
import rcon.seed_vip.service
import rcon.user_config
import rcon.user_config.utils
import rcon.watch_killrate
from rcon import auto_settings, broadcast, routines
from rcon.automods import automod
from rcon.blacklist import BlacklistCommandHandler
from rcon.cache_utils import RedisCached, get_redis_pool, invalidates
from rcon.commands import HLLCommandFailedError
from rcon.discord_chat import get_handler
from rcon.geofences.cli import geofences
from rcon.logs.loop import LogLoop, load_generic_hooks
from rcon.logs.recorder import LogRecorder
from rcon.logs.stream import LogStream
from rcon.models import PlayerID, VipListRecord, enter_session, install_unaccent
from rcon.player_stats import live_stats_loop
from rcon.rcon import get_rcon
from rcon.steam_utils import enrich_db_users
from rcon.types import GameEnum, ServerInfo
from rcon.user_config.auto_settings import AutoSettingsConfig
from rcon.user_config.log_stream import LogStreamUserConfig
from rcon.user_config.webhooks import (
    BaseMentionWebhookUserConfig,
    BaseUserConfig,
    BaseWebhookUserConfig,
)
from rcon.utils import ApiKey, get_server_number
from rcon.vip_sync_handler import VipSyncCommandHandler
from rcon.vip_sync_runner import synchronize_gameserver_vips
from rcon.vip_sync_service import VipSyncDatabaseUnavailableError
from rcon.vote_map import VoteMap

logger = logging.getLogger(__name__)


def _current_game() -> str:
    game = ServerInfo.from_env().game
    if game is None:
        raise ValueError("HLL_GAME is not set")
    return game.value


@click.group()
def cli():
    pass


cli.add_command(geofences)


@cli.command(name="live_stats_loop")
def run_stats_loop():
    try:
        live_stats_loop()
    except KeyboardInterrupt:
        sys.exit(0)
    except:  # noqa
        logger.exception("Stats loop stopped")
        sys.exit(1)


@cli.command(name="enrich_db_users")
def run_enrich_db_users():
    try:
        enrich_db_users()
    except Exception:
        logger.exception("DB users enrichment stopped: %s")
        sys.exit(1)


@cli.command(name="log_loop")
def run_log_loop():
    # Invalidate the cache on startup so it always loads user settings
    # since they might have been set through the CLI, etc.
    with invalidates(load_generic_hooks, get_handler):
        try:
            LogLoop().run()
        except:  # noqa
            logger.exception("Chat recorder stopped")
            sys.exit(1)


@cli.command(name="log_stream")
def run_log_stream():
    try:
        config = LogStreamUserConfig.load_from_db()
        stream = LogStream()
        stream.clear()
        if config.enabled:
            stream.run()
    except:  # noqa
        logger.exception("Log stream stopped")
        sys.exit(1)


@cli.command(name="broadcast_loop")
def run_broadcast_loop():
    broadcast.run()


@cli.command(name="auto_settings")
def auto_settings_loop():
    auto_settings.run()


@cli.command(name="routines")
def run_routines():
    routines.run()


@cli.command(name="expiring_vips")
def run_expiring_vips():
    rcon.expiring_vips.service.run()


@cli.command(name="vip-list-sync")
@click.option(
    "--apply",
    "apply_changes",
    is_flag=True,
    help="Apply the synchronization plan to the gameserver.",
)
@click.option(
    "--server-number",
    type=click.IntRange(min=1, max=32),
    default=None,
    help="CRCON server number. Defaults to SERVER_NUMBER.",
)
def run_vip_list_sync(
    apply_changes: bool,
    server_number: int | None,
):
    """Plan or apply VIP List synchronization.

    The command is a dry-run unless --apply is explicitly supplied.
    """
    if server_number is None:
        server_number = int(get_server_number())

    try:
        result = synchronize_gameserver_vips(
            server_number=server_number,
            dry_run=not apply_changes,
        )
    except (VipSyncDatabaseUnavailableError, HLLCommandFailedError) as exc:
        raise click.ClickException(str(exc)) from exc

    summary = {
        "server_number": server_number,
        "dry_run": result.execution.dry_run,
        "planned_additions": len(result.plan.to_add),
        "planned_removals": len(result.plan.to_remove),
        "added": sorted(result.execution.added),
        "removed": sorted(result.execution.removed),
        "skipped_additions": len(result.execution.skipped_additions),
        "skipped_removals": len(result.execution.skipped_removals),
        "failures": [
            {
                "action": failure.action,
                "player_id": failure.player_id,
                "error": failure.error,
            }
            for failure in result.execution.failures
        ],
    }

    click.echo(json.dumps(summary, sort_keys=True))

    if not result.execution.successful:
        raise click.ClickException(
            f"VIP synchronization completed with "
            f"{len(result.execution.failures)} failure(s)"
        )


@cli.command(name="seed_vip")
def run_seed_vip():
    try:
        rcon.seed_vip.service.run()
    except:  # noqa
        logger.exception("seed VIP stopped")
        sys.exit(1)


@cli.command(name="watch_killrate")
def watch_killrate():
    try:
        rcon.watch_killrate.run()
    except:  # noqa
        logger.exception("Watch_KillRate stopped")
        sys.exit(1)


@cli.command(name="automod")
def run_automod():
    automod.run()


@cli.command(name="blacklists")
def run_blacklists():
    BlacklistCommandHandler().run()


@cli.command(name="vip-list-sync-handler")
def run_vip_list_sync_handler():
    VipSyncCommandHandler().run()


@cli.command(name="log_recorder")
@click.option("-t", "--frequency-min", required=False)
@click.option("-i", "--interval", default=10)
@click.option("-n", "--now", is_flag=True)
def run_log_recorder(interval, frequency_min, now):
    if frequency_min and interval:
        raise Exception("Cannot have frequency-min and interval at the same time")  # noqa
    if frequency_min:
        interval = frequency_min * 60
    LogRecorder(interval).run(run_immediately=now)


def init(force=False):
    install_unaccent()


@cli.command(name="init_db")
@click.option("--force", default=False, is_flag=True)
def do_init(force):
    init(force)


@cli.command(name="set_map_rotation")
@click.argument("maps", nargs=-1)
def maprot(maps):
    ctl = get_rcon()
    ctl.set_map_rotation(list(maps))


@cli.command(name="register_api")
def register():
    ApiKey().generate_key()


@cli.command(name="unregister_api")
def unregister():
    ApiKey().delete_key()


@cli.command(name="import_vips")
@click.argument("file", type=click.File("r"))
@click.option("-p", "--prefix", default="")
def importvips(file, prefix):
    ctl = get_rcon()
    for line in file:
        line = line.strip()
        player_id, name = line.split(" ", 1)
        ctl.add_vip(player_id=player_id, description=f"{prefix}{name}")


@cli.command(name="clear_cache")
def clear():
    RedisCached.clear_all_caches(get_redis_pool())


@cli.command
def export_vips():
    ctl = get_rcon()
    print("/n".join(f"{d['player_id']} {d['name']}" for d in ctl.get_vip_ids()))


def do_print(func):
    def wrap(*args, **kwargs):
        from pprint import pprint

        res = func(*args, **kwargs)
        pprint(res)
        return res

    return wrap


@cli.command(name="reprocess-games")
@click.argument("start_day_offset", type=int)
@click.option(
    "--end-day-offset",
    type=int,
    default=0,
    help="The number of days relative to now at which you want the reprocessing to end. For example if you set 1, the reprocessing will stop at yesterday",
)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Set this flag if you want the existing stats to be overriden. Otherwise they will just log an error and we move on to the next",
)
def process_games(start_day_offset, end_day_offset=0, force=False):
    from sqlalchemy import and_
    from sqlalchemy.exc import IntegrityError

    from rcon.models import Maps, enter_session
    from rcon.workers import record_stats_from_map

    start_date = datetime.now(tz=UTC) - timedelta(days=start_day_offset)
    start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
    end_date = datetime.now(tz=UTC) - timedelta(days=end_day_offset)
    end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999)

    print("Reprocessing date range: ", start_date, end_date)
    with enter_session() as sess:
        all_maps = (
            sess.query(Maps)
            .filter(and_(Maps.start > start_date, Maps.start < end_date))
            .all()
        )
        print(f"Found {len(all_maps)} games to reprocess")
        for map_ in all_maps:
            print("Reprocessing map: ", map_.to_dict())
            try:
                # TODO we could attempt to find the temporary cached stats in redis for the match
                record_stats_from_map(sess, map_, None, force=force)
                sess.commit()
                print("Done")
            except IntegrityError as e:
                sess.rollback()
                # logger.exception("Failed")
                print(
                    "Can't re-process stats. Probably already exist. Set force flag to override. Error msg: ",
                    repr(e),
                )
                continue


def _models_to_exclude():
    """Return model classes that do not map directly to a user config"""
    # Any sort of parent class that doesn't directly map to a user config
    # should be excluded
    return {
        BaseWebhookUserConfig.__name__,
        BaseMentionWebhookUserConfig.__name__,
        BaseUserConfig.__name__,
    }


@cli.command(name="get_user_settings")
@click.argument("server", type=int)
@click.argument("output", type=click.Path())
@click.option(
    "--output-server",
    type=int,
    default=None,
    help="The server number to export for (if different)",
)
@click.option(
    "--game",
    type=click.Choice([game.value for game in GameEnum]),
    default=_current_game,
    show_default="HLL_GAME",
    help="Game whose settings should be exported.",
)
def get_user_setting(
    server: int, output: click.Path, output_server=None, game=GameEnum.HLL_WW2.value
):
    """Dump all user settings for SERVER to OUTPUT file.

    SERVER: The server number (SERVER_NUMBER as set in the compose files).

    Only configured settings are dumped, never defaults.
    """
    if output_server is None:
        output_server = server

    key_format = "{server}_{cls_name}"

    keys_to_models: dict[str, BaseUserConfig] = {
        model.__name__: model
        for model in rcon.user_config.utils.all_subclasses(BaseUserConfig)
    }

    # CLI operations can target a scope other than the current process, so pass
    # both identity dimensions explicitly.
    dump: dict[str, Any] = {}
    for model in keys_to_models.values():
        output_key = key_format.format(server=output_server, cls_name=model.NAME)
        value = rcon.user_config.utils.get_user_config(
            model.NAME, game=game, server_number=server
        )
        if value:
            config = model.model_validate(
                value,
                context=rcon.user_config.utils.user_config_validation_context(
                    game=game, server_number=server
                ),
            )
            dump[output_key] = config.model_dump()

    # Keep the legacy export key format for backwards-compatible files.
    auto_settings_output_key = f"{output_server}_auto_settings"
    auto_settings_model = rcon.user_config.utils.get_user_config(
        AutoSettingsConfig.NAME,
        game=game,
        server_number=server,
    )
    if auto_settings_model:
        dump[auto_settings_output_key] = auto_settings_model

    with open(str(output), "w") as fp:
        fp.write(json.dumps(dump, indent=2))

    print("Done")


@cli.command(name="set_user_settings")
@click.argument("server", type=int)
@click.argument("input", type=click.Path())
@click.option("--dry-run", type=bool, default=True, help="Validate settings only")
@click.option(
    "--game",
    type=click.Choice([game.value for game in GameEnum]),
    default=_current_game,
    show_default="HLL_GAME",
    help="Game whose settings should be imported.",
)
def set_user_settings(
    server: int,
    input: click.Path,
    dry_run=True,
    game=GameEnum.HLL_WW2.value,
):
    """Set all (specified) user settings for SERVER from INPUT file.

    if DRY_RUN is not false, it will only validate the file.
    No settings will be set unless the entire file validates correctly.

    SERVER: The server number (SERVER_NUMBER as set in the compose files).
    """
    # Keep accepting the legacy key in imported files.
    auto_settings_key = f"{server}_auto_settings"

    if dry_run:
        print(f"{dry_run=} validating models only, not setting")

    config_models: dict[str, type[BaseUserConfig]] = {
        rcon.user_config.utils.USER_CONFIG_KEY_FORMAT.format(
            server=server, cls_name=model.NAME
        ): model
        for model in rcon.user_config.utils.all_subclasses(BaseUserConfig)
        if model.__name__ not in _models_to_exclude()
    }

    user_settings: dict[str, Any]
    with open(str(input)) as fp:
        print(f"parsing {input=}")
        try:
            user_settings = json.load(fp)
        except json.decoder.JSONDecodeError as e:
            logger.error("JSON decoding error:")
            logger.error(e)
            sys.exit(-1)

    for key in user_settings:
        if key not in config_models and key != auto_settings_key:
            logger.error(f"{key} not an allowed key, no changes made.")
            sys.exit(-1)

    parsed_models: list[tuple[type[BaseUserConfig], BaseUserConfig]] = []
    model: BaseUserConfig
    for key, payload in user_settings.items():
        if key == auto_settings_key:
            try:
                AutoSettingsConfig(game=game, server_number=server).validate_settings(
                    payload
                )
            except (TypeError, ValueError) as e:
                logger.error(e)
                sys.exit(-1)
            continue

        cls = config_models[key]
        try:
            model = cls.model_validate(
                payload,
                context=rcon.user_config.utils.user_config_validation_context(
                    game=game, server_number=server
                ),
            )
            print(f"Successfully parsed {key} as {cls}")
        except pydantic.ValidationError as e:
            logger.error(e)
            sys.exit(-1)

        parsed_models.append((cls, model))

    if not dry_run:
        for cls, model in parsed_models:
            print(f"setting game={game} server={server} class={cls.__name__}")
            rcon.user_config.utils.set_user_config(
                cls.NAME, model, game=game, server_number=server
            )

        if auto_settings_key in user_settings:
            rcon.user_config.utils.set_user_config(
                AutoSettingsConfig.NAME,
                user_settings[auto_settings_key],
                game=game,
                server_number=server,
            )

    print("Done")


@cli.command(name="reset_user_settings")
@click.argument("server", type=int)
@click.option(
    "--game",
    type=click.Choice([game.value for game in GameEnum]),
    default=_current_game,
    show_default="HLL_GAME",
    help="Game whose settings should be reset.",
)
def reset_user_settings(server: int, game=GameEnum.HLL_WW2.value):
    """Reset all user settings for SERVER to their defaults.

    There is no way to undo this if you do not save your settings in advance!

    SERVER: The server number (SERVER_NUMBER as set in the compose files).
    """
    with enter_session() as sess:
        AutoSettingsConfig(game=game, server_number=server).reset_settings(sess)
        sess.commit()

    models: list[type[BaseUserConfig]] = [
        model
        for model in rcon.user_config.utils.all_subclasses(BaseUserConfig)
        if model.__name__ not in _models_to_exclude()
    ]

    for cls in models:
        model = cls()
        print(f"Resetting game={game} server={server} class={cls.__name__}")
        rcon.user_config.utils.set_user_config(
            cls.NAME, model, game=game, server_number=server
        )

    print("Done")


def _vip_record_merge_key(record: VipListRecord) -> tuple:
    """Rank duplicate VIP List records when player IDs are merged."""
    return (
        record.active,
        record.expires_at is None,
        record.expires_at or datetime.min.replace(tzinfo=UTC),
        record.created_at,
        -record.id,
    )


def _merge_duplicate_vip_list_records(
    session,
    keep: int,
    duplicate_ids: list[int],
) -> None:
    """Move VIP List records to KEEP without violating the per-list uniqueness."""
    player_ids = [keep, *duplicate_ids]

    records = session.scalars(
        select(VipListRecord)
        .where(VipListRecord.player_id_id.in_(player_ids))
        .order_by(VipListRecord.vip_list_id, VipListRecord.id)
    ).all()

    records_by_list: dict[int, list[VipListRecord]] = {}
    for record in records:
        records_by_list.setdefault(record.vip_list_id, []).append(record)

    winners: list[VipListRecord] = []

    for records_for_list in records_by_list.values():
        winner = max(records_for_list, key=_vip_record_merge_key)
        winners.append(winner)

        for record in records_for_list:
            if record is not winner:
                session.delete(record)

    # Free conflicting (player_id_id, vip_list_id) combinations before
    # moving the surviving records to the canonical player ID.
    session.flush()

    for winner in winners:
        if winner.player_id_id != keep:
            winner.player_id_id = keep

    session.flush()


def _merge_duplicate_player_ids(existing_ids: set[str] | None = None):
    logger.info("Merging duplicate player ID records")
    players = {}

    with enter_session() as session:
        if existing_ids:
            logger.info(
                f"Attempting to merge {len(existing_ids)} already converted IDs"
            )
            stmt = select(PlayerID).filter(PlayerID.player_id.in_(existing_ids))
        else:
            stmt = select(PlayerID)
        rows = session.execute(stmt).scalars()

        for player in rows:
            id_, steamid = player.id, player.player_id

            if steamid in players:
                players[steamid].append(id_)
            else:
                players[steamid] = [id_]

        duplicate_players = dict(filter(lambda p: len(p[1]) > 1, players.items()))
        for steamid, ids in duplicate_players.items():
            logger.info(f"Merging {steamid}")
            keep = ids.pop(0)

            session.execute(
                text(
                    "UPDATE blacklist_record SET player_id_id = :keep WHERE player_id_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE log_lines SET player1_steamid = :keep WHERE player1_steamid = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE log_lines SET player2_steamid = :keep WHERE player2_steamid = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE player_at_count SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE player_blacklist SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE player_comments SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE player_flags SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE player_optins SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE player_sessions SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE player_stats SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            _merge_duplicate_vip_list_records(
                session,
                keep,
                ids,
            )
            session.execute(
                text(
                    "UPDATE player_watchlist SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text(
                    "UPDATE players_actions SET playersteamid_id = :keep WHERE playersteamid_id = ANY(:ids)"
                ),
                {"keep": keep, "ids": ids},
            )
            session.execute(
                text("DELETE FROM steam_info WHERE playersteamid_id = ANY(:ids)"),
                {"ids": ids},
            )
            session.execute(
                text("DELETE FROM player_names WHERE playersteamid_id = ANY(:ids)"),
                {"ids": ids},
            )
            session.execute(
                text("DELETE FROM player_soldier WHERE playersteamid_id = ANY(:ids)"),
                {"ids": ids},
            )
            session.execute(
                text("DELETE FROM player_account WHERE playersteamid_id = ANY(:ids)"),
                {"ids": ids},
            )
            session.execute(
                text("DELETE FROM steam_id_64 WHERE id = ANY(:ids)"), {"ids": ids}
            )
    logger.info("Duplicate player ID merge complete")


@cli.command(name="merge_duplicate_player_ids")
def merge_duplicate_player_ids():
    _merge_duplicate_player_ids()


@cli.command(name="convert_win_player_ids")
def convert_win_player_ids():
    player_ids_to_merge: set[str] = set()
    updated = 0
    with enter_session() as session:
        logger.info("Converting old style windows store player IDs to new style")
        old_style_stmt = select(PlayerID).filter(PlayerID.player_id.like("%-%"))
        old_style_rows = session.execute(old_style_stmt).scalars()

        for p in old_style_rows:
            logger.info(f"updating {p.player_id}")
            already_exists_stmt = select(PlayerID).filter(
                PlayerID.player_id == pg_func.md5(p.player_id)
            )
            res = session.execute(already_exists_stmt).one_or_none()
            if res:
                logger.info(f"{p.player_id} already has a converted ID")
                player_ids_to_merge.add(p.player_id)
            else:
                updated += 1
                p.player_id = pg_func.md5(p.player_id)

        logger.info(f"Converted {updated} player IDs")

    if player_ids_to_merge:
        logger.info(
            f"{len(player_ids_to_merge)} old style player IDs already existed, merging them"
        )
        _merge_duplicate_player_ids(existing_ids=player_ids_to_merge)


@cli.command(name="remove_orphaned_map_ids")
def remove_orphaned_map_ids():
    vm = VoteMap()
    try:
        known_map_ids = [m.id for m in ctl.get_maps()]
    except Exception as e:  # noqa
        logger.error(
            f"Could not reach the game server to remove orphaned map IDs, skipping: {e}"
        )
        return

    res = set()
    prev = vm.get_map_whitelist()
    for m in prev:
        if m.id in known_map_ids:
            res.add(m)
        else:
            logger.info(
                f"Removed map {m.id} / {m.pretty_name} from VoteMap Whitelist as it does not exist in game server anymore"
            )

    if len(res) == len(prev):
        return

    if len(res) == 0:
        vm.reset_map_whitelist()
    else:
        vm.set_map_whitelist(res)


@cli.command(name="clear_maps_cache")
def clear_maps_cache():
    ctl = get_rcon()
    ctl.get_maps.cache_clear()
    ctl.get_map_rotation.cache_clear()
    ctl.get_map_sequence.cache_clear()


PREFIXES_TO_EXPOSE = ["get_", "set_", "do_"]
EXCLUDED: set[str] = {"set_map_rotation", "connection_pool"}

# For this to work correctly with click it has to be at the top level of the module and ran on import
ctl = get_rcon()
# Dynamically register all the methods from ServerCtl
# use dir instead of inspect.getmembers to avoid touching cached_property
# members that would be initialized even if we want to skip them, like connection_pool
for name in dir(ctl):
    if name in EXCLUDED:
        continue

    func = getattr(ctl, name)

    if (
        not any(name.startswith(prefix) for prefix in PREFIXES_TO_EXPOSE)
        or name in EXCLUDED
    ):
        continue
    wrapped = do_print(func)

    # Registering the arguments of the function must be done from last
    # to first as they are decorators
    for pname, param in [i for i in inspect.signature(func).parameters.items()][::-1]:
        if param.default != inspect._empty:
            wrapped = click.option(f"--{pname}", pname, default=param.default)(wrapped)
        else:
            wrapped = click.argument(pname)(wrapped)

    cli.command(name=name)(wrapped)

if __name__ == "__main__":
    cli()
