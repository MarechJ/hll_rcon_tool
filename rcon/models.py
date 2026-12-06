import logging
import os
import re
import sys
from collections import defaultdict
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal, Optional, overload

import pydantic
from sqlalchemy import (
    JSON,
    TIMESTAMP,
    BigInteger,
    Engine,
    Enum,
    ForeignKey,
    NullPool,
    Pool,
    String,
    create_engine,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import InvalidRequestError, ProgrammingError
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)
from sqlalchemy.schema import Index, UniqueConstraint

from rcon.maps import Team
from rcon.types import (
    AuditLogType,
    BlacklistRecordType,
    BlacklistRecordWithBlacklistType,
    BlacklistRecordWithPlayerType,
    BlacklistSyncMethod,
    BlacklistType,
    BlacklistWithRecordsType,
    DBLogLineType,
    GameIntEnum,
    GameLayout,
    GetDetailedPlayer,
    MapMorale,
    MapScore,
    MapsType,
    MessageTemplateCategory,
    MessageTemplateType,
    PenaltyCountType,
    PlayerAccountType,
    PlayerActionState,
    PlayerActionType,
    PlayerAtCountType,
    PlayerCommentType,
    PlayerFlagType,
    PlayerNameType,
    PlayerOptinsType,
    PlayerProfileType,
    PlayerSessionType,
    PlayerSoldierType,
    PlayerStatsType,
    PlayerTeamAssociation,
    PlayerTeamConfidence,
    ServerCountType,
    SteamBansType,
    SteamInfoType,
    SteamPlayerSummaryType,
    StructuredLogLineWithMetaData,
    UnitHistoryEntry,
    VipListRecordType,
    VipListSyncMethod,
    VipListType,
    WatchListType,
)
from rcon.tz_unaware_column import UTCDateTime
from rcon.utils import (
    SafeStringFormat,
    get_server_number,
    humanize_timedelta,
    mask_to_server_numbers,
    server_numbers_to_mask,
)
from rcon.weapons import ALL_WEAPONS, WEAPON_SIDE_MAP, WeaponType

logger = logging.getLogger(__name__)

PLAYER_ID = "player_id"

_ENGINE: Engine | None = None


def _connection_name() -> str:
    """
    Identify what application component is using the SQLAlchemy session. This can be helpful when inspecting the connections
    in Postgres to identify the purpose of a connection. The connection name will be used as the application_name connection
    property and show up in the pg_stat_activity table:
    select * from pg_stat_activity;

    :return: str
    """
    args = sys.argv
    name = "CRCon Generic"
    if "manage.py" not in args[0]:
        # stuff like daphne, gunicorn (backend) etc
        name = args[0]
    elif len(args) > 1 and args[1] != "":
        # Take whatever argument we passed to manage.py (for Supervisor services, such as log_loop, etc)
        name = args[1]

    name = (os.getenv("SERVER_NUMBER") or "") + name
    # in the standard build (which we use in teh default docker setup) the name cannot exceed 63 chars (less than 64),
    # see https://www.postgresql.org/docs/current/runtime-config-logging.html#GUC-APPLICATION-NAME
    return name[:63]


def get_engine():
    global _ENGINE

    if _ENGINE:
        return _ENGINE
    url = os.getenv("HLL_DB_URL")
    if not url:
        msg = "No $HLL_DB_URL specified. Can't use database features"
        logger.error(msg)
        raise ValueError(msg)

    pool: type[Pool] | None = None
    if os.getenv("HLL_DB_DISABLE_CONNECTION_POOL") is not None:
        pool = NullPool

    _ENGINE = create_engine(
        url,
        poolclass=pool,
        echo=False,
        connect_args={"application_name": _connection_name()},
    )
    return _ENGINE


class Base(DeclarativeBase):
    # TODO: Replace dict[str, Any] w/ actual types
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        dict[str, Any]: JSONB,
        dict[str, int]: JSONB,
        SteamPlayerSummaryType: JSONB,
        SteamBansType: JSONB,
    }


class PlayerID(Base):
    __tablename__ = "steam_id_64"
    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[str] = mapped_column(
        "steam_id_64", nullable=False, index=True, unique=True
    )
    # # TODO: This is a temporary Steam ID column so that we can store the Steam ID somewhere for Vietnam servers.
    # This enables us in the future to retroactively merge the Vietnam and WW2 player data into a single player profile.
    steam_id: Mapped[str | None]
    created: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )
    names: Mapped[list["PlayerName"]] = relationship(
        back_populates="player",
        order_by="nullslast(desc(PlayerName.last_seen))",
    )
    # If you ever change the ordering of sessions make sure you change the playtime calc code
    sessions: Mapped[list["PlayerSession"]] = relationship(
        back_populates="player",
        order_by="desc(PlayerSession.created)",
    )
    received_actions: Mapped[list["PlayersAction"]] = relationship(
        back_populates="player",
        order_by="desc(PlayersAction.time)",
    )
    flags: Mapped[list["PlayerFlag"]] = relationship(back_populates="player")
    watchlist: Mapped["WatchList"] = relationship(back_populates="player")
    steaminfo: Mapped["SteamInfo"] = relationship(back_populates="player")
    comments: Mapped[list["PlayerComment"]] = relationship(back_populates="player")
    stats: Mapped["PlayerStats"] = relationship(back_populates="player")
    blacklists: Mapped[list["BlacklistRecord"]] = relationship(back_populates="player")

    vip_list_records: Mapped[list["VipListRecord"]] = relationship(
        back_populates="player"
    )
    game_observations: Mapped[list["PlayerIdentityGame"]] = relationship(
        back_populates="player",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    optins: Mapped[list["PlayerOptins"]] = relationship(back_populates="player")
    account: Mapped["PlayerAccount"] = relationship(back_populates="player")
    soldier: Mapped["PlayerSoldier"] = relationship(back_populates="player")

    @property
    def server_number(self) -> int:
        return int(os.getenv("SERVER_NUMBER"))  # type: ignore

    def get_penalty_count(self) -> PenaltyCountType:
        counts = defaultdict(int)
        for action in self.received_actions:
            try:
                action = PlayerActionState[action.action_type]
                counts[action] += 1
            except KeyError:
                continue

        return {
            PlayerActionState.KICK.name: counts[PlayerActionState.KICK],
            PlayerActionState.PUNISH.name: counts[PlayerActionState.PUNISH],
            PlayerActionState.TEMPBAN.name: counts[PlayerActionState.TEMPBAN],
            PlayerActionState.PERMABAN.name: counts[PlayerActionState.PERMABAN],
        }

    def get_total_playtime_seconds(self) -> int:
        total = 0

        for i, s in enumerate(self.sessions):
            if not s.end and s.start and i == 0:
                total += (datetime.now(tz=UTC) - s.start).total_seconds()
            elif s.end and s.start:
                total += (s.end - s.start).total_seconds()

        return int(total)

    def get_current_playtime_seconds(self) -> int:
        if self.sessions:
            if self.sessions[0].end:
                return 0
            start = self.sessions[0].start or self.sessions[0].created
            return int((datetime.now(tz=UTC) - start).total_seconds())
        return 0

    def to_dict(self, limit_sessions=5) -> PlayerProfileType:
        this_server = int(get_server_number())
        blacklists = [record.to_dict() for record in self.blacklists]
        is_blacklisted = any(
            record["is_active"]
            for record in [
                b
                for b in blacklists
                if b["blacklist"]["servers"] is None
                or any(server == this_server for server in b["blacklist"]["servers"])
            ]
        )
        # VIP status is populated by the service layer from VIP Lists.
        vips = []
        is_vip = False
        return {
            "id": self.id,
            PLAYER_ID: self.player_id,
            "steam_id": self.steam_id,
            "created": self.created,
            "names": [name.to_dict() for name in self.names],
            "sessions": [session.to_dict() for session in self.sessions][
                :limit_sessions
            ],
            "sessions_count": len(self.sessions),
            "total_playtime_seconds": self.get_total_playtime_seconds(),
            "current_playtime_seconds": self.get_current_playtime_seconds(),
            "received_actions": [action.to_dict() for action in self.received_actions],
            "penalty_count": self.get_penalty_count(),
            "blacklists": blacklists,
            "is_blacklisted": is_blacklisted,
            "flags": [f.to_dict() for f in (self.flags or [])],
            "watchlist": self.watchlist.to_dict() if self.watchlist else None,
            "is_watched": self.watchlist.is_watched if self.watchlist else False,
            "steaminfo": self.steaminfo.to_dict() if self.steaminfo else None,
            "vips": vips,
            "is_vip": is_vip,
            "soldier": self.soldier.to_dict(),
            "account": self.account.to_dict(),
        }

    def __str__(self) -> str:
        aka = " | ".join([n.name for n in self.names])
        return f"{self.player_id} {aka}"


class PlayerSoldier(Base):
    __tablename__ = "player_soldier"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id",
        ForeignKey("steam_id_64.id"),
        nullable=False,
        index=True,
        unique=True,
    )
    player: Mapped["PlayerID"] = relationship(back_populates="soldier")
    eos_id: Mapped[str | None] = mapped_column()
    name: Mapped[str | None] = mapped_column()
    level: Mapped[int] = mapped_column(default=0)
    platform: Mapped[str | None] = mapped_column()
    clan_tag: Mapped[str | None] = mapped_column()

    updated: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        default=lambda: datetime.now(tz=UTC),
        onupdate=lambda: datetime.now(tz=UTC),
    )

    @classmethod
    def update(cls, player: GetDetailedPlayer):
        logger.debug(f"Updating soldier {player['name']}")
        with enter_session() as sess:
            # Retrieve the PlayerID instance to get its ID for foreign key reference
            player_id_stmt = select(PlayerID).where(
                PlayerID.player_id == player["player_id"]
            )
            player_id_record = sess.execute(player_id_stmt).scalars().one_or_none()

            if not player_id_record:
                # Handle case where PlayerID does not exist
                logger.exception(
                    f"PlayerID not found for player_id: {player['player_id']}"
                )
                return

            player_id_fk = player_id_record.id

            # Query for existing PlayerSoldier
            profile_stmt = select(cls).where(
                cls.player_id_id == player_id_fk
            )  # Direct filter on FK; join optional here
            profile = sess.execute(profile_stmt).scalars().one_or_none()
            if not profile:
                # Create new instance
                profile = cls(player_id_id=player_id_fk)
                sess.add(profile)

            # Proceed with updates
            profile.eos_id = player["eos_id"]
            profile.name = player["name"]
            profile.platform = player["platform"]
            profile.clan_tag = player["clan_tag"]

            profile.level = max(profile.level, player["level"])

            sess.commit()

    @classmethod
    def update_missing_fields(
        cls,
        sess: Session,
        player_id: str,
        eos_id: str | None = None,
        name: str | None = None,
        level: int = 0,
        platform: str | None = None,
        clan_tag: str | None = None,
    ) -> tuple[Optional["PlayerSoldier"], bool]:
        """
        Update NULL fields only in PlayerSoldier for the given player_id.
        Does not overwrite any existing non-null values.
        Returns the updated PlayerSoldier instance or None if PlayerID not found.
        """
        # Look up PlayerID
        player_db = (
            sess.execute(select(PlayerID).where(PlayerID.player_id == player_id))
            .scalars()
            .one_or_none()
        )
        if not player_db:
            return None, False

        # Look up or create PlayerSoldier
        soldier_db = (
            sess.execute(select(cls).where(cls.player_id_id == player_db.id))
            .scalars()
            .one_or_none()
        )
        if not soldier_db:
            soldier_db = cls(player_id_id=player_db.id)
            sess.add(soldier_db)

        # Update only None fields
        changed = False
        if soldier_db.eos_id is None and eos_id is not None:
            soldier_db.eos_id = eos_id
            changed = True
        if soldier_db.name is None and name is not None:
            soldier_db.name = name
            changed = True
        if soldier_db.level == 0 and level is not None:
            soldier_db.level = level
            changed = True
        if soldier_db.platform is None and platform is not None:
            soldier_db.platform = platform
            changed = True
        if soldier_db.clan_tag is None and clan_tag is not None:
            soldier_db.clan_tag = clan_tag
            changed = True

        if changed:
            sess.commit()

        return soldier_db, changed

    def to_dict(self) -> PlayerSoldierType:
        return {
            "eos_id": self.eos_id,
            "name": self.name,
            "level": self.level,
            "platform": self.platform,
            "clan_tag": self.clan_tag,
            "updated": self.updated,
        }


class PlayerAccount(Base):
    __tablename__ = "player_account"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id",
        ForeignKey("steam_id_64.id"),
        nullable=False,
        index=True,
        unique=True,
    )
    player: Mapped["PlayerID"] = relationship(back_populates="account")
    name: Mapped[str | None] = mapped_column()
    discord_id: Mapped[str | None] = mapped_column()
    is_member: Mapped[bool] = mapped_column(default=False)
    # ISO 3166-1 alpha-2
    country: Mapped[str | None] = mapped_column(String(2))
    # ISO 639-1
    lang: Mapped[str] = mapped_column(String(2), default="en")

    updated: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        default=lambda: datetime.now(tz=UTC),
        onupdate=lambda: datetime.now(tz=UTC),
    )

    @classmethod
    def update_account(
        cls,
        sess: Session,
        player_id: str,
        name: str | None = None,
        discord_id: str | None = None,
        is_member: bool = False,
        country: str | None = None,
        lang: str = "en",
    ) -> Optional["PlayerAccount"]:
        """
        Update all fields in PlayerAccount for the given player_id.
        All fields can be updated, including setting them to null.
        Returns (updated PlayerAccount instance, changed flag) or None if PlayerID not found.
        """
        # Look up PlayerID
        player_db = (
            sess.execute(select(PlayerID).where(PlayerID.player_id == player_id))
            .scalars()
            .one_or_none()
        )
        if not player_db:
            return None

        # Look up or create PlayerAccount
        account_db = (
            sess.execute(select(cls).where(cls.player_id_id == player_db.id))
            .scalars()
            .one_or_none()
        )
        if not account_db:
            account_db = cls(player_id_id=player_db.id)
            sess.add(account_db)

        account_db.name = name
        account_db.discord_id = discord_id
        account_db.is_member = is_member
        account_db.country = country.upper() if country else None
        account_db.lang = lang.lower() if lang else "en"
        sess.commit()

        return account_db

    def to_dict(self) -> PlayerAccountType:
        return {
            "name": self.name,
            "discord_id": self.discord_id,
            "is_member": self.is_member,
            "country": self.country,
            "lang": self.lang,
            "updated": self.updated,
        }


class SteamInfo(Base):
    __tablename__ = "steam_info"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id",
        ForeignKey("steam_id_64.id"),
        nullable=False,
        index=True,
        unique=True,
    )
    created: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )
    updated: Mapped[datetime] = mapped_column(
        UTCDateTime, onupdate=lambda: datetime.now(UTC)
    )
    profile: Mapped[SteamPlayerSummaryType] = mapped_column(default=JSONB.NULL)
    country: Mapped[str | None] = mapped_column(index=True)
    bans: Mapped[SteamBansType] = mapped_column(default=JSONB.NULL)

    player: Mapped[PlayerID] = relationship(back_populates="steaminfo")

    @property
    def has_bans(self):
        return any(
            self.bans.get(k)
            for k in [
                "VACBanned",
                "NumberOfVACBans",
                "DaysSinceLastBan",
                "NumberOfGameBans",
            ]
            if self.bans
        )

    def to_dict(self) -> SteamInfoType:
        return {
            "id": self.id,
            "created": self.created,
            "updated": self.updated,
            "profile": self.profile,
            "country": self.country if self.country else None,
            "bans": self.bans,
            "has_bans": self.has_bans,
        }


class WatchList(Base):
    __tablename__ = "player_watchlist"

    id: Mapped[int] = mapped_column(primary_key=True)
    modified: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id",
        ForeignKey("steam_id_64.id"),
        nullable=False,
        index=True,
        unique=True,
    )
    is_watched: Mapped[bool] = mapped_column(nullable=False)
    reason: Mapped[str] = mapped_column(default="")
    by: Mapped[str] = mapped_column()
    count: Mapped[int] = mapped_column(default=0)

    player: Mapped[PlayerID] = relationship(back_populates="watchlist")

    def to_dict(self) -> WatchListType:
        return {
            "id": self.id,
            "modified": self.modified,
            PLAYER_ID: self.player.player_id,
            "is_watched": self.is_watched,
            "reason": self.reason,
            "by": self.by,
            "count": self.count,
        }


class UserConfig(Base):
    __tablename__ = "user_config"
    __table_args__ = (
        UniqueConstraint(
            "game",
            "server_number",
            "name",
            name="uq_user_config_game_server_number_name",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column()
    game: Mapped[int] = mapped_column(
        default=GameIntEnum.HLL_WW2.value,
        server_default=str(GameIntEnum.HLL_WW2.value),
    )
    server_number: Mapped[int] = mapped_column()
    value: Mapped[dict[str, Any]] = mapped_column()

    @property
    def key(self) -> str:
        """Unique config key used for caching in Redis

        Returns:
            str: The key
        """
        return f"{self.game}_{self.server_number}_{self.name}"


class PlayerFlag(Base):
    __tablename__ = "player_flags"
    __table_args__ = (
        UniqueConstraint("playersteamid_id", "flag", name="unique_flag_player_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    flag: Mapped[str] = mapped_column(nullable=False, index=True)
    comment: Mapped[str] = mapped_column(String, nullable=True)
    managed_by_vip_list: Mapped[bool] = mapped_column(default=False, nullable=False)
    modified: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )

    player: Mapped[PlayerID] = relationship(back_populates="flags")

    def to_dict(self) -> PlayerFlagType:
        return {
            "id": self.id,
            "flag": self.flag,
            "comment": self.comment,
            "modified": self.modified,
            "managed_by_vip_list": self.managed_by_vip_list,
        }


class PlayerOptins(Base):
    __tablename__ = "player_optins"
    __table_args__ = (
        UniqueConstraint(
            "playersteamid_id", "optin_name", name="unique_optins_player_id"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    optin_name: Mapped[str] = mapped_column(nullable=False, index=True)
    optin_value: Mapped[str] = mapped_column(nullable=True)
    modified: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )

    player: Mapped[PlayerID] = relationship(back_populates="optins")

    def to_dict(self) -> PlayerOptinsType:
        return {
            "id": self.id,
            "optin_name": self.optin_name,
            "optin_value": self.optin_value,
            "modified": self.modified,
        }


class PlayerName(Base):
    __tablename__ = "player_names"
    __table_args__ = (
        UniqueConstraint("playersteamid_id", "name", name="unique_name_steamid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(nullable=False)
    created: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )
    last_seen: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )

    player: Mapped[PlayerID] = relationship(back_populates="names")

    def to_dict(self) -> PlayerNameType:
        return {
            "id": self.id,
            "name": self.name,
            PLAYER_ID: self.player.player_id,
            "created": self.created,
            "last_seen": self.last_seen,
        }


class PlayerSession(Base):
    __tablename__ = "player_sessions"
    __table_args__ = (
        Index(
            "ix_player_sessions_playersteamid_id_end_start_created",
            "playersteamid_id",
            "end",
            "start",
            "created",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    start: Mapped[datetime] = mapped_column(UTCDateTime)
    end: Mapped[datetime] = mapped_column(UTCDateTime)
    created: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )
    server_number: Mapped[int] = mapped_column()
    server_name: Mapped[str] = mapped_column()

    player: Mapped[PlayerID] = relationship(back_populates="sessions")

    def to_dict(self) -> PlayerSessionType:
        return {
            "id": self.id,
            PLAYER_ID: self.player.player_id,
            "start": self.start,
            "end": self.end,
            "created": self.created,
        }


class PlayersAction(Base):
    __tablename__ = "players_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    action_type: Mapped[str] = mapped_column(nullable=False)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column()
    by: Mapped[str] = mapped_column()
    time: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(UTC)
    )

    player: Mapped[PlayerID] = relationship(back_populates="received_actions")

    def to_dict(self) -> PlayerActionType:
        return {
            "action_type": self.action_type,
            "reason": self.reason,
            "by": self.by,
            "time": self.time,
        }


class LogLine(Base):
    __tablename__ = "log_lines"
    __table_args__ = (
        UniqueConstraint("event_time", "raw", name="unique_log_line"),
        Index("ix_log_lines_server_event_time_id", "server", "event_time", "id"),
        Index("ix_log_lines_type_event_time", "type", "event_time"),
        Index(
            "ix_log_lines_player1_steamid_event_time", "player1_steamid", "event_time"
        ),
        Index(
            "ix_log_lines_player2_steamid_event_time", "player2_steamid", "event_time"
        ),
        Index("ix_log_lines_player1_name_event_time", "player1_name", "event_time"),
        Index("ix_log_lines_player2_name_event_time", "player2_name", "event_time"),
        Index(
            "ix_log_lines_type_trgm",
            "type",
            postgresql_using="gin",
            postgresql_ops={"type": "gin_trgm_ops"},
        ),
        Index(
            "ix_log_lines_player1_name_trgm",
            "player1_name",
            postgresql_using="gin",
            postgresql_ops={"player1_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_log_lines_player2_name_trgm",
            "player2_name",
            postgresql_using="gin",
            postgresql_ops={"player2_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(default=1)
    creation_time: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=lambda: datetime.now(UTC)
    )
    event_time: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(nullable=True)
    player1_name: Mapped[str] = mapped_column(nullable=True)
    player1_player_id: Mapped[int] = mapped_column(
        "player1_steamid", ForeignKey("steam_id_64.id"), nullable=True
    )
    player2_name: Mapped[str] = mapped_column(nullable=True)
    player2_player_id: Mapped[int] = mapped_column(
        "player2_steamid", ForeignKey("steam_id_64.id"), nullable=True
    )
    weapon: Mapped[str] = mapped_column()
    raw: Mapped[str] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column()
    player_1: Mapped[PlayerID] = relationship(foreign_keys=[player1_player_id])
    player_2: Mapped[PlayerID] = relationship(foreign_keys=[player2_player_id])
    server: Mapped[str] = mapped_column()
    game: Mapped[int] = mapped_column(
        default=GameIntEnum.HLL_WW2.value, server_default=str(GameIntEnum.HLL_WW2.value)
    )

    def get_weapon(self) -> str | None:
        if self.weapon:
            return self.weapon
        # Backward compatibility for logs before weapon was added
        if self.type and self.type.lower() in ("kill", "team kill"):
            try:
                return self.raw.rsplit(" with ", 1)[-1]
            except:  # noqa
                logger.exception("Unable to extract weapon")

        return None

    def to_dict(self) -> DBLogLineType:
        # TODO: Fix typing
        return {
            "id": self.id,
            "version": self.version,
            "creation_time": self.creation_time,
            "event_time": self.event_time,
            "type": self.type,
            "player1_name": self.player1_name,
            "player1_id": self.player_1.player_id if self.player_1 else None,
            "player2_name": self.player2_name,
            "player2_id": self.player_2.player_id if self.player_2 else None,
            "raw": self.raw,
            "content": self.content,
            "server": self.server,
            "weapon": self.get_weapon(),
        }

    def compatible_dict(self) -> StructuredLogLineWithMetaData:
        # TODO: Add typing
        return {
            "version": self.version,
            "timestamp_ms": int(self.event_time.timestamp() * 1000),
            "event_time": self.event_time,
            "relative_time_ms": None,  # TODO
            "raw": self.raw,
            "line_without_time": None,  # TODO
            "action": self.type,
            "player_name_1": self.player1_name,
            "player_id_1": self.player_1.player_id if self.player_1 else None,
            "player_name_2": self.player2_name,
            "player_id_2": self.player_2.player_id if self.player_2 else None,
            "weapon": self.get_weapon(),
            "message": self.content,
            "sub_content": None,  # TODO
        }


class Maps(Base):
    __tablename__ = "map_history"
    __table_args__ = (
        UniqueConstraint(
            "start", "end", "server_number", "map_name", name="unique_map"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    creation_time: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=lambda: datetime.now(UTC)
    )
    start: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    end: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    server_number: Mapped[int] = mapped_column(index=True)
    map_name: Mapped[str] = mapped_column(nullable=False, index=True)
    # A dict with the result of the game mapped as Axis=int, Allied=int
    result: Mapped[dict[str, int]] = mapped_column(nullable=True)
    game_layout: Mapped["GameLayout"] = mapped_column(
        JSON, nullable=False, default=GameLayout
    )
    cap_flips: Mapped[list[MapScore]] = mapped_column(JSON, nullable=False, default=[])
    morale_history: Mapped[list[MapMorale]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    initial_morale: Mapped[int | None] = mapped_column(nullable=True)
    match_time: Mapped[int] = mapped_column(default=0)
    game: Mapped[int] = mapped_column(
        default=GameIntEnum.HLL_WW2.value, server_default=str(GameIntEnum.HLL_WW2.value)
    )

    player_stats: Mapped[list["PlayerStats"]] = relationship(back_populates="map")

    def to_dict(self, with_stats=False) -> MapsType:
        return {
            "id": self.id,
            "creation_time": self.creation_time,
            "start": self.start.replace(tzinfo=UTC),
            "end": self.end.replace(tzinfo=UTC),
            "server_number": self.server_number,
            "map_name": self.map_name,
            "result": (
                {
                    "axis": self.result.get("Axis", 0),
                    "allied": self.result.get("Allied", 0),
                }
                if self.result is not None and self.result.get("Allied") is not None
                else None
            ),
            "game_layout": self.game_layout,
            "cap_flips": self.cap_flips,
            "morale_history": self.morale_history,
            "initial_morale": self.initial_morale,
            "match_time": self.match_time,
            "player_stats": (
                []
                if not with_stats or not self.player_stats
                else [s.to_dict() for s in self.player_stats]
            ),
        }


def calc_weapon_type_usage(weapons: dict[str, int]) -> dict[WeaponType, int]:
    kills_by_type = defaultdict(int)

    for weapon_name, count in weapons.items():
        if weapon_name in ALL_WEAPONS:
            weapon_type = ALL_WEAPONS[weapon_name]
            kills_by_type[weapon_type.value] += count

    return dict(kills_by_type)


class PlayerStats(Base):
    __tablename__ = "player_stats"
    __table_args__ = (
        UniqueConstraint("playersteamid_id", "map_id", name="unique_map_player"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    map_id: Mapped[int] = mapped_column(
        ForeignKey("map_history.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column()
    kills: Mapped[int] = mapped_column()
    kills_streak: Mapped[int] = mapped_column()
    deaths: Mapped[int] = mapped_column()
    deaths_without_kill_streak: Mapped[int] = mapped_column()
    teamkills: Mapped[int] = mapped_column()
    teamkills_streak: Mapped[int] = mapped_column()
    deaths_by_tk: Mapped[int] = mapped_column()
    deaths_by_tk_streak: Mapped[int] = mapped_column()
    nb_vote_started: Mapped[int] = mapped_column()
    nb_voted_yes: Mapped[int] = mapped_column()
    nb_voted_no: Mapped[int] = mapped_column()
    time_seconds: Mapped[int] = mapped_column()
    kills_per_minute: Mapped[float] = mapped_column()
    deaths_per_minute: Mapped[float] = mapped_column()
    kill_death_ratio: Mapped[float] = mapped_column()
    longest_life_secs: Mapped[int] = mapped_column()
    shortest_life_secs: Mapped[int] = mapped_column()
    combat: Mapped[int] = mapped_column()
    offense: Mapped[int] = mapped_column()
    defense: Mapped[int] = mapped_column()
    support: Mapped[int] = mapped_column()
    vehicle_kills: Mapped[int] = mapped_column()
    vehicles_destroyed: Mapped[int] = mapped_column()
    most_killed: Mapped[dict[str, int]] = mapped_column()
    death_by: Mapped[dict[str, int]] = mapped_column()
    weapons: Mapped[dict[str, int]] = mapped_column()
    death_by_weapons: Mapped[dict[str, int]] = mapped_column()
    level: Mapped[int] = mapped_column()
    kills_and_assists: Mapped[int] = mapped_column()
    deaths_and_redeploys: Mapped[int] = mapped_column()
    units: Mapped[list[UnitHistoryEntry]] = mapped_column(JSON)

    player: Mapped[PlayerID] = relationship(
        foreign_keys=[player_id_id], back_populates="stats"
    )
    map: Mapped[Maps] = relationship(back_populates="player_stats")

    def detect_team(self) -> PlayerTeamAssociation:
        # Unit history is a direct record of the player's team and is therefore
        # more reliable than inferring it from weapons. Each entry applies until
        # the next one; unassigned and offline spans are excluded.
        unit_team_map = {1: Team.ALLIES, 2: Team.AXIS}
        ordered_units = sorted(self.units or [], key=lambda unit: unit["ts"])
        team_seconds = {Team.ALLIES: 0, Team.AXIS: 0}
        unit_teams = set()
        match_time = self.map.match_time if self.map is not None else None
        for index, unit in enumerate(ordered_units):
            team = unit_team_map.get(unit["team"])
            if team is None:
                continue
            unit_teams.add(team)
            end = (
                ordered_units[index + 1]["ts"]
                if index + 1 < len(ordered_units)
                else match_time
            )
            if end is not None:
                team_seconds[team] += max(0, end - unit["ts"])

        if len(unit_teams) > 1:
            allies_seconds = team_seconds[Team.ALLIES]
            axis_seconds = team_seconds[Team.AXIS]
            total_seconds = allies_seconds + axis_seconds
            if allies_seconds == axis_seconds:
                side = Team.UNKNOWN
                ratio = 50
            elif allies_seconds > axis_seconds:
                side = Team.ALLIES
                ratio = round(allies_seconds / total_seconds * 100, 2)
            else:
                side = Team.AXIS
                ratio = round(axis_seconds / total_seconds * 100, 2)
            return PlayerTeamAssociation(
                side=side,
                confidence=PlayerTeamConfidence.MIXED,
                ratio=ratio,
            )
        if unit_teams:
            return PlayerTeamAssociation(
                side=unit_teams.pop(),
                confidence=PlayerTeamConfidence.STRONG,
                ratio=100,
            )

        def get_value(item):
            return item[1]

        axis_count = 0
        allies_count = 0
        if len(self.weapons) > 0:
            for weapon in sorted(self.weapons.items(), key=get_value, reverse=True):
                if WEAPON_SIDE_MAP.get(weapon[0]) == Team.ALLIES:
                    allies_count += weapon[1]
                elif WEAPON_SIDE_MAP.get(weapon[0]) == Team.AXIS:
                    axis_count += weapon[1]

        if len(self.death_by_weapons) > 0:
            for weapon in sorted(
                self.death_by_weapons.items(), key=get_value, reverse=True
            ):
                if WEAPON_SIDE_MAP.get(weapon[0]) is None:
                    continue
                op = (
                    Team.AXIS
                    if WEAPON_SIDE_MAP.get(weapon[0]) == Team.ALLIES
                    else Team.ALLIES
                )
                if op == Team.ALLIES:
                    allies_count += weapon[1]
                elif op == Team.AXIS:
                    axis_count += weapon[1]

        assoc: PlayerTeamAssociation
        if axis_count == 0 and allies_count == 0:
            return PlayerTeamAssociation(
                side=Team.UNKNOWN, confidence=PlayerTeamConfidence.STRONG, ratio=0
            )
        elif axis_count > allies_count:
            assoc = PlayerTeamAssociation(
                side=Team.AXIS,
                confidence=PlayerTeamConfidence.MIXED,
                ratio=round(axis_count / (axis_count + allies_count) * 100, 2),
            )
        elif allies_count > axis_count:
            assoc = PlayerTeamAssociation(
                side=Team.ALLIES,
                confidence=PlayerTeamConfidence.MIXED,
                ratio=round(allies_count / (axis_count + allies_count) * 100, 2),
            )
        else:
            assoc = PlayerTeamAssociation(
                side=Team.UNKNOWN,
                confidence=PlayerTeamConfidence.MIXED,
                ratio=50,
            )
        assoc["confidence"] = (
            PlayerTeamConfidence.STRONG
            if assoc["ratio"] > 85
            else PlayerTeamConfidence.MIXED
        )
        return assoc

    def to_dict(self) -> PlayerStatsType:
        return {
            "id": self.id,
            PLAYER_ID: self.player.player_id,
            "player": self.name,
            "platform": (
                self.player.soldier.platform
                if self.player and self.player.soldier
                else None
            ),
            "steaminfo": (
                self.player.steaminfo.to_dict()
                if self.player and self.player.steaminfo
                else None
            ),
            "map_id": self.map_id,
            "kills": self.kills,
            "kills_by_type": calc_weapon_type_usage(self.weapons),
            "kills_streak": self.kills_streak,
            "deaths": self.deaths,
            "deaths_by_type": calc_weapon_type_usage(self.death_by_weapons),
            "deaths_without_kill_streak": self.deaths_without_kill_streak,
            "teamkills": self.teamkills,
            "teamkills_streak": self.teamkills_streak,
            "deaths_by_tk": self.deaths_by_tk,
            "deaths_by_tk_streak": self.deaths_by_tk_streak,
            "nb_vote_started": self.nb_vote_started,
            "nb_voted_yes": self.nb_voted_yes,
            "nb_voted_no": self.nb_voted_no,
            "time_seconds": self.time_seconds,
            "kills_per_minute": self.kills_per_minute,
            "deaths_per_minute": self.deaths_per_minute,
            "kill_death_ratio": self.kill_death_ratio,
            "longest_life_secs": self.longest_life_secs,
            "shortest_life_secs": self.shortest_life_secs,
            "combat": self.combat,
            "offense": self.offense,
            "defense": self.defense,
            "support": self.support,
            "vehicle_kills": self.vehicle_kills,
            "vehicles_destroyed": self.vehicles_destroyed,
            "most_killed": self.most_killed,
            "death_by": self.death_by,
            "weapons": self.weapons,
            "death_by_weapons": self.death_by_weapons,
            "team": self.detect_team(),
            "level": self.level,
            "kills_and_assists": self.kills_and_assists,
            "deaths_and_redeploys": self.deaths_and_redeploys,
            "units": self.units,
        }


class PlayerComment(Base):
    __tablename__ = "player_comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    creation_time: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=lambda: datetime.now(UTC)
    )
    by: Mapped[str] = mapped_column()
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    content: Mapped[str] = mapped_column(nullable=False)

    player: Mapped[PlayerID] = relationship(back_populates="comments")

    def to_dict(self) -> PlayerCommentType:
        return {
            "id": self.id,
            "creation_time": self.creation_time,
            "player_id": self.player.player_id,
            "content": self.content,
            "by": self.by,
        }


class ServerCount(Base):
    __tablename__ = "server_counts"
    __table_args__ = (
        UniqueConstraint("server_number", "datapoint_time", name="unique_server_count"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    server_number: Mapped[int] = mapped_column()
    creation_time: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=lambda: datetime.now(UTC)
    )
    datapoint_time: Mapped[datetime] = mapped_column(TIMESTAMP, unique=True, index=True)
    map_id: Mapped[int] = mapped_column(
        ForeignKey("map_history.id"), nullable=False, index=True
    )
    count: Mapped[int] = mapped_column(nullable=False)
    vip_count: Mapped[int] = mapped_column(nullable=False)
    players: Mapped["PlayerAtCount"] = relationship(back_populates="data_point")
    map: Mapped[Maps] = relationship(lazy="joined")

    def to_dict(self, players_as_tuple=False, with_player_list=True) -> ServerCountType:
        players = []

        if with_player_list and self.players:
            for p in self.players:
                p = p.to_dict()
                if players_as_tuple:
                    players.append((p["name"], p[PLAYER_ID], p["vip"]))
                else:
                    players.append(p)

        # TODO: Fix typing
        return {
            "server_number": self.server_number,
            "minute": self.datapoint_time,
            "count": self.count,
            "players": self.players,
            "map": self.map.map_name,
            "vip_count": self.vip_count,
        }


class PlayerAtCount(Base):
    __tablename__ = "player_at_count"
    __table_args__ = (
        UniqueConstraint(
            "playersteamid_id", "servercount_id", name="unique_player_at_count"
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        "playersteamid_id", ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    servercount_id: Mapped[int] = mapped_column(
        ForeignKey("server_counts.id"), nullable=False, index=True
    )
    vip: Mapped[bool] = mapped_column()
    data_point: Mapped[ServerCount] = relationship(back_populates="players")
    player: Mapped[PlayerID] = relationship(lazy="joined")

    def to_dict(self) -> PlayerAtCountType:
        try:
            name = self.player.names[0].name
        except:  # noqa
            logger.exception("Unable to load name for %s", self.player.player_id)
            name = ""

        return {
            PLAYER_ID: self.player.player_id,
            "name": name,
            "vip": self.vip,
        }


class PlayerIdentityGame(Base):
    """Record games in which a concrete PlayerID identity was observed."""

    __tablename__ = "player_identity_game"
    __table_args__ = (
        UniqueConstraint(
            "player_id_id",
            "game",
            name="unique_player_identity_game",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id_id: Mapped[int] = mapped_column(
        ForeignKey("steam_id_64.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    game: Mapped[str] = mapped_column(String(16), nullable=False)
    first_seen: Mapped[datetime] = mapped_column(
        UTCDateTime,
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    last_seen: Mapped[datetime] = mapped_column(
        UTCDateTime,
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    player: Mapped[PlayerID] = relationship(back_populates="game_observations")


class VipList(Base):
    __tablename__ = "vip_list"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False)
    sync: Mapped[VipListSyncMethod] = mapped_column(
        Enum(VipListSyncMethod, name="viplistsyncmethod"),
        default=VipListSyncMethod.IGNORE_UNKNOWN,
        nullable=False,
    )
    servers: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    expired_retention_days: Mapped[int | None] = mapped_column(nullable=True)
    default_expiration_seconds: Mapped[int | None] = mapped_column(nullable=True)
    flags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    records: Mapped[list["VipListRecord"]] = relationship(
        back_populates="vip_list",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    pending_records: Mapped[list["VipListPendingRecord"]] = relationship(
        back_populates="vip_list",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    defaults: Mapped[list["VipListDefault"]] = relationship(
        back_populates="vip_list",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    shares: Mapped[list["VipListShare"]] = relationship(
        back_populates="vip_list", cascade="all, delete-orphan", passive_deletes=True
    )
    partner_import: Mapped["VipListImport | None"] = relationship(
        back_populates="vip_list",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def get_server_numbers(self) -> set[int] | None:
        if self.servers is None:
            return None
        return mask_to_server_numbers(self.servers)

    def set_server_numbers(self, server_numbers: Sequence[int] | None) -> None:
        self.servers = (
            None if server_numbers is None else server_numbers_to_mask(*server_numbers)
        )

    def to_dict(self) -> VipListType:
        server_numbers = self.get_server_numbers()
        return {
            "id": self.id,
            "name": self.name,
            "sync": self.sync,
            "expired_retention_days": self.expired_retention_days,
            "default_expiration_seconds": self.default_expiration_seconds,
            "flags": self.flags or [],
            "servers": sorted(server_numbers) if server_numbers is not None else None,
            "is_imported": self.partner_import is not None,
            "has_active_shares": any(
                share.revoked_at is None
                and (share.expires_at is None or share.expires_at > datetime.now(UTC))
                for share in self.shares
            ),
        }


class VipListShare(Base):
    """One revocable, read-only credential for a single VIP list."""

    __tablename__ = "vip_list_share"

    id: Mapped[int] = mapped_column(primary_key=True)
    vip_list_id: Mapped[int] = mapped_column(
        ForeignKey("vip_list.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(150))
    last_used_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    vip_list: Mapped[VipList] = relationship(back_populates="shares")


class VipListImport(Base):
    """Remote source for a read-only, locally scoped VIP list."""

    __tablename__ = "vip_list_import"

    vip_list_id: Mapped[int] = mapped_column(
        ForeignKey("vip_list.id", ondelete="CASCADE"), primary_key=True
    )
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    encrypted_token: Mapped[str] = mapped_column(nullable=False)
    encrypted_webhook_url: Mapped[str | None]
    approve_new: Mapped[bool] = mapped_column(default=True, nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    suspended_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    last_error_notified_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True)
    )
    vip_list: Mapped[VipList] = relationship(back_populates="partner_import")


class VipListDefault(Base):
    __tablename__ = "vip_list_default"

    server_number: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=False,
    )
    vip_list_id: Mapped[int] = mapped_column(
        ForeignKey("vip_list.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    vip_list: Mapped[VipList] = relationship(back_populates="defaults")


class VipServerSyncConfig(Base):
    __tablename__ = "vip_server_sync_config"

    server_number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    sync: Mapped[VipListSyncMethod] = mapped_column(
        Enum(VipListSyncMethod, name="viplistsyncmethod", create_type=False),
        nullable=False,
        default=VipListSyncMethod.IGNORE_UNKNOWN,
    )


class VipManagedPlayer(Base):
    """Durable ownership of a gameserver VIP, surviving list record removal."""

    __tablename__ = "vip_managed_player"

    server_number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    player_id: Mapped[str] = mapped_column(String(64), primary_key=True)


class VipListPendingRecord(Base):
    """VIP record waiting for a target-game player identity."""

    __tablename__ = "vip_list_pending_record"
    __table_args__ = (
        UniqueConstraint(
            "steam_id",
            "vip_list_id",
            name="unique_pending_vip_steam_id_vip_list",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    vip_list_id: Mapped[int] = mapped_column(
        ForeignKey("vip_list.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    steam_id: Mapped[str] = mapped_column(String(17), nullable=False, index=True)
    admin_name: Mapped[str] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        default=lambda: datetime.now(tz=UTC),
        nullable=False,
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    resolution_error: Mapped[str | None]
    description: Mapped[str | None]
    notes: Mapped[str | None]
    expires_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=True,
    )

    vip_list: Mapped[VipList] = relationship(back_populates="pending_records")


class VipListRecord(Base):
    __tablename__ = "vip_list_record"
    __table_args__ = (
        UniqueConstraint(
            "player_id_id",
            "vip_list_id",
            name="unique_vip_player_id_vip_list",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    admin_name: Mapped[str] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        default=lambda: datetime.now(tz=UTC),
        nullable=False,
    )
    active: Mapped[bool] = mapped_column(default=True, nullable=False)
    partner_approved: Mapped[bool] = mapped_column(default=True, nullable=False)
    partner_excluded: Mapped[bool] = mapped_column(default=False, nullable=False)
    partner_present: Mapped[bool] = mapped_column(default=True, nullable=False)
    partner_deactivated_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True)
    )
    description: Mapped[str | None]
    notes: Mapped[str | None]
    expires_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=True,
    )

    player_id_id: Mapped[int] = mapped_column(
        ForeignKey("steam_id_64.id"),
        nullable=False,
        index=True,
    )
    vip_list_id: Mapped[int] = mapped_column(
        ForeignKey("vip_list.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    player: Mapped[PlayerID] = relationship(back_populates="vip_list_records")
    vip_list: Mapped[VipList] = relationship(back_populates="records")

    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= datetime.now(tz=UTC)

    def to_dict(self) -> VipListRecordType:
        player_name = self.player.names[0].name if self.player.names else None

        return {
            "id": self.id,
            "vip_list_id": self.vip_list_id,
            "player_id": self.player.player_id,
            "steam_id": self.player.steam_id,
            "player_name": player_name,
            "admin_name": self.admin_name,
            "created_at": self.created_at,
            "is_active": self.active,
            "is_expired": self.is_expired(),
            "expires_at": self.expires_at,
            "description": self.description if player_name is None else None,
            "notes": self.notes,
            "partner_approved": self.partner_approved,
            "partner_excluded": self.partner_excluded,
            "partner_present": self.partner_present,
            "partner_deactivated_at": self.partner_deactivated_at,
        }


class AuditLog(Base):
    __tablename__: str = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(nullable=False, index=True)
    creation_time: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), default=lambda: datetime.now(UTC)
    )
    # Not making this unique (even though it should be) to avoid breaking existing CRCONs
    command: Mapped[str] = mapped_column(nullable=False, index=True)
    command_arguments: Mapped[str] = mapped_column()
    command_result: Mapped[str] = mapped_column()

    def to_dict(self) -> AuditLogType:
        return {
            "id": self.id,
            "username": self.username,
            "creation_time": self.creation_time,
            "command": self.command,
            "command_arguments": self.command_arguments,
            "command_result": self.command_result,
        }


class Blacklist(Base):
    __tablename__: str = "blacklist"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    sync: Mapped[BlacklistSyncMethod] = mapped_column(
        Enum(BlacklistSyncMethod), default=BlacklistSyncMethod.KICK_ONLY
    )
    servers: Mapped[int | None]

    records: Mapped[list["BlacklistRecord"]] = relationship(
        back_populates="blacklist", cascade="all, delete"
    )

    def get_server_numbers(self) -> set[int] | None:
        if self.servers is None:
            return None

        return mask_to_server_numbers(self.servers)

    def set_server_numbers(self, server_numbers: Sequence[int] | None):
        if server_numbers is None:
            self.set_all_servers()
        else:
            self.servers = server_numbers_to_mask(*server_numbers)

    def set_all_servers(self):
        self.servers = None

    @overload
    def to_dict(self, with_records: Literal[True]) -> BlacklistWithRecordsType: ...
    @overload
    def to_dict(self, with_records: Literal[False]) -> BlacklistType: ...
    @overload
    def to_dict(self, with_records: bool = False) -> BlacklistType: ...

    def to_dict(self, with_records: bool = False) -> BlacklistType:
        res = {
            "id": self.id,
            "name": self.name,
            "sync": self.sync.value,
            "servers": (
                None if self.servers is None else list(self.get_server_numbers())
            ),
        }
        if with_records:
            res["records"] = [
                record.to_dict(with_blacklist=False) for record in self.records
            ]
        return res


class BlacklistRecord(Base):
    __tablename__: str = "blacklist_record"
    id: Mapped[int] = mapped_column(primary_key=True)
    reason: Mapped[str]
    admin_name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), default=lambda: datetime.now(tz=UTC)
    )
    expires_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))

    player_id_id: Mapped[int] = mapped_column(
        ForeignKey("steam_id_64.id"), nullable=False, index=True
    )
    blacklist_id: Mapped[int] = mapped_column(
        ForeignKey("blacklist.id", ondelete="CASCADE"), nullable=False, index=True
    )

    player: Mapped["PlayerID"] = relationship(back_populates="blacklists")
    blacklist: Mapped["Blacklist"] = relationship(back_populates="records")

    def expires_in(self):
        if not self.expires_at:
            return None
        return self.expires_at - datetime.now(tz=UTC)

    def is_expired(self):
        if not self.expires_at:
            return None
        return self.expires_at <= datetime.now(tz=UTC)

    def get_formatted_reason(self):
        variables = {
            "player_id": self.player.player_id,
            "player_name": self.player.names[0].name if self.player.names else "",
            "banned_at": self.created_at.strftime("%b %d %Y %H:%M"),
            "banned_until": (
                self.expires_at.strftime("%b %d %Y %H:%M")
                if self.expires_at
                else "forever"
            ),
            "expires_at": (
                self.expires_at.strftime("%b %d %Y %H:%M")
                if self.expires_at
                else "never"
            ),
            "duration": (
                humanize_timedelta(self.expires_at - self.created_at)
                if self.expires_at
                else "forever"
            ),
            "expires": humanize_timedelta(self.expires_at).replace("forever", "never"),
            "ban_id": self.id,
            "admin_name": self.admin_name,
            "blacklist_name": self.blacklist.name,
        }
        return self.reason.format_map(SafeStringFormat(**variables))

    # I know this isn't entirely representative but I cba to add 4 different types, 3 is already more than enough
    @overload
    def to_dict(
        self, with_blacklist: Literal[True] = True, with_player: Literal[False] = False
    ) -> BlacklistRecordWithBlacklistType: ...
    @overload
    def to_dict(
        self, with_blacklist: Literal[True] = True, with_player: Literal[True] = False
    ) -> BlacklistRecordWithPlayerType: ...
    @overload
    def to_dict(
        self, with_blacklist: Literal[False] = True, with_player: bool = False
    ) -> BlacklistRecordType: ...

    def to_dict(
        self, with_blacklist: bool = True, with_player: bool = False
    ) -> BlacklistRecordWithBlacklistType:
        res = {
            "id": self.id,
            "player_id": self.player.player_id,
            "reason": self.reason,
            "admin_name": self.admin_name,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "is_active": not self.is_expired(),
        }

        if with_blacklist:
            res["blacklist"] = self.blacklist.to_dict(with_records=False)

        if with_player:
            res["player"] = {
                "id": self.player.id,
                "player_id": self.player.player_id,
                "created": self.player.created,
                "names": [name.to_dict() for name in self.player.names],
                "steaminfo": (
                    self.player.steaminfo.to_dict() if self.player.steaminfo else None
                ),
            }
            res["formatted_reason"] = self.get_formatted_reason()

        return res


def install_unaccent():
    with enter_session() as sess:
        sess.execute(text("CREATE EXTENSION IF NOT EXISTS unaccent;"))


def get_session_maker() -> sessionmaker:
    engine = get_engine()
    sess = sessionmaker()
    sess.configure(bind=engine)
    return sess


@contextmanager
def enter_session() -> Generator[Session, None, None]:
    session_maker = get_session_maker()

    try:
        sess: Session = session_maker()
        yield sess
        # Only commit if there were no exceptions, otherwise rollback
        sess.commit()
    except (ProgrammingError, InvalidRequestError):
        logger.exception("SQL Error")
        sess.rollback()
    finally:
        sess.close()


# TODO: This probably belongs in rcon.types
class LogLineWebHookField(pydantic.BaseModel):
    """A Discord Webhook URL and optional roles to ping for log events and applicable servers

    LOG_LINE_WEBHOOKS in config.yml
    """

    url: str
    mentions: list[str] | None = []
    servers: list[str] = []

    @pydantic.field_validator("mentions")
    def valid_role(cls, values):
        if not values:
            return []

        for role_or_user in values:
            if not re.search(r"<@&\d+>|<@\d+>", role_or_user):
                print(f"Invalid Discord role or user {role_or_user}")
                raise ValueError(f"Invalid Discord role {role_or_user}")

        return values


class MessageTemplate(Base):
    __tablename__ = "message_template"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column()
    content: Mapped[str]
    category: Mapped[MessageTemplateCategory] = mapped_column(
        Enum(MessageTemplateCategory)
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_by: Mapped[str]

    def to_dict(self) -> MessageTemplateType:
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "category": self.category,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "updated_by": self.updated_by,
        }
