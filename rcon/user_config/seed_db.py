import logging

from sqlalchemy import select

from rcon.models import UserConfig, enter_session
from rcon.user_config import auto_settings
from rcon.user_config.auto_broadcast import AutoBroadcastUserConfig
from rcon.user_config.auto_kick import AutoVoteKickUserConfig
from rcon.user_config.auto_mod_level import AutoModLevelUserConfig
from rcon.user_config.auto_mod_no_leader import AutoModNoLeaderUserConfig
from rcon.user_config.auto_mod_seeding import AutoModSeedingUserConfig
from rcon.user_config.auto_mod_solo_tank import AutoModNoSoloTankUserConfig
from rcon.user_config.ban_tk_on_connect import BanTeamKillOnConnectUserConfig
from rcon.user_config.camera_notification import CameraNotificationUserConfig
from rcon.user_config.chat_commands import ChatCommandsUserConfig
from rcon.user_config.expired_vips import ExpiredVipsUserConfig
from rcon.user_config.geofences import GeoFenceUserConfig
from rcon.user_config.log_line_webhooks import LogLineWebhookUserConfig
from rcon.user_config.log_stream import LogStreamUserConfig
from rcon.user_config.name_kicks import NameKickUserConfig
from rcon.user_config.rcon_chat_commands import RConChatCommandsUserConfig
from rcon.user_config.rcon_connection_settings import RconConnectionSettingsUserConfig
from rcon.user_config.rcon_server_settings import RconServerSettingsUserConfig
from rcon.user_config.real_vip import RealVipUserConfig
from rcon.user_config.scoreboard import ScoreboardUserConfig
from rcon.user_config.seed_vip import SeedVIPUserConfig
from rcon.user_config.standard_messages import (
    StandardBroadcastMessagesUserConfig,
    StandardPunishmentMessagesUserConfig,
    StandardWelcomeMessagesUserConfig,
)
from rcon.user_config.steam import SteamUserConfig
from rcon.user_config.vac_game_bans import VacGameBansUserConfig
from rcon.user_config.vote_map import VoteMapUserConfig
from rcon.user_config.watch_killrate import WatchKillRateUserConfig
from rcon.user_config.webhooks import (
    AdminPingWebhooksUserConfig,
    AuditWebhooksUserConfig,
    CameraWebhooksUserConfig,
    ChatWebhooksUserConfig,
    KillsWebhooksUserConfig,
    WatchlistWebhooksUserConfig,
)

logger = logging.getLogger(__name__)


def seed_default_config():
    logger.info("Seeding DB")
    try:
        with enter_session() as sess:
            from rcon.user_config.utils import get_user_config_server_number
            from rcon.vip import initialize_default_vip_list

            server_number = get_user_config_server_number()
            new_server = (
                sess.scalar(
                    select(UserConfig.id)
                    .where(UserConfig.server_number == server_number)
                    .limit(1)
                )
                is None
            )
            auto_settings.AutoSettingsConfig().seed_db(sess)
            AdminPingWebhooksUserConfig.seed_db(sess)
            AuditWebhooksUserConfig.seed_db(sess)
            AutoBroadcastUserConfig.seed_db(sess)
            AutoModLevelUserConfig.seed_db(sess)
            AutoModNoLeaderUserConfig.seed_db(sess)
            AutoModNoSoloTankUserConfig.seed_db(sess)
            AutoModSeedingUserConfig.seed_db(sess)
            AutoVoteKickUserConfig.seed_db(sess)
            BanTeamKillOnConnectUserConfig.seed_db(sess)
            CameraNotificationUserConfig.seed_db(sess)
            CameraWebhooksUserConfig.seed_db(sess)
            ChatCommandsUserConfig.seed_db(sess)
            RConChatCommandsUserConfig.seed_db(sess)
            ChatWebhooksUserConfig.seed_db(sess)
            ExpiredVipsUserConfig.seed_db(sess)
            GeoFenceUserConfig.seed_db(sess)
            KillsWebhooksUserConfig.seed_db(sess)
            LogLineWebhookUserConfig.seed_db(sess)
            LogStreamUserConfig.seed_db(sess)
            NameKickUserConfig.seed_db(sess)
            RconConnectionSettingsUserConfig.seed_db(sess)
            RconServerSettingsUserConfig.seed_db(sess)
            RealVipUserConfig.seed_db(sess)
            ScoreboardUserConfig.seed_db(sess)
            SeedVIPUserConfig.seed_db(sess)
            StandardBroadcastMessagesUserConfig.seed_db(sess)
            StandardPunishmentMessagesUserConfig.seed_db(sess)
            StandardWelcomeMessagesUserConfig.seed_db(sess)
            SteamUserConfig.seed_db(sess)
            VacGameBansUserConfig.seed_db(sess)
            VoteMapUserConfig.seed_db(sess)
            WatchKillRateUserConfig.seed_db(sess)
            WatchlistWebhooksUserConfig.seed_db(sess)
            initialize_default_vip_list(sess, server_number, new_server=new_server)

    except Exception:
        logger.exception("Failed to seed DB")


if __name__ == "__main__":
    seed_default_config()
