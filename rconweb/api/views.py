import inspect
import logging
import os
import sys
import traceback
from collections.abc import Callable
from functools import wraps
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import psutil
import pydantic
from discord.utils import escape_markdown
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseForbidden,
    HttpResponseNotAllowed,
)
from django.views.decorators.csrf import csrf_exempt

from rcon.api_commands import get_rcon_api
from rcon.commands import HLLCommandFailedError
from rcon.discord import send_to_discord_audit
from rcon.types import (
    PublicInfoMapType,
    PublicInfoNameType,
    PublicInfoPlayerType,
    PublicInfoScoreType,
    PublicInfoType,
    ServerInfo,
)
from rcon.user_config.rcon_server_settings import RconServerSettingsUserConfig
from rcon.user_config.utils import InvalidKeysConfigurationError
from rcon.utils import MapsHistory
from rconweb.settings import TAG_VERSION

from .audit_log import auto_record_audit, record_audit
from .auth import AUTHORIZATION, RconJsonResponse, api_response, login_required
from .decorators import permission_required, require_content_type, require_http_methods
from .game_endpoints import resolve_game_endpoints
from .multi_servers import forward_command
from .utils import _get_data

logger = logging.getLogger("rconweb")

rcon_api = get_rcon_api()


@csrf_exempt
@login_required()
@permission_required("api.can_restart_webserver", raise_exception=True)
@record_audit
@require_http_methods(["POST"])
def restart_gunicorn(request):
    """Restart gunicorn workers which reconnects Rcon endpoint instances"""
    exit_code = os.system("cat /code/rconweb/gunicorn.pid | xargs kill -HUP")
    error_msg = None
    if exit_code == 0:
        result = "Web server restarted successfully"
        failed = False
    else:
        result = "Web server failed to restart"
        failed = True
        error_msg = exit_code

    return api_response(result=result, failed=failed, error=error_msg)


def set_temp_msg(request, func, name):
    data = _get_data(request)
    failed = False
    error = None
    try:
        func(rcon_api, data["msg"], data["seconds"])
    except Exception as e:  # noqa
        failed = True
        error = repr(e)

    return api_response(failed=failed, error=error, result=None, command=name)


@csrf_exempt
@require_http_methods(["GET"])
def get_version(request):
    try:
        tag_version = f"v{version('hll-rcon-tool')}"
    except PackageNotFoundError:
        tag_version = "unknown"
    return api_response(tag_version, failed=False, command="get_version")


@csrf_exempt
@require_http_methods(["GET"])
def get_public_info(request):
    cached_cur_map = MapsHistory().get_current_map()
    if not cached_cur_map:
        logger.error("Can't get current map time, map_recorder is probably offline")
        current_map_start = None
        cap_flips = None
        match_time = 0
    else:
        current_map_start = cached_cur_map["start"]
        cap_flips = cached_cur_map["cap_flips"]
        match_time = cached_cur_map["match_time"]

    config = RconServerSettingsUserConfig.load_from_db()
    gamestate = rcon_api.get_gamestate()
    slots = rcon_api.get_slots()
    server_config = rcon_api.get_server_config()
    current_players = slots["current_players"]
    max_players = slots["max_players"]

    current_map: PublicInfoMapType = {
        "map": gamestate["current_map"],
        "start": current_map_start,
    }

    next_map: PublicInfoMapType = {
        "map": gamestate["next_map"],
        "start": None,
    }

    score: PublicInfoScoreType = {
        "allied": gamestate["allied_score"],
        "axis": gamestate["axis_score"],
    }
    players: PublicInfoPlayerType = {
        "allied": gamestate["num_allied_players"],
        "axis": gamestate["num_axis_players"],
    }
    vote_status = rcon_api.get_votemap_status()

    public_stats_port = os.getenv("PUBLIC_STATS_PORT", None)
    public_stats_port_https = os.getenv("PUBLIC_STATS_PORT_HTTPS", None)
    name: PublicInfoNameType = {
        "name": rcon_api.get_name(),
        "short_name": config.short_name,
        "public_stats_port": int(public_stats_port) if public_stats_port else None,
        "public_stats_port_https": (
            int(public_stats_port_https) if public_stats_port_https else None
        ),
    }

    res: PublicInfoType = {
        "current_map": current_map,
        "next_map": next_map,
        "player_count": current_players,
        "max_player_count": max_players,
        "player_count_by_team": players,
        "score": score,
        "allied_morale": gamestate["allied_morale"],
        "axis_morale": gamestate["axis_morale"],
        "initial_morale": gamestate["initial_morale"],
        "morale_history": cached_cur_map.get("morale_history", [])
        if cached_cur_map
        else [],
        "cap_flips": cap_flips,
        "match_time": match_time,
        "time_remaining": gamestate["time_remaining"].total_seconds(),
        "vote_status": vote_status,
        "name": name,
        "config": server_config,
    }

    return api_response(
        result=res,
        failed=False,
        command="get_public_info",
    )


@login_required()
@csrf_exempt
@require_http_methods(["GET"])
def get_system_usage(request):
    # CPU usage (percentage)
    cpu_percent = psutil.cpu_percent(interval=None)
    process_count = len(list(psutil.process_iter()))
    cpu_usage = {
        "cores": psutil.cpu_count(),
        "percent": cpu_percent,
        "process_count": process_count,
    }

    # RAM usage
    memory = psutil.virtual_memory()
    ram_usage = {
        "total": memory.total / (1024**3),  # Convert to GB
        "used": memory.used / (1024**3),
        "percent": memory.percent,
    }

    # Disk usage
    disk = psutil.disk_usage("/")
    disk_usage = {
        "total": disk.total / (1024**3),  # Convert to GB
        "used": disk.used / (1024**3),
        "percent": disk.percent,
    }

    return api_response(
        result={
            "cpu_usage": cpu_usage,
            "ram_usage": ram_usage,
            "disk_usage": disk_usage,
        },
        failed=False,
        command="get_system_usage",
    )


def audit(func_name, request, arguments):
    # A few get_ methods can be called w/ POST but don't modify anything
    # so filtering like this should work since this is only for the RconAPI exposed
    # endpoints, manually defined endpoints use the @record_audit endpoint
    dont_audit = ["get_", "validate_"]

    try:
        if any(func_name.startswith(s) for s in dont_audit):
            return
        args = dict(**arguments)
        try:
            del args["by"]
        except KeyError:
            pass
        arguments = " ".join(
            [f"{k}: `{escape_markdown(str(v))}`" for k, v in args.items()]
        )
        send_to_discord_audit(
            message=f"{arguments}",
            command_name=func_name,
            by=request.user.username,
            md_escape_message=False,
        )
    except:  # noqa
        logger.exception("Can't send audit log")


# This is were all the RCON commands are turned into HTTP endpoints
def expose_api_endpoint(
    func: Callable,
    command_name: str,
    permissions: list[str] | set[str] | str,
    endpoint_allowed_http_methods: dict[Callable, list[str]],
):
    @csrf_exempt
    @login_required()
    @auto_record_audit(command_name)
    @permission_required(permissions, raise_exception=True)
    @require_http_methods(endpoint_allowed_http_methods[func])
    @wraps(func)
    def wrapper(request: HttpRequest):
        parameters = inspect.signature(func).parameters
        aliases = getattr(func, "_parameter_aliases", {})
        arguments = {}
        failure = False
        others = None
        error: str | None = None
        errors_as_json: bool = False
        res: Any = None
        data = _get_data(request)

        if command_name == "manage_player_vips":
            from rcon.vip_management import ManagePlayerVipsRequest

            # Validate before deciding permissions; never trust truthiness of a
            # client-provided create_missing value (e.g. the string "false").
            try:
                vip_request = ManagePlayerVipsRequest.model_validate(
                    data.get("request")
                )
            except pydantic.ValidationError as exc:
                return HttpResponseBadRequest(str(exc))
            required = []
            if vip_request.operation == "add":
                required.append("api.can_add_vip_list_records")
            else:
                required.append("api.can_change_vip_list_records")
                if vip_request.operation == "extend" and vip_request.create_missing:
                    required.append("api.can_add_vip_list_records")
            if not request.user.has_perms(required):
                return HttpResponseForbidden(
                    "Missing permission to add or adjust VIP memberships"
                )

        json_invalid_content_type_error = f"InvalidContentType: {request.method} {request.path} was called with {request.content_type}, expected one of application/json"
        if request.method not in endpoint_allowed_http_methods[func]:
            return HttpResponseNotAllowed([request.method])
        # There's nothing in RconAPI that will accept file uploads or any other weird content types
        # but if we added that we would have to update this
        elif request.method == "POST" and request.content_type != "application/json":
            logger.info(json_invalid_content_type_error)

        # This is a total hack to avoid having to name every single parameter for
        # every single user config endpoint
        if "kwargs" in parameters:
            if data.pop("errors_as_json", None):
                errors_as_json = True
            arguments = data
            arguments["by"] = request.user.username
        else:
            # Scrape out special case parameters, like the author of a request is the user name making the request
            # This does not cast argument types, so things that come in from GET parameters are all going to be strings
            # so we need to handle this properly inside methods if the types matter
            for alias, pname in aliases.items():
                if alias in data:
                    data[pname] = data.pop(alias)
            for pname, param in parameters.items():
                if pname in ("by", "admin_name"):
                    arguments[pname] = request.user.username
                elif param.default != inspect._empty:
                    arguments[pname] = data.get(pname, param.default)
                else:
                    try:
                        arguments[pname] = data[pname]
                    except KeyError:
                        logger.error(
                            f"Bad request for {request.method} {request.path} {pname=} {param=}"
                        )
                        return HttpResponseBadRequest(
                            f"Missing mandatory parameter: {pname}"
                        )

        try:
            logger.debug("%s %s", command_name, arguments)
            res = func(**arguments)

            # A few get_ methods can be called w/ POST but don't modify anything
            # so filtering like this should work since this is only for the RconAPI exposed
            # endpoints, manually defined endpoints use the @record_audit endpoint
            # also skip auditing user config endpoints, those are handled in RconAPI
            if (
                not command_name.startswith("get_")
                and not command_name.startswith("validate_")
                and not command_name.endswith("_config")
            ):
                audit(command_name, request, arguments)

        # This is a bit janky but catch any UserConfig validation errors that have bubbled up and convert
        # the error message as required
        except pydantic.ValidationError as e:
            if errors_as_json:
                error = e.json()
            else:
                error = str(e)
        except InvalidKeysConfigurationError as e:
            if errors_as_json:
                error = e.asdict()
            else:
                error = str(e)
        except HLLCommandFailedError as e:
            failure = True
            error = e.args[0] if e.args else None

        response = RconJsonResponse(
            {
                "result": res,
                "command": command_name,
                "arguments": data,
                "failed": failure,
                "error": error,
                "forward_results": others,
                "version": TAG_VERSION,
            },
            status=400 if error is not None else 200,
        )

        # Handle all the special cases of forwarding commands here so we don't
        # have to pass in HTTP requests, sessionids, auth headers, etc. to RconAPI
        # using forward_command and not forward_request so that the `forwarded`parameter
        # is passed to avoid infinite loops of forwarding
        config = RconServerSettingsUserConfig.load_from_db()
        if config.broadcast_unbans and func == rcon_api.unban or data.get("forward"):
            try:
                forward_command(
                    path=request.path,
                    sessionid=request.COOKIES.get("sessionid"),
                    auth_header=request.headers.get(AUTHORIZATION),
                    json=data,
                )
            except Exception as e:  # noqa
                logger.error("Unexpected error while forwarding request: %s", e)

        return response

    return wrapper


@login_required()
@permission_required("api.can_view_connection_info", raise_exception=True)
@csrf_exempt
@require_http_methods(["GET"])
def get_connection_info(request):
    config = RconServerSettingsUserConfig.load_from_db()
    server = ServerInfo.from_env()
    return api_response(
        {
            "name": rcon_api.get_name(),
            "short_name": config.short_name,
            "game": server.game,
            "port": os.getenv("RCONWEB_PORT"),
            "link": str(config.server_url) if config.server_url else config.server_url,
            "server_number": server.number,
        },
        failed=False,
        command="get_connection_info",
    )


@csrf_exempt
@login_required()
@permission_required("api.can_run_raw_commands", raise_exception=True)
# Specifically allow GET requests because some raw commands are very simple
# and can be used with query parameters in your browser
@require_http_methods(["GET", "POST"])
@require_content_type()
def run_raw_command(request):
    data = _get_data(request)
    command = data.get("command")
    if not command:
        res = 'Parameter "command" must not be none'
    else:
        try:
            res = rcon_api._str_request(command, can_fail=True, log_info=True)
        except HLLCommandFailedError:
            res = "Command returned FAIL"
        except:  # noqa
            logging.exception("Internal error when executing raw command")  # noqa
            res = "Internal error!\n\n" + traceback.format_exc()
    return HttpResponse(res, content_type="text/plain")


ENDPOINT_PERMISSIONS: dict[Callable, list[str] | set[str] | str] = {
    rcon_api.message_all_players: "api.can_message_players",
    rcon_api.edit_player_soldier: "api.can_edit_player_soldier",
    rcon_api.edit_player_account: "api.can_edit_player_account",
    rcon_api.disband_squad: "api.can_disband_squad",
    rcon_api.disband_squad_by_name: "api.can_disband_squad",
    rcon_api.remove_player_from_squad: "api.can_remove_player_from_squad",
    rcon_api.set_warmup_timer: "api.can_set_warmup_timer",
    rcon_api.set_match_timer: "api.can_set_match_timer",
    rcon_api.remove_match_timer: "api.can_remove_match_timer",
    rcon_api.remove_warmup_timer: "api.can_remove_warmup_timer",
    rcon_api.set_dynamic_weather_enabled: "api.can_set_dynamic_weather_enabled",
    rcon_api.add_admin: "api.can_add_admin_roles",
    rcon_api.add_map_to_rotation: "api.can_add_map_to_rotation",
    rcon_api.add_map_to_votemap_whitelist: "api.can_add_map_to_whitelist",
    rcon_api.add_maps_to_rotation: "api.can_add_maps_to_rotation",
    rcon_api.add_maps_to_votemap_whitelist: "api.can_add_maps_to_whitelist",
    rcon_api.add_message_template: "api.can_add_message_templates",
    rcon_api.add_vip: "api.can_add_vip",
    rcon_api.ban_profanities: "api.can_ban_profanities",
    rcon_api.clear_cache: "api.can_clear_crcon_cache",
    rcon_api.delete_message_template: "api.can_delete_message_templates",
    rcon_api.edit_message_template: "api.can_edit_message_templates",
    rcon_api.flag_player: "api.can_flag_player",
    rcon_api.kick: "api.can_kick_players",
    rcon_api.message_player: "api.can_message_players",
    rcon_api.perma_ban: {
        "api.can_perma_ban_players",
    },
    rcon_api.punish: "api.can_punish_players",
    rcon_api.remove_admin: "api.can_remove_admin_roles",
    rcon_api.remove_all_vips: "api.can_remove_all_vips",
    rcon_api.remove_map_from_rotation: "api.can_remove_map_from_rotation",
    rcon_api.remove_map_from_votemap_whitelist: "api.can_remove_map_from_whitelist",
    rcon_api.remove_maps_from_rotation: "api.can_remove_maps_from_rotation",
    rcon_api.remove_maps_from_votemap_whitelist: "api.can_remove_maps_from_whitelist",
    rcon_api.remove_perma_ban: "api.can_remove_perma_bans",
    rcon_api.remove_temp_ban: "api.can_remove_temp_bans",
    rcon_api.remove_vip: "api.can_remove_vip",
    rcon_api.reset_map_votemap_whitelist: "api.can_reset_map_whitelist",
    rcon_api.reset_votekick_thresholds: "api.can_reset_votekick_threshold",
    rcon_api.set_votemap_whitelist: "api.can_set_map_whitelist",
    rcon_api.switch_player_now: "api.can_switch_players_immediately",
    rcon_api.switch_player_on_death: "api.can_switch_players_on_death",
    rcon_api.temp_ban: "api.can_temp_ban_players",
    rcon_api.unban_profanities: "api.can_unban_profanities",
    rcon_api.unban: {
        "api.can_remove_temp_bans",
        "api.can_remove_perma_bans",
    },
    rcon_api.unflag_player: "api.can_unflag_player",
    rcon_api.unwatch_player: "api.can_remove_player_watch",
    rcon_api.watch_player: "api.can_add_player_watch",
    rcon_api.get_admin_groups: "api.can_view_admin_groups",
    rcon_api.get_admin_ids: "api.can_view_admin_ids",
    rcon_api.get_admin_pings_discord_webhooks_config: "api.can_view_admin_pings_discord_webhooks_config",
    rcon_api.get_audit_discord_webhooks_config: "api.can_view_audit_discord_webhooks_config",
    rcon_api.get_auto_broadcasts_config: "api.can_view_auto_broadcast_config",
    rcon_api.get_auto_mod_level_config: "api.can_view_auto_mod_level_config",
    rcon_api.get_auto_mod_no_leader_config: "api.can_view_auto_mod_no_leader_config",
    rcon_api.get_auto_mod_seeding_config: "api.can_view_auto_mod_seeding_config",
    rcon_api.get_auto_mod_solo_tank_config: "api.can_view_auto_mod_solo_tank_config",
    rcon_api.get_autobalance_enabled: "api.can_view_autobalance_enabled",
    rcon_api.get_autobalance_threshold: "api.can_view_autobalance_threshold",
    rcon_api.get_ban: "api.can_view_player_bans",
    rcon_api.get_bans: {"api.can_view_temp_bans", "api.can_view_perma_bans"},
    rcon_api.get_broadcast_message: "api.can_view_broadcast_message",
    rcon_api.get_camera_discord_webhooks_config: "api.can_view_camera_discord_webhooks_config",
    rcon_api.get_camera_notification_config: "api.can_view_camera_config",
    rcon_api.get_chat_commands_config: "api.can_view_chat_commands_config",
    rcon_api.get_rcon_chat_commands_config: "api.can_view_rcon_chat_commands_config",
    rcon_api.get_chat_discord_webhooks_config: "api.can_view_chat_discord_webhooks_config",
    rcon_api.get_map_sequence: "api.can_view_current_map_sequence",
    rcon_api.get_detailed_player_info: "api.can_view_detailed_player_info",
    rcon_api.get_detailed_players: "api.can_view_detailed_players",
    rcon_api.get_expired_vip_config: "api.get_expired_vip_config",
    rcon_api.get_gamestate: "api.can_view_gamestate",
    rcon_api.get_historical_logs: "api.can_view_historical_logs",
    rcon_api.get_idle_autokick_time: "api.can_view_idle_autokick_time",
    rcon_api.get_ingame_mods: "api.can_view_ingame_admins",
    rcon_api.get_kills_discord_webhooks_config: "api.can_view_kills_discord_webhooks_config",
    rcon_api.get_log_line_webhook_config: "api.get_log_line_webhook_config",
    rcon_api.get_logs: "api.can_view_game_logs",
    rcon_api.get_map_rotation: "api.can_view_map_rotation",
    rcon_api.get_map_shuffle_enabled: "api.can_view_map_shuffle_enabled",
    rcon_api.get_votemap_whitelist: "api.can_view_map_whitelist",
    rcon_api.get_map: "api.can_view_current_map",
    rcon_api.get_maps: "api.can_view_all_maps",
    rcon_api.get_message_templates: "api.can_view_message_templates",
    rcon_api.get_message_template_categories: "api.can_view_message_templates",
    rcon_api.get_message_template: "api.can_view_message_templates",
    rcon_api.get_all_message_templates: "api.can_view_message_templates",
    rcon_api.get_max_ping_autokick: "api.can_view_max_ping_autokick",
    rcon_api.get_name_kick_config: "api.can_view_name_kick_config",
    rcon_api.get_name: "api.can_view_server_name",
    rcon_api.get_next_map: "api.can_view_next_map",
    rcon_api.get_online_mods: "api.can_view_online_admins",
    rcon_api.get_perma_bans: "api.can_view_perma_bans",
    rcon_api.get_player_info: "api.can_view_player_info",
    rcon_api.get_player_profile: "api.can_view_player_profile",
    rcon_api.get_player_ids: "api.can_view_playerids",
    rcon_api.get_player_comments: "api.can_view_player_comments",
    rcon_api.post_player_comment: "api.can_add_player_comments",
    rcon_api.get_player_messages: "api.can_view_player_messages",
    rcon_api.get_players_history: "api.can_view_player_history",
    rcon_api.get_players: "api.can_view_get_players",
    rcon_api.get_profanities: "api.can_view_profanities",
    rcon_api.get_queue_length: "api.can_view_queue_length",
    rcon_api.get_rcon_connection_settings_config: "api.can_view_rcon_connection_settings_config",
    rcon_api.get_rcon_server_settings_config: "api.can_view_rcon_server_settings_config",
    rcon_api.get_real_vip_config: "api.can_view_real_vip_config",
    rcon_api.get_recent_logs: "api.can_view_recent_logs",
    rcon_api.get_round_time_remaining: "api.can_view_round_time_remaining",
    rcon_api.get_scoreboard_config: "api.can_view_scoreboard_config",
    rcon_api.get_server_settings: {
        "api.can_view_team_switch_cooldown",
        "api.can_view_autobalance_threshold",
        "api.can_view_autobalance_enabled",
        "api.can_view_idle_autokick_time",
        "api.can_view_max_ping_autokick",
        "api.can_view_queue_length",
        "api.can_view_vip_slots",
        "api.can_view_votekick_enabled",
        "api.can_view_votekick_threshold",
    },
    rcon_api.get_slots: "api.can_view_player_slots",
    rcon_api.get_standard_broadcast_messages: "api.can_view_standard_broadcast_messages",
    rcon_api.get_standard_punishments_messages: "api.can_view_standard_punishment_messages",
    rcon_api.get_standard_welcome_messages: "api.can_view_standard_welcome_messages",
    rcon_api.get_status: "api.can_view_get_status",
    rcon_api.get_steam_config: "api.can_view_steam_config",
    rcon_api.get_structured_logs: "api.can_view_structured_logs",
    rcon_api.get_team_objective_scores: "api.can_view_team_objective_scores",
    rcon_api.get_team_switch_cooldown: "api.can_view_team_switch_cooldown",
    rcon_api.get_team_view: "api.can_view_team_view",
    rcon_api.get_temp_bans: "api.can_view_temp_bans",
    rcon_api.get_tk_ban_on_connect_config: "api.can_view_tk_ban_on_connect_config",
    rcon_api.get_vac_game_bans_config: "api.can_view_vac_game_bans_config",
    rcon_api.get_vip_ids: "api.can_view_vip_ids",
    rcon_api.get_vip_slots_num: "api.can_view_vip_slots",
    rcon_api.get_vips_count: "api.can_view_vip_count",
    rcon_api.get_votekick_autotoggle_config: "api.can_view_votekick_autotoggle_config",
    rcon_api.get_votekick_enabled: "api.can_view_votekick_enabled",
    rcon_api.get_votekick_thresholds: "api.can_view_votekick_threshold",
    rcon_api.get_votemap_config: "api.can_view_votemap_config",
    rcon_api.get_votemap_status: "api.can_view_votemap_status",
    rcon_api.get_votemap_results: "api.can_view_votemap_status",
    rcon_api.remove_map_from_votemap: "api.can_remove_map_from_votemap",
    rcon_api.add_map_to_votemap: "api.can_add_map_to_votemap",
    rcon_api.set_votemap_winner: "api.can_set_votemap_winner",
    rcon_api.add_votemap_vote: "api.can_add_votemap_vote",
    rcon_api.get_watchlist_discord_webhooks_config: "api.can_view_watchlist_discord_webhooks_config",
    rcon_api.get_watch_killrate_config: "api.can_view_watch_killrate_config",
    rcon_api.get_welcome_message: "api.can_view_welcome_message",
    # TODO: update this name
    rcon_api.reset_votemap_state: "api.can_reset_votemap_state",
    rcon_api.send_votemap_reminder: "api.can_send_votemap_reminder",
    rcon_api.set_admin_pings_discord_webhooks_config: "api.can_change_admin_pings_discord_webhooks_config",
    rcon_api.set_audit_discord_webhooks_config: "api.can_change_audit_discord_webhooks_config",
    rcon_api.set_auto_broadcasts_config: "api.can_change_auto_broadcast_config",
    rcon_api.set_auto_mod_level_config: "api.can_change_auto_mod_level_config",
    rcon_api.set_auto_mod_no_leader_config: "api.can_change_auto_mod_no_leader_config",
    rcon_api.set_auto_mod_seeding_config: "api.can_change_auto_mod_seeding_config",
    rcon_api.set_auto_mod_solo_tank_config: "api.can_change_auto_mod_solo_tank_config",
    rcon_api.set_autobalance_enabled: "api.can_change_autobalance_enabled",
    rcon_api.set_autobalance_threshold: "api.can_change_autobalance_threshold",
    rcon_api.set_broadcast: "api.can_change_broadcast_message",
    rcon_api.set_camera_discord_webhooks_config: "api.can_change_camera_discord_webhooks_config",
    rcon_api.set_camera_notification_config: "api.can_change_camera_config",
    rcon_api.set_chat_commands_config: "api.can_change_chat_commands_config",
    rcon_api.set_rcon_chat_commands_config: "api.can_change_rcon_chat_commands_config",
    rcon_api.set_chat_discord_webhooks_config: "api.can_change_chat_discord_webhooks_config",
    rcon_api.set_expired_vip_config: "api.can_change_expired_vip_config",
    rcon_api.set_idle_autokick_time: "api.can_change_idle_autokick_time",
    rcon_api.set_kills_discord_webhooks_config: "api.can_change_kills_discord_webhooks_config",
    rcon_api.set_log_line_webhook_config: "api.can_change_log_line_discord_webhook_config",
    rcon_api.set_map_shuffle_enabled: "api.can_change_map_shuffle_enabled",
    rcon_api.set_map: "api.can_change_current_map",
    rcon_api.set_map_rotation: {
        "api.can_add_map_to_rotation",
        "api.can_remove_map_from_rotation",
        "api.can_view_map_rotation",
    },
    rcon_api.set_max_ping_autokick: "api.can_change_max_ping_autokick",
    rcon_api.set_name_kick_config: "api.can_change_name_kick_config",
    rcon_api.set_profanities: {
        "api.can_view_profanities",
        "api.can_ban_profanities",
        "api.can_unban_profanities",
    },
    rcon_api.set_queue_length: "api.can_change_queue_length",
    rcon_api.set_rcon_connection_settings_config: "api.can_change_rcon_connection_settings_config",
    rcon_api.set_rcon_server_settings_config: "api.can_change_rcon_server_settings_config",
    rcon_api.set_real_vip_config: "api.can_change_real_vip_config",
    rcon_api.set_scoreboard_config: "api.can_change_scoreboard_config",
    rcon_api.set_standard_broadcast_messages: "api.can_change_standard_broadcast_messages",
    rcon_api.set_standard_punishments_messages: "api.can_change_standard_punishment_messages",
    rcon_api.set_standard_welcome_messages: "api.can_change_standard_welcome_messages",
    rcon_api.set_steam_config: "api.can_change_steam_config",
    rcon_api.set_team_switch_cooldown: "api.can_change_team_switch_cooldown",
    rcon_api.set_tk_ban_on_connect_config: "api.can_change_tk_ban_on_connect_config",
    rcon_api.set_vac_game_bans_config: "api.can_change_vac_game_bans_config",
    rcon_api.set_vip_slots_num: "api.can_change_vip_slots",
    rcon_api.set_votekick_autotoggle_config: "api.can_change_votekick_autotoggle_config",
    rcon_api.set_votekick_enabled: "api.can_change_votekick_enabled",
    rcon_api.set_votekick_thresholds: "api.can_change_votekick_threshold",
    rcon_api.set_votemap_config: "api.can_change_votemap_config",
    rcon_api.set_watchlist_discord_webhooks_config: "api.can_change_watchlist_discord_webhooks_config",
    rcon_api.set_watch_killrate_config: "api.can_change_watch_killrate_config",
    rcon_api.set_welcome_message: "api.can_change_welcome_message",
    rcon_api.validate_admin_pings_discord_webhooks_config: "api.can_change_admin_pings_discord_webhooks_config",
    rcon_api.validate_audit_discord_webhooks_config: "api.can_change_audit_discord_webhooks_config",
    rcon_api.validate_auto_broadcasts_config: "api.can_change_auto_broadcast_config",
    rcon_api.validate_auto_mod_level_config: "api.can_change_auto_mod_level_config",
    rcon_api.validate_auto_mod_no_leader_config: "api.can_change_auto_mod_no_leader_config",
    rcon_api.validate_auto_mod_seeding_config: "api.can_change_auto_mod_seeding_config",
    rcon_api.validate_auto_mod_solo_tank_config: "api.can_change_auto_mod_solo_tank_config",
    rcon_api.validate_camera_discord_webhooks_config: "api.can_change_camera_discord_webhooks_config",
    rcon_api.validate_camera_notification_config: "api.can_change_camera_config",
    rcon_api.validate_chat_commands_config: "api.can_change_chat_commands_config",
    rcon_api.validate_rcon_chat_commands_config: "api.can_change_rcon_chat_commands_config",
    rcon_api.validate_chat_discord_webhooks_config: "api.can_change_chat_discord_webhooks_config",
    rcon_api.validate_expired_vip_config: "api.can_change_expired_vip_config",
    rcon_api.validate_kills_discord_webhooks_config: "api.can_change_kills_discord_webhooks_config",
    rcon_api.validate_log_line_webhook_config: "api.can_change_log_line_discord_webhook_config",
    rcon_api.validate_name_kick_config: "api.can_change_name_kick_config",
    rcon_api.validate_rcon_connection_settings_config: "api.can_change_rcon_connection_settings_config",
    rcon_api.validate_rcon_server_settings_config: "api.can_change_rcon_server_settings_config",
    rcon_api.validate_real_vip_config: "api.can_change_real_vip_config",
    rcon_api.validate_scoreboard_config: "api.can_change_scoreboard_config",
    rcon_api.validate_standard_broadcast_messages: "api.can_change_standard_broadcast_messages",
    rcon_api.validate_standard_punishments_messages: "api.can_change_standard_punishment_messages",
    rcon_api.validate_standard_welcome_messages: "api.can_change_standard_welcome_messages",
    rcon_api.validate_steam_config: "api.can_change_steam_config",
    rcon_api.validate_tk_ban_on_connect_config: "api.can_change_tk_ban_on_connect_config",
    rcon_api.validate_vac_game_bans_config: "api.can_change_vac_game_bans_config",
    rcon_api.validate_votekick_autotoggle_config: "api.can_change_votekick_autotoggle_config",
    rcon_api.validate_votemap_config: "api.can_change_votemap_config",
    rcon_api.validate_watchlist_discord_webhooks_config: "api.can_change_watchlist_discord_webhooks_config",
    rcon_api.validate_watch_killrate_config: "api.can_change_watch_killrate_config",
    rcon_api.get_log_stream_config: "api.can_view_log_stream_config",
    rcon_api.set_log_stream_config: "api.can_change_log_stream_config",
    rcon_api.validate_log_stream_config: "api.can_change_log_stream_config",
    rcon_api.get_date_scoreboard: "api.can_view_date_scoreboard",
    rcon_api.get_blacklists: "api.can_view_blacklists",
    rcon_api.get_blacklist: "api.can_view_blacklists",
    rcon_api.create_blacklist: "api.can_create_blacklists",
    rcon_api.edit_blacklist: "api.can_change_blacklists",
    rcon_api.delete_blacklist: "api.can_delete_blacklists",
    rcon_api.get_blacklist_records: "api.can_view_blacklists",
    rcon_api.add_blacklist_record: "api.can_add_blacklist_records",
    rcon_api.edit_blacklist_record: "api.can_change_blacklist_records",
    rcon_api.delete_blacklist_record: "api.can_delete_blacklist_records",
    rcon_api.get_vip_lists: "api.can_view_vip_lists",
    rcon_api.get_vip_lists_for_server: "api.can_view_vip_lists",
    rcon_api.get_default_vip_list: "api.can_view_vip_lists",
    rcon_api.get_vip_list: "api.can_view_vip_lists",
    rcon_api.get_vip_list_record: "api.can_view_vip_lists",
    rcon_api.get_player_vip_list_record: "api.can_view_vip_lists",
    rcon_api.get_player_vip_records: "api.can_view_vip_lists",
    rcon_api.get_vip_list_records: "api.can_view_vip_lists",
    rcon_api.get_active_vip_records: "api.can_view_vip_lists",
    rcon_api.get_inactive_vip_records: "api.can_view_vip_lists",
    rcon_api.get_pending_vip_records: "api.can_view_vip_lists",
    rcon_api.get_all_vip_records: "api.can_view_vip_lists",
    rcon_api.preview_manage_player_vips: "api.can_view_vip_lists",
    rcon_api.manage_player_vips: "api.can_view_vip_lists",
    rcon_api.adjust_vip_list_records: [
        "api.can_view_vip_lists",
        "api.can_change_vip_list_records",
    ],
    rcon_api.preview_vip_list_import: "api.can_change_vip_list_records",
    rcon_api.preview_gameserver_vip_import: [
        "api.can_view_vip_ids",
        "api.can_view_vip_lists",
        "api.can_add_vip_list_records",
    ],
    rcon_api.import_gameserver_vips: [
        "api.can_view_vip_ids",
        "api.can_view_vip_lists",
        "api.can_add_vip_list_records",
    ],
    rcon_api.import_vip_list_records: "api.can_change_vip_list_records",
    rcon_api.get_vip_sync_plan: "api.can_view_vip_ids",
    rcon_api.get_server_vip_sync_mode: "api.can_view_vip_ids",
    rcon_api.set_server_vip_sync_mode: "api.can_change_vip_lists",
    rcon_api.get_vip_sync_status: "api.can_view_vip_ids",
    rcon_api.synchronize_vip_lists: "api.can_change_vip_lists",
    rcon_api.remove_unknown_vip_from_gameserver: "api.can_change_vip_lists",
    rcon_api.create_vip_list: "api.can_create_vip_lists",
    rcon_api.upsert_vip_list_record: "api.can_change_vip_lists",
    rcon_api.edit_vip_list: "api.can_change_vip_lists",
    rcon_api.apply_vip_list_expiration: "api.can_change_vip_list_records",
    rcon_api.set_default_vip_list: "api.can_change_vip_lists",
    rcon_api.clear_default_vip_list: "api.can_change_vip_lists",
    rcon_api.delete_vip_list: "api.can_delete_vip_lists",
    rcon_api.add_vip_list_record: "api.can_add_vip_list_records",
    rcon_api.edit_vip_list_record: "api.can_change_vip_list_records",
    rcon_api.edit_vip_list_records: "api.can_change_vip_list_records",
    rcon_api.delete_vip_list_record: "api.can_delete_vip_list_records",
    rcon_api.delete_pending_vip_record: "api.can_delete_vip_list_records",
    rcon_api.delete_vip_list_records: "api.can_delete_vip_list_records",
    rcon_api.move_vip_list_record: [
        "api.can_change_vip_list_records",
        "api.can_add_vip_list_records",
        "api.can_delete_vip_list_records",
    ],
    rcon_api.move_vip_list_records: [
        "api.can_change_vip_list_records",
        "api.can_add_vip_list_records",
        "api.can_delete_vip_list_records",
    ],
    rcon_api.unblacklist_player: {
        "api.can_delete_blacklist_records",
        "api.can_remove_temp_bans",
        "api.can_remove_perma_bans",
    },
    rcon_api.get_seed_vip_config: "api.can_view_seed_vip_config",
    rcon_api.set_seed_vip_config: "api.can_change_seed_vip_config",
    rcon_api.validate_seed_vip_config: "api.can_change_seed_vip_config",
    rcon_api.get_webhook_queue_overview: "api.can_view_webhook_queues",
    rcon_api.get_all_webhook_queues: "api.can_view_webhook_queues",
    rcon_api.get_webhook_service_summary: "api.can_view_webhook_queues",
    rcon_api.reset_webhook_queues: "api.can_change_webhook_queues",
    rcon_api.reset_all_webhook_queues_for_server_number: "api.can_change_webhook_queues",
    rcon_api.reset_webhook_queue: "api.can_change_webhook_queues",
    rcon_api.reset_webhook_queue_type: "api.can_change_webhook_queues",
    rcon_api.reset_webhook_message_type: "api.can_change_webhook_queues",
}

PREFIXES_TO_EXPOSE = [
    "get_",
    "set_",
    "do_",
    "reset_",
    "validate_",
]

# TODO: remove deprecated endpoints
DEPRECATED_ENDPOINTS = (
    "date_scoreboard",
    "flag_player",
    "unflag_player",
    "player",
    "unban",
)

RCON_ENDPOINT_HTTP_METHODS: dict[Callable, list[str]] = {
    rcon_api.message_all_players: ["POST"],
    rcon_api.edit_player_account: ["POST"],
    rcon_api.edit_player_soldier: ["POST"],
    rcon_api.disband_squad: ["POST"],
    rcon_api.disband_squad_by_name: ["POST"],
    rcon_api.remove_player_from_squad: ["POST"],
    rcon_api.set_warmup_timer: ["POST"],
    rcon_api.set_match_timer: ["POST"],
    rcon_api.remove_match_timer: ["POST"],
    rcon_api.remove_warmup_timer: ["POST"],
    rcon_api.set_dynamic_weather_enabled: ["POST"],
    rcon_api.add_admin: ["POST"],
    rcon_api.add_map_to_rotation: ["POST"],
    rcon_api.add_map_to_votemap_whitelist: ["POST"],
    rcon_api.add_maps_to_rotation: ["POST"],
    rcon_api.add_maps_to_votemap_whitelist: ["POST"],
    rcon_api.add_message_template: ["POST"],
    rcon_api.add_vip: ["POST"],
    rcon_api.ban_profanities: ["POST"],
    rcon_api.clear_cache: ["POST"],
    rcon_api.delete_message_template: ["POST"],
    rcon_api.edit_message_template: ["POST"],
    rcon_api.flag_player: ["POST"],
    rcon_api.get_admin_groups: ["GET"],
    rcon_api.get_admin_ids: ["GET"],
    rcon_api.get_admin_pings_discord_webhooks_config: ["GET"],
    rcon_api.get_audit_discord_webhooks_config: ["GET"],
    rcon_api.get_auto_broadcasts_config: ["GET"],
    rcon_api.get_auto_mod_level_config: ["GET"],
    rcon_api.get_auto_mod_no_leader_config: ["GET"],
    rcon_api.get_auto_mod_seeding_config: ["GET"],
    rcon_api.get_auto_mod_solo_tank_config: ["GET"],
    rcon_api.get_autobalance_enabled: ["GET"],
    rcon_api.get_autobalance_threshold: ["GET"],
    rcon_api.get_ban: ["GET"],
    rcon_api.get_bans: ["GET"],
    rcon_api.get_broadcast_message: ["GET"],
    rcon_api.get_camera_discord_webhooks_config: ["GET"],
    rcon_api.get_camera_notification_config: ["GET"],
    rcon_api.get_chat_commands_config: ["GET"],
    rcon_api.get_rcon_chat_commands_config: ["GET"],
    rcon_api.get_chat_discord_webhooks_config: ["GET"],
    rcon_api.get_map_sequence: ["GET"],
    rcon_api.get_detailed_player_info: ["GET"],
    rcon_api.get_detailed_players: ["GET"],
    rcon_api.get_expired_vip_config: ["GET"],
    rcon_api.get_gamestate: ["GET"],
    rcon_api.get_historical_logs: ["GET", "POST"],
    rcon_api.get_idle_autokick_time: ["GET"],
    rcon_api.get_ingame_mods: ["GET"],
    rcon_api.get_kills_discord_webhooks_config: ["GET"],
    rcon_api.get_log_line_webhook_config: ["GET"],
    rcon_api.get_log_stream_config: ["GET"],
    rcon_api.get_logs: ["GET"],
    rcon_api.get_map_rotation: ["GET"],
    rcon_api.get_map_shuffle_enabled: ["GET"],
    rcon_api.get_votemap_whitelist: ["GET"],
    rcon_api.get_map: ["GET"],
    rcon_api.get_maps: ["GET"],
    rcon_api.get_max_ping_autokick: ["GET"],
    rcon_api.get_message_templates: ["GET"],
    rcon_api.get_message_template_categories: ["GET"],
    rcon_api.get_message_template: ["GET"],
    rcon_api.get_all_message_templates: ["GET"],
    rcon_api.get_name_kick_config: ["GET"],
    rcon_api.get_name: ["GET"],
    rcon_api.get_next_map: ["GET"],
    rcon_api.get_online_mods: ["GET"],
    rcon_api.get_perma_bans: ["GET"],
    rcon_api.get_player_info: ["GET"],
    rcon_api.get_player_profile: ["GET"],
    rcon_api.get_player_ids: ["GET"],
    rcon_api.get_player_comments: ["GET"],
    rcon_api.post_player_comment: ["POST"],
    rcon_api.get_player_messages: ["GET"],
    rcon_api.get_players_history: ["GET", "POST"],
    rcon_api.get_players: ["GET"],
    rcon_api.get_profanities: ["GET"],
    rcon_api.get_queue_length: ["GET"],
    rcon_api.get_rcon_connection_settings_config: ["GET"],
    rcon_api.get_rcon_server_settings_config: ["GET"],
    rcon_api.get_real_vip_config: ["GET"],
    rcon_api.get_recent_logs: ["GET", "POST"],
    rcon_api.get_round_time_remaining: ["GET"],
    rcon_api.get_scoreboard_config: ["GET"],
    rcon_api.get_seed_vip_config: ["GET"],
    rcon_api.get_server_settings: ["GET"],
    rcon_api.get_slots: ["GET"],
    rcon_api.get_standard_broadcast_messages: ["GET"],
    rcon_api.get_standard_punishments_messages: ["GET"],
    rcon_api.get_standard_welcome_messages: ["GET"],
    rcon_api.get_status: ["GET"],
    rcon_api.get_steam_config: ["GET"],
    rcon_api.get_structured_logs: ["GET"],
    rcon_api.get_team_objective_scores: ["GET"],
    rcon_api.get_team_switch_cooldown: ["GET"],
    rcon_api.get_team_view: ["GET"],
    rcon_api.get_temp_bans: ["GET"],
    rcon_api.get_tk_ban_on_connect_config: ["GET"],
    rcon_api.get_vac_game_bans_config: ["GET"],
    rcon_api.get_vip_ids: ["GET"],
    rcon_api.get_vip_slots_num: ["GET"],
    rcon_api.get_vips_count: ["GET"],
    rcon_api.get_votekick_autotoggle_config: ["GET"],
    rcon_api.get_votekick_enabled: ["GET"],
    rcon_api.get_votekick_thresholds: ["GET"],
    rcon_api.get_votemap_config: ["GET"],
    rcon_api.get_votemap_status: ["GET"],
    rcon_api.get_votemap_results: ["GET"],
    rcon_api.remove_map_from_votemap: ["POST"],
    rcon_api.add_map_to_votemap: ["POST"],
    rcon_api.set_votemap_winner: ["POST"],
    rcon_api.add_votemap_vote: ["POST"],
    rcon_api.get_watchlist_discord_webhooks_config: ["GET"],
    rcon_api.get_watch_killrate_config: ["GET"],
    rcon_api.get_welcome_message: ["GET"],
    rcon_api.kick: ["POST"],
    rcon_api.message_player: ["POST"],
    rcon_api.perma_ban: ["POST"],
    rcon_api.punish: ["POST"],
    rcon_api.remove_admin: ["POST"],
    rcon_api.remove_all_vips: ["POST"],
    rcon_api.remove_map_from_rotation: ["POST"],
    rcon_api.remove_map_from_votemap_whitelist: ["POST"],
    rcon_api.remove_maps_from_rotation: ["POST"],
    rcon_api.remove_maps_from_votemap_whitelist: ["POST"],
    rcon_api.remove_perma_ban: ["POST"],
    rcon_api.remove_temp_ban: ["POST"],
    rcon_api.remove_vip: ["POST"],
    rcon_api.reset_map_votemap_whitelist: ["POST"],
    rcon_api.reset_votekick_thresholds: ["POST"],
    rcon_api.reset_votemap_state: ["POST"],
    rcon_api.send_votemap_reminder: ["POST"],
    rcon_api.set_admin_pings_discord_webhooks_config: ["POST"],
    rcon_api.set_audit_discord_webhooks_config: ["POST"],
    rcon_api.set_auto_broadcasts_config: ["POST"],
    rcon_api.set_auto_mod_level_config: ["POST"],
    rcon_api.set_auto_mod_no_leader_config: ["POST"],
    rcon_api.set_auto_mod_seeding_config: ["POST"],
    rcon_api.set_auto_mod_solo_tank_config: ["POST"],
    rcon_api.set_autobalance_enabled: ["POST"],
    rcon_api.set_autobalance_threshold: ["POST"],
    rcon_api.set_broadcast: ["POST"],
    rcon_api.set_camera_discord_webhooks_config: ["POST"],
    rcon_api.set_camera_notification_config: ["POST"],
    rcon_api.set_chat_commands_config: ["POST"],
    rcon_api.set_rcon_chat_commands_config: ["POST"],
    rcon_api.set_chat_discord_webhooks_config: ["POST"],
    rcon_api.set_expired_vip_config: ["POST"],
    rcon_api.set_idle_autokick_time: ["POST"],
    rcon_api.set_kills_discord_webhooks_config: ["POST"],
    rcon_api.set_log_line_webhook_config: ["POST"],
    rcon_api.set_log_stream_config: ["POST"],
    rcon_api.set_map_shuffle_enabled: ["POST"],
    rcon_api.set_votemap_whitelist: ["POST"],
    rcon_api.set_map: ["POST"],
    rcon_api.set_map_rotation: ["POST"],
    rcon_api.set_max_ping_autokick: ["POST"],
    rcon_api.set_name_kick_config: ["POST"],
    rcon_api.set_profanities: ["POST"],
    rcon_api.set_queue_length: ["POST"],
    rcon_api.set_rcon_connection_settings_config: ["POST"],
    rcon_api.set_rcon_server_settings_config: ["POST"],
    rcon_api.set_real_vip_config: ["POST"],
    rcon_api.set_scoreboard_config: ["POST"],
    rcon_api.set_seed_vip_config: ["POST"],
    rcon_api.set_standard_broadcast_messages: ["POST"],
    rcon_api.set_standard_punishments_messages: ["POST"],
    rcon_api.set_standard_welcome_messages: ["POST"],
    rcon_api.set_steam_config: ["POST"],
    rcon_api.set_team_switch_cooldown: ["POST"],
    rcon_api.set_tk_ban_on_connect_config: ["POST"],
    rcon_api.set_vac_game_bans_config: ["POST"],
    rcon_api.set_vip_slots_num: ["POST"],
    rcon_api.set_votekick_autotoggle_config: ["POST"],
    rcon_api.set_votekick_enabled: ["POST"],
    rcon_api.set_votekick_thresholds: ["POST"],
    rcon_api.set_votemap_config: ["POST"],
    rcon_api.set_watchlist_discord_webhooks_config: ["POST"],
    rcon_api.set_watch_killrate_config: ["POST"],
    rcon_api.set_welcome_message: ["POST"],
    rcon_api.switch_player_now: ["POST"],
    rcon_api.switch_player_on_death: ["POST"],
    rcon_api.temp_ban: ["POST"],
    rcon_api.unban_profanities: ["POST"],
    rcon_api.unban: ["POST"],
    rcon_api.unflag_player: ["POST"],
    rcon_api.unwatch_player: ["POST"],
    rcon_api.validate_admin_pings_discord_webhooks_config: ["POST"],
    rcon_api.validate_audit_discord_webhooks_config: ["POST"],
    rcon_api.validate_auto_broadcasts_config: ["POST"],
    rcon_api.validate_auto_mod_level_config: ["POST"],
    rcon_api.validate_auto_mod_no_leader_config: ["POST"],
    rcon_api.validate_auto_mod_seeding_config: ["POST"],
    rcon_api.validate_auto_mod_solo_tank_config: ["POST"],
    rcon_api.validate_camera_discord_webhooks_config: ["POST"],
    rcon_api.validate_camera_notification_config: ["POST"],
    rcon_api.validate_chat_commands_config: ["POST"],
    rcon_api.validate_rcon_chat_commands_config: ["POST"],
    rcon_api.validate_chat_discord_webhooks_config: ["POST"],
    rcon_api.validate_expired_vip_config: ["POST"],
    rcon_api.validate_kills_discord_webhooks_config: ["POST"],
    rcon_api.validate_log_line_webhook_config: ["POST"],
    rcon_api.validate_log_stream_config: ["POST"],
    rcon_api.validate_name_kick_config: ["POST"],
    rcon_api.validate_rcon_connection_settings_config: ["POST"],
    rcon_api.validate_rcon_server_settings_config: ["POST"],
    rcon_api.validate_real_vip_config: ["POST"],
    rcon_api.validate_scoreboard_config: ["POST"],
    rcon_api.validate_seed_vip_config: ["POST"],
    rcon_api.validate_standard_broadcast_messages: ["POST"],
    rcon_api.validate_standard_punishments_messages: ["POST"],
    rcon_api.validate_standard_welcome_messages: ["POST"],
    rcon_api.validate_steam_config: ["POST"],
    rcon_api.validate_tk_ban_on_connect_config: ["POST"],
    rcon_api.validate_vac_game_bans_config: ["POST"],
    rcon_api.validate_votekick_autotoggle_config: ["POST"],
    rcon_api.validate_votemap_config: ["POST"],
    rcon_api.validate_watchlist_discord_webhooks_config: ["POST"],
    rcon_api.validate_watch_killrate_config: ["POST"],
    rcon_api.watch_player: ["POST"],
    rcon_api.get_date_scoreboard: ["GET"],
    rcon_api.get_blacklists: ["GET"],
    rcon_api.get_blacklist: ["GET"],
    rcon_api.create_blacklist: ["POST"],
    rcon_api.edit_blacklist: ["POST"],
    rcon_api.delete_blacklist: ["POST"],
    rcon_api.get_blacklist_records: ["GET"],
    rcon_api.add_blacklist_record: ["POST"],
    rcon_api.edit_blacklist_record: ["POST"],
    rcon_api.delete_blacklist_record: ["POST"],
    rcon_api.get_vip_lists: ["GET"],
    rcon_api.get_vip_lists_for_server: ["GET"],
    rcon_api.get_default_vip_list: ["GET"],
    rcon_api.get_vip_list: ["GET"],
    rcon_api.get_vip_list_record: ["GET"],
    rcon_api.get_player_vip_list_record: ["GET"],
    rcon_api.get_player_vip_records: ["GET"],
    rcon_api.get_active_vip_records: ["GET"],
    rcon_api.get_inactive_vip_records: ["GET"],
    rcon_api.get_pending_vip_records: ["GET"],
    rcon_api.get_all_vip_records: ["GET"],
    rcon_api.preview_manage_player_vips: ["POST"],
    rcon_api.manage_player_vips: ["POST"],
    rcon_api.adjust_vip_list_records: ["POST"],
    rcon_api.get_vip_list_records: ["GET"],
    rcon_api.preview_vip_list_import: ["POST"],
    rcon_api.preview_gameserver_vip_import: ["POST"],
    rcon_api.import_gameserver_vips: ["POST"],
    rcon_api.import_vip_list_records: ["POST"],
    rcon_api.get_vip_sync_plan: ["GET"],
    rcon_api.get_server_vip_sync_mode: ["GET"],
    rcon_api.set_server_vip_sync_mode: ["POST"],
    rcon_api.get_vip_sync_status: ["GET"],
    rcon_api.synchronize_vip_lists: ["POST"],
    rcon_api.remove_unknown_vip_from_gameserver: ["POST"],
    rcon_api.create_vip_list: ["POST"],
    rcon_api.upsert_vip_list_record: ["POST"],
    rcon_api.edit_vip_list: ["POST"],
    rcon_api.apply_vip_list_expiration: ["POST"],
    rcon_api.set_default_vip_list: ["POST"],
    rcon_api.clear_default_vip_list: ["POST"],
    rcon_api.delete_vip_list: ["POST"],
    rcon_api.add_vip_list_record: ["POST"],
    rcon_api.edit_vip_list_record: ["POST"],
    rcon_api.edit_vip_list_records: ["POST"],
    rcon_api.delete_vip_list_record: ["POST"],
    rcon_api.delete_pending_vip_record: ["POST"],
    rcon_api.delete_vip_list_records: ["POST"],
    rcon_api.move_vip_list_record: ["POST"],
    rcon_api.move_vip_list_records: ["POST"],
    rcon_api.unblacklist_player: ["POST"],
    rcon_api.get_webhook_queue_overview: ["GET"],
    rcon_api.get_all_webhook_queues: ["GET"],
    rcon_api.get_webhook_service_summary: ["GET"],
    rcon_api.reset_webhook_queues: ["POST"],
    rcon_api.reset_all_webhook_queues_for_server_number: ["POST"],
    rcon_api.reset_webhook_queue: ["POST"],
    rcon_api.reset_webhook_queue_type: ["POST"],
    rcon_api.reset_webhook_message_type: ["POST"],
}

game_endpoint_permissions, game_endpoint_http_methods = resolve_game_endpoints(
    rcon_api,
    rcon_api.config.game,
)
ENDPOINT_PERMISSIONS.update(game_endpoint_permissions)
RCON_ENDPOINT_HTTP_METHODS.update(game_endpoint_http_methods)

# Check to make sure that ENDPOINT_HTTP_METHODS and ENDPOINT_PERMISSIONS have the same endpoints
MISSING_ENDPOINTS = set(RCON_ENDPOINT_HTTP_METHODS).symmetric_difference(
    set(ENDPOINT_PERMISSIONS)
)

if len(MISSING_ENDPOINTS) > 0:
    logger.error(f"{MISSING_ENDPOINTS=}")
    sys.exit(1)

# Some get_ and deprecated endpoints accept POST requests
# TODO: remove deprecated endpoints
ALLOWED_METHODS_SPECIAL_CASES: dict[Callable, list[str]] = {
    rcon_api.get_players_history: ["GET", "POST"],
    rcon_api.get_historical_logs: ["GET", "POST"],
    rcon_api.get_recent_logs: ["GET", "POST"],
    rcon_api.unflag_player: ["POST"],
    rcon_api.clear_cache: ["POST"],
    rcon_api.unban: ["POST"],
}

commands = [
    ("get_version", get_version),
    ("get_connection_info", get_connection_info),
    ("get_public_info", get_public_info),
    ("run_raw_command", run_raw_command),
    ("get_system_usage", get_system_usage),
]

if not os.getenv("HLL_MAINTENANCE_CONTAINER") and not os.getenv(
    "HLL_WH_SERVICE_CONTAINER"
):
    logger.info("Initializing endpoints")

    # Dynamically register all the methods from ServerCtl
    # TODO: remove deprecated endpoints check once endpoints are removed
    for func, perms in ENDPOINT_PERMISSIONS.items():
        try:
            name = func.__name__
            commands.append(
                (
                    name,
                    expose_api_endpoint(
                        func=func,
                        command_name=name,
                        permissions=perms,
                        endpoint_allowed_http_methods=RCON_ENDPOINT_HTTP_METHODS,
                    ),
                ),
            )
        except:
            logger.exception(
                "Failed to initialized endpoint for %r - Most likely bad configuration",
                func,
            )
            raise
    logger.info("Done Initializing endpoints")
