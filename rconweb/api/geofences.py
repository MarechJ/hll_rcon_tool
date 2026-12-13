"""Permission-controlled GeoFence browser endpoints. Validation is offline."""

from functools import wraps

from django.views.decorators.csrf import csrf_exempt
from pydantic import ValidationError

from crcon_geofences import Boundary, reference_from_layer, resolve_boundary
from rcon.game import get_game_profile
from rcon.geofences.configuration import (
    ConfigurationConflict,
    load_configuration,
    save_configuration,
)
from rcon.geofences.documents import DocumentError, strict_json, validate_document
from rcon.geofences.models import Protection, ProtectionKey, Scope
from rcon.geofences.service import GeoFenceService
from rcon.types import ServerInfo

from .audit_log import record_audit
from .auth import api_response, login_required
from .decorators import permission_required, require_http_methods


def audit_mutation(func):
    if not func.__name__.startswith("set_"):
        return func
    audited = record_audit(func)

    @wraps(func)
    def checked(request):
        # The existing audit decorator parses its arguments before calling us.
        # Reject malformed raw payloads before that parser can turn a 400 into a 500.
        try:
            body(request)
        except (DocumentError, ValueError, TypeError) as error:
            response = api_response(
                command=func.__name__, failed=True, error=str(error), status_code=400
            )
            response["Cache-Control"] = "no-store"
            return response
        return audited(request)

    return checked


def endpoint(permission, method):
    def decorate(func):
        @csrf_exempt
        @login_required()
        @permission_required(f"api.{permission}", raise_exception=True)
        @require_http_methods([method])
        @audit_mutation
        @wraps(func)
        def wrapped(request):
            try:
                result = func(request)
                response = api_response(
                    command=func.__name__, result=result, failed=False
                )
            except DocumentError as error:
                response = api_response(
                    command=func.__name__,
                    result={"valid": False, "errors": error.errors},
                    error=str(error),
                    failed=True,
                    status_code=400,
                )
            except ValidationError as error:
                response = api_response(
                    command=func.__name__,
                    result={
                        "errors": [
                            {
                                "path": ".".join(str(part) for part in item["loc"]),
                                "message": item["msg"],
                            }
                            for item in error.errors(
                                include_input=False,
                                include_context=False,
                                include_url=False,
                            )
                        ]
                    },
                    error="Check the boundary settings before previewing.",
                    failed=True,
                    status_code=400,
                )
            except ConfigurationConflict as error:
                response = api_response(
                    command=func.__name__,
                    error=str(error),
                    failed=True,
                    status_code=409,
                )
            except PermissionError as error:
                response = api_response(
                    command=func.__name__,
                    error=str(error),
                    failed=True,
                    status_code=403,
                )
            except (ValueError, TypeError, KeyError) as error:
                response = api_response(
                    command=func.__name__,
                    error=str(error),
                    failed=True,
                    status_code=400,
                )
            response["Cache-Control"] = "no-store"
            return response

        return wrapped

    return decorate


def scope():
    info = ServerInfo.from_env()
    return Scope(game=info.game, server_number=info.number)


def body(request):
    value = strict_json(request.body.decode("utf-8"))
    if not isinstance(value, dict):
        raise TypeError("Expected an object")
    return value


def service():
    from rcon.cache_utils import get_redis_client

    return GeoFenceService(get_redis_client(), scope())


@endpoint("can_view_geofences", "GET")
def get_geofence_config(request):
    from rcon.user_config.geofences import GeoFenceUserConfig

    return {
        **load_configuration(scope()),
        "schema": GeoFenceUserConfig.model_json_schema(),
    }


@endpoint("can_view_geofences", "POST")
def validate_geofence_document(request):
    import hllrcon

    config = validate_document(body(request)["document"], scope().game)
    profile = get_game_profile(scope().game)
    catalog = hllrcon.HLLLayer if scope().game == "hll" else hllrcon.HLLVLayer
    registered = catalog.all()
    known_layers = {layer.id for layer in registered}
    known_modes = {layer.game_mode.id.lower() for layer in registered}
    warnings = []
    for p in config.manual:
        if p.boundary.map_id and p.boundary.map_id not in profile.maps:
            warnings.append(
                f"{p.label}: map metadata is not installed; geometry will be unavailable."
            )
        unknown = set(p.boundary.layer_ids) - known_layers
        if unknown:
            warnings.append(
                f"{p.label}: layer metadata is not installed for {', '.join(sorted(unknown))}."
            )
        unknown = set(p.boundary.game_modes) - known_modes
        if unknown:
            warnings.append(
                f"{p.label}: modes are not in the installed catalog: {', '.join(sorted(unknown))}."
            )
        if p.exemptions.flags or p.exemptions.player_ids or p.round_id:
            warnings.append(
                f"{p.label}: contains local exemptions or a round binding; review before sharing."
            )
    return {
        "valid": True,
        "config": config.model_dump(mode="json"),
        "errors": [],
        "warnings": warnings,
    }


@endpoint("can_change_geofences", "POST")
def set_geofence_config(request):
    data = body(request)
    if not isinstance(data.get("revision"), str):
        raise TypeError("A configuration revision is required")
    config = validate_document(data["document"], scope().game)
    result = save_configuration(
        scope(),
        config.model_dump(mode="json"),
        expected_revision=data["revision"],
        can_control=request.user.has_perm("api.can_control_geofences"),
    )
    service().emit(
        "configuration_changed",
        by=request.user.get_username(),
        revision=result["revision"],
    )
    return result


@endpoint("can_view_geofences", "GET")
def get_geofence_reference(request):
    import hllrcon

    current = scope()
    profile = get_game_profile(current.game)
    catalog = hllrcon.HLLLayer if current.game == "hll" else hllrcon.HLLVLayer
    registered = catalog.all()
    layers = []
    for layer in registered:
        native = reference_from_layer(current.game, layer).reference
        if native is None:
            continue
        image_layer = next(
            (
                candidate
                for candidate in registered
                if candidate.map.id == layer.map.id
                and candidate.game_mode.id.lower() == "warfare"
            ),
            layer,
        )
        image_ref = reference_from_layer(current.game, image_layer).reference
        layers.append(
            {
                **native.model_dump(mode="json"),
                "name": profile.layers[layer.id].pretty_name
                if layer.id in profile.layers
                else layer.id,
                "image_url": f"/tac-maps/{layer.map.id}.webp",
                "image_bounds": image_ref.grid.bounds.model_dump(),
                "team_names": {
                    "allies": layer.map.allies.name,
                    "axis": layer.map.axis.name,
                },
                "team_icons": {
                    side: getattr(profile.layers[layer.id].map, side).name
                    for side in ("allies", "axis")
                }
                if layer.id in profile.layers
                else {},
            }
        )
    return {"game": current.game, "layers": layers, "roles": dict(profile.role_labels)}


@endpoint("can_view_geofences", "GET")
def get_geofence_status(request):
    current = service()
    return {
        "scope": current.scope.model_dump(),
        "runner": current.get_status(),
        "registry": current.registry().model_dump(mode="json"),
    }


@endpoint("can_view_geofences", "POST")
def preview_geofence_boundary(request):
    """Resolve preview geometry using the same library as enforcement, offline."""
    import hllrcon

    data = body(request)
    current = scope()
    definition = Boundary.model_validate(
        data["boundary"] if "boundary" in data else data["protection"]["boundary"]
    )
    if definition.game != current.game:
        raise ValueError("Boundary game must match the selected server")
    catalog = hllrcon.HLLLayer if current.game == "hll" else hllrcon.HLLVLayer
    layer = next(
        (layer for layer in catalog.all() if layer.id == data["layer_id"]), None
    )
    if layer is None:
        raise ValueError("Unknown map layer")
    native = reference_from_layer(current.game, layer)
    return {
        team: resolve_boundary(definition, native.reference, team=team).model_dump(
            mode="json"
        )
        if native.reference
        else {"boundary": None, "reason": native.reason}
        for team in ("allies", "axis")
    }


@endpoint("can_control_geofences", "POST")
def set_geofence_controls(request):
    data = body(request)
    old = load_configuration(scope())
    if data.get("revision") != old["revision"]:
        raise ConfigurationConflict(
            "Configuration changed; refresh and review the controls"
        )
    config = dict(old["config"])
    for key in ("enabled", "dry_run"):
        if not isinstance(data.get(key), bool):
            raise TypeError(f"{key} must be a boolean")
        config[key] = data[key]
    if not isinstance(data.get("revision"), str):
        raise TypeError("A configuration revision is required")
    result = save_configuration(scope(), config, expected_revision=data["revision"])
    service().emit(
        "controls_changed",
        by=request.user.get_username(),
        enabled=config["enabled"],
        dry_run=config["dry_run"],
    )
    return result


@endpoint("can_view_geofences", "GET")
def get_geofence_events(request):
    return service().events(after=request.GET.get("after"), limit=500)


@endpoint("can_control_geofences", "POST")
def set_geofence_override(request):
    data = body(request)
    current = service()
    persistent = data.get("persistent", False)
    if not isinstance(persistent, bool):
        raise TypeError("persistent must be a boolean")
    mode = data["mode"]
    round_id = None
    if mode != "automatic" and not persistent:
        from rcon.geofences.runtime import GeoFenceAutomod
        from rcon.rcon import get_rcon

        _, round_id, _ = GeoFenceAutomod(get_rcon(), current.redis)._context()
        if data.get("round_id") != round_id:
            raise ConfigurationConflict(
                "The verified round changed; refresh and review the override"
            )
    replacement = (
        Protection.model_validate(data["replacement"])
        if data.get("replacement")
        else None
    )
    target = ProtectionKey.model_validate(data["target"])
    current.set_manual_override(
        target,
        mode,
        by=request.user.get_username(),
        persistent=persistent,
        round_id=round_id,
        replacement=replacement,
    )
    current.emit(
        "override_changed",
        target=target.value,
        mode=mode,
        by=request.user.get_username(),
    )
    return True
