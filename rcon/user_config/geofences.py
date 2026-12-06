"""Minimal persisted GeoFence controls; automatic policy controllers are separate."""

from pydantic import model_validator

from rcon.geofences.models import Settings
from rcon.user_config.utils import BaseUserConfig


class GeoFenceUserConfig(Settings, BaseUserConfig):
    NAME = "GeoFenceUserConfig"

    @model_validator(mode="after")
    def game_scope(self, info):
        game = (info.context or {}).get("game")
        if game is not None and any(p.boundary.game != game for p in self.manual):
            raise ValueError("Manual boundary game must match the selected server")
        if game is not None:
            from rcon.game import get_game_profile

            roles = get_game_profile(game).roles
            for protection in self.manual:
                unknown = set(protection.exemptions.roles) - set(roles)
                if unknown:
                    raise ValueError(
                        f"Unknown exemption roles: {', '.join(sorted(unknown))}"
                    )
        return self

    @staticmethod
    def save_to_db(values, dry_run=False):
        from rcon.user_config.utils import user_config_validation_context

        config = GeoFenceUserConfig.model_validate(
            values, context=user_config_validation_context()
        )
        if not dry_run:
            from rcon.geofences.configuration import save_configuration
            from rcon.geofences.models import Scope
            from rcon.types import GameEnum

            context = user_config_validation_context()
            save_configuration(
                Scope(
                    game=GameEnum.from_int(context["game_id"]),
                    server_number=context["server_number"],
                ),
                config.model_dump(mode="json"),
            )
