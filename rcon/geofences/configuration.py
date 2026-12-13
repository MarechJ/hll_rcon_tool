"""Database-serialised configuration writes, including browser/CLI concurrency."""

from contextlib import contextmanager

from sqlalchemy import select, text

from rcon.geofences.models import Scope, fingerprint


class ConfigurationConflict(ValueError):
    pass


@contextmanager
def _session():
    from rcon.models import get_session_maker

    # Unlike the legacy enter_session helper, propagate database failures so a
    # failed transaction can never be reported as a successful configuration save.
    with get_session_maker().begin() as session:
        yield session


def _row(sess, scope):
    from rcon.models import UserConfig
    from rcon.types import GameEnum
    from rcon.user_config.geofences import GeoFenceUserConfig

    return sess.scalar(
        select(UserConfig).where(
            UserConfig.game == int(GameEnum(scope.game).to_int()),
            UserConfig.server_number == scope.server_number,
            UserConfig.name == GeoFenceUserConfig.NAME,
        )
    )


def _model(row, scope):
    from rcon.user_config.geofences import GeoFenceUserConfig

    return GeoFenceUserConfig.model_validate(
        row.value if row else {}, context={"game": scope.game}
    )


def load_configuration(scope: Scope):
    with _session() as sess:
        model = _model(_row(sess, scope), scope)
        config = model.model_dump(mode="json")
    return {
        "config": config,
        "revision": fingerprint(config),
        "scope": scope.model_dump(),
    }


def save_configuration(
    scope: Scope, config, *, expected_revision=None, can_control=True
):
    from rcon.models import UserConfig
    from rcon.types import GameEnum
    from rcon.user_config.geofences import GeoFenceUserConfig

    validated = GeoFenceUserConfig.model_validate(config, context={"game": scope.game})
    data = validated.model_dump(mode="json")
    # Transaction locks also serialise first creation, before a row exists.
    lock_id = int(fingerprint([scope.model_dump(), GeoFenceUserConfig.NAME])[:15], 16)
    with _session() as sess:
        sess.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
        row = _row(sess, scope)
        old = _model(row, scope).model_dump(mode="json")
        if expected_revision is not None and expected_revision != fingerprint(old):
            raise ConfigurationConflict(
                "Configuration changed. Review the current version before applying your draft."
            )
        if not can_control and (
            data["enabled"] != old["enabled"]
            or data["dry_run"] != old["dry_run"]
            or data["enabled"]
            and not data["dry_run"]
        ):
            raise PermissionError(
                "Live configuration changes require GeoFence control permission"
            )
        if row is None:
            row = UserConfig(
                game=int(GameEnum(scope.game).to_int()),
                server_number=scope.server_number,
                name=GeoFenceUserConfig.NAME,
                value=data,
            )
            sess.add(row)
        else:
            row.value = data
    return {"config": data, "revision": fingerprint(data), "scope": scope.model_dump()}
