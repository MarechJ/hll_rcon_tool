import datetime
import enum
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NotRequired

# # TODO: On Python 3.11.* specifically, Pydantic requires we use typing_extensions.TypedDict
# over typing.TypedDict. Once we bump our Python image we can replace this.
from typing_extensions import TypedDict

if TYPE_CHECKING:
    from rcon.maps import GameMode, Layer, LayerType, Team
    from rcon.weapons import WeaponType


class WindowsStoreIdActionType(str, enum.Enum):
    kick = "KICK"
    temp_ban = "TEMP BAN"
    perma_ban = "PERMA BAN"


# Have to inherit from str to allow for JSON serialization w/ pydantic
class PlayerStatsEnum(str, enum.Enum):
    KILLS = "kills"
    KILLS_STREAK = "kills_streak"
    DEATHS = "deaths"
    DEATHS_WITHOUT_KILL_STREAK = "deaths_without_kill_streak"
    TEAMKILLS = "teamkills"
    TEAMKILLS_STREAK = "teamkills_streak"
    DEATHS_BY_TK = "deaths_by_tk"
    DEATHS_BY_TK_STREAK = "deaths_by_tk_streak"
    NB_VOTE_STARTED = "nb_vote_started"
    NB_VOTED_YES = "nb_voted_yes"
    NB_VOTED_NO = "nb_voted_no"
    LONGEST_LIFE_SECS = "longest_life_secs"
    SHORTEST_LIFE_SECS = "shortest_life_secs"
    KILL_DEATH_RATIO = "kill_death_ratio"
    KILLS_PER_MINUTE = "kills_per_minute"
    DEATHS_PER_MINUTE = "deaths_per_minute"
    TIME_SECONDS = "time_seconds"


STAT_DISPLAY_LOOKUP = {
    PlayerStatsEnum.KILLS: "kills",
    PlayerStatsEnum.TEAMKILLS: "teamkills",
    PlayerStatsEnum.KILL_DEATH_RATIO: "kill_death_ratio",
    PlayerStatsEnum.KILLS_PER_MINUTE: "kills_per_minute",
    PlayerStatsEnum.DEATHS_PER_MINUTE: "deaths_per_minute",
    PlayerStatsEnum.DEATHS: "deaths",
    PlayerStatsEnum.KILLS_STREAK: "kills_streak",
    PlayerStatsEnum.DEATHS_WITHOUT_KILL_STREAK: "deaths_without_kill_streak",
    PlayerStatsEnum.TEAMKILLS_STREAK: "teamkills_streak",
    PlayerStatsEnum.DEATHS_BY_TK: "deaths_by_tk",
    PlayerStatsEnum.LONGEST_LIFE_SECS: "longest_life_secs",
    PlayerStatsEnum.SHORTEST_LIFE_SECS: "shortest_life_secs",
    PlayerStatsEnum.TIME_SECONDS: "time_seconds",
    PlayerStatsEnum.NB_VOTE_STARTED: "nb_vote_started",
}


class MessageVariable(enum.Enum):
    """Globally available message variables"""

    vip_status = "vip_status"
    vip_expiration = "vip_expiration"
    server_name = "server_name"
    server_short_name = "server_short_name"
    discord_invite_url = "discord_invite_url"
    admin_ping_trigger_words = "admin_ping_trigger_words"

    num_online_mods = "num_online_mods"
    num_ingame_mods = "num_ingame_mods"
    next_map = "next_map"
    next_map_id = "next_map_id"
    map_rotation = "map_rotation"

    # Deprecated: Taken over from previous auto-broadcast implementation
    admin_names = "admin_names"
    owner_names = "owner_names"
    senior_names = "senior_names"
    junior_names = "junior_names"
    vip_names = "vip_names"
    random_vip_name = "random_vip_name"
    online_mods = "online_mods"
    ingame_mods = "ingame_mods"

    # vote map
    votenextmap_line = "votenextmap_line"
    votenextmap_noscroll = "votenextmap_noscroll"
    votenextmap_vertical = "votenextmap_vertical"
    votenextmap_by_mod_line = "votenextmap_by_mod_line"
    votenextmap_by_mod_vertical = "votenextmap_by_mod_vertical"
    votenextmap_by_mod_vertical_all = "votenextmap_by_mod_vertical_all"
    votenextmap_by_mod_split = "votenextmap_by_mod_split"
    total_votes = "total_votes"
    winning_maps_short = "winning_maps_short"
    winning_maps_all = "winning_maps_all"
    scrolling_votemap = "scrolling_votemap"

    # game stats
    top_kills_player_name = "top_kills_player_name"
    top_kills_player_score = "top_kills_player_score"
    top_kill_streak_player_name = "top_kill_streak_player_name"
    top_kill_streak_player_score = "top_kill_streak_player_score"

    # TODO: remaining stats
    # top_kill_death_ratio_player_name = ""
    # top_kill_death_ratio_score = ""
    # top_kills_per_min_player_name = ""
    # top_kills_per_min_player_score = ""

    # worst_deaths_player_name = ""
    # worst_deaths_player_score = ""
    # worst_death_streak_player_name = ""
    # worst_death_streak_player_score = ""
    # worst kdr
    # worst_deaths_per_min_player_name = ""
    # worst_deaths_per_min_player_score = ""

    # top_combat_eff_player_name = "best_attack_player_name"
    # top_combat_eff_player_score = "best_attack_player_score"
    # top_attack_player_name = "best_attack_player_name"
    # top_attack_player_score = "best_attack_player_score"
    # top_defense_player_name = "best_defense_player_name"
    # top_defense_player_score = "best_defense_player_score"
    # top_support_player_name = "best_support_player_name"
    # top_support_player_score = "best_support_player_score"


class MessageVariableContext(enum.Enum):
    """Available message variables if context passed"""

    player_name = "player_name"
    player_id = "player_id"

    # MostRecentEvents
    last_victim_player_id = "last_victim_player_id"
    last_victim_name = "last_victim_name"
    last_nemesis_player_id = "last_nemesis_player_id"
    last_nemesis_name = "last_nemesis_name"
    last_victim_weapon = "last_victim_weapon"
    last_nemesis_weapon = "last_nemesis_weapon"
    last_tk_victim_player_id = "last_tk_victim_player_id"
    last_tk_victim_name = "last_tk_victim_name"
    last_tk_victim_weapon = "last_tk_victim_weapon"
    last_tk_nemesis_player_id = "last_tk_nemesis_player_id"
    last_tk_nemesis_name = "last_tk_nemesis_name"
    last_tk_nemesis_weapon = "last_tk_nemesis_weapon"

    # TODO: automod stuff, etc.


@dataclass
class MostRecentEvents:
    player_name: str | None = None
    last_victim_name: str | None = None
    last_victim_player_id: str | None = None
    last_nemesis_name: str | None = None
    last_nemesis_player_id: str | None = None
    last_victim_weapon: str | None = None
    last_nemesis_weapon: str | None = None
    last_tk_victim_name: str | None = None
    last_tk_victim_player_id: str | None = None
    last_tk_victim_weapon: str | None = None
    last_tk_nemesis_name: str | None = None
    last_tk_nemesis_player_id: str | None = None
    last_tk_nemesis_weapon: str | None = None


class GameEnum(enum.StrEnum):
    HLL_WW2 = "hll"
    HLL_VIETNAM = "hllv"

    def to_int(self) -> "GameIntEnum":
        return GameIntEnum[self.name]

    @classmethod
    def from_int(cls, value: int) -> "GameEnum":
        # Look the member up by NAME, mirroring to_int(). Calling cls() would
        # look it up by VALUE ("hll" / "hllv") and so always raise on a name.
        return cls[GameIntEnum(value).name]


class GameIntEnum(enum.IntEnum):
    HLL_WW2 = 1
    HLL_VIETNAM = 2


@dataclass
class ServerInfo:
    host: str | None = None
    port: int | None = None
    password: str | None = None
    game: GameEnum | None = None
    number: int | None = None

    def __post_init__(self) -> None:
        if self.game is None or not self.game:
            self.game = GameEnum.HLL_WW2
        elif isinstance(self.game, str):
            try:
                self.game = GameEnum(self.game)
            except ValueError as e:
                raise ValueError(
                    f"HLL_GAME must be one of the following values: {', '.join(game.value for game in GameEnum)}"
                ) from e

        if isinstance(self.port, str):
            try:
                self.port = int(self.port)
            except ValueError as e:
                raise ValueError("HLL_PORT must be an integer") from e
        elif self.port is not None and not isinstance(self.port, int):
            raise TypeError("ServerInfo.port must be an int or None")

        if self.number is None:
            return
        if isinstance(self.number, str):
            try:
                self.number = int(self.number)
            except ValueError as e:
                raise ValueError("SERVER_NUMBER must be an integer") from e
        elif not isinstance(self.number, int):
            raise TypeError("ServerInfo.number must be an int or None")

    @classmethod
    def from_env(cls) -> "ServerInfo":
        return cls(
            host=os.getenv("HLL_HOST"),
            port=os.getenv("HLL_PORT"),
            password=os.getenv("HLL_PASSWORD"),
            game=os.getenv("HLL_GAME"),
            number=os.getenv("SERVER_NUMBER"),
        )


# Have to inherit from str to allow for JSON serialization w/ pydantic
class Roles(str, enum.Enum):
    commander = "armycommander"
    squad_lead = "officer"
    rifleman = "rifleman"
    engineer = "engineer"
    medic = "medic"
    anti_tank = "antitank"
    automatic_rifleman = "automaticrifleman"
    assault = "assault"
    machine_gunner = "heavymachinegunner"
    support = "support"
    spotter = "spotter"
    sniper = "sniper"
    tank_commander = "tankcommander"
    crewman = "crewman"
    artillery_observer = "artilleryobserver"
    operator = "operator"
    gunner = "gunner"


class InvalidRoleError(ValueError):
    def __init__(self, role: str) -> None:
        super().__init__()
        self.role = role

    def __str__(self) -> str:
        return self.__repr__()

    def __repr__(self) -> str:
        return f"{self.role} must be one of ({', '.join(r for r in Roles)})"

    def asdict(self):
        return {
            "type": InvalidRoleError.__name__,
            "role": self.role,
            "allowed_roles": [r for r in Roles],
        }


ROLES_TO_LABELS = {
    Roles.commander: "Commander",
    Roles.squad_lead: "Squad Lead",
    Roles.rifleman: "Rifleman",
    Roles.engineer: "Engineer",
    Roles.medic: "Medic",
    Roles.anti_tank: "Anti-Tank",
    Roles.automatic_rifleman: "Automatic Rifleman",
    Roles.assault: "Assault",
    Roles.machine_gunner: "Machinegunner",
    Roles.support: "Support",
    Roles.spotter: "Spotter",
    Roles.sniper: "Sniper",
    Roles.tank_commander: "Tank Commander",
    Roles.crewman: "Crewman",
    Roles.artillery_observer: "Artillery Observer",
    Roles.operator: "Operator",
    Roles.gunner: "Gunner",
}


class AdminType(TypedDict):
    player_id: str
    name: str
    role: str


class StatusType(TypedDict):
    name: str
    map: "LayerType"
    current_players: int
    max_players: int
    short_name: str
    server_number: int


class VipIdType(TypedDict):
    player_id: str
    name: str
    player_name: NotRequired[str | None]
    vip_expiration: datetime.datetime | None
    vip_managed: NotRequired[bool]


class GameServerBanType(TypedDict):
    type: str
    name: str | None
    player_id: str | None
    timestamp: datetime.datetime | None
    ban_time: str | None
    reason: str | None
    by: str | None
    raw: str


class SteamPlayerSummaryType(TypedDict):
    """Result of steam API ISteamUser.GetPlayerSummaries"""

    avatar: str
    avatarfull: str
    avatarhash: str
    avatarmedium: str
    # 1 - not visible 3 - visibile
    communityvisibilitystate: Literal[1, 3]
    lastlogoff: int
    loccityid: int
    loccountrycode: str
    locstatecode: str
    personaname: str
    personastate: int
    personastateflags: int
    primaryclanid: str
    profilestate: int
    profileurl: str
    realname: str
    steamid: str
    timecreated: int


class SteamBansType(TypedDict):
    """Result of steam API ISteamUser.GetPlayerBans"""

    SteamId: str
    CommunityBanned: bool
    VACBanned: bool
    NumberOfVACBans: int
    DaysSinceLastBan: int
    NumberOfGameBans: int
    EconomyBan: str


class SteamInfoType(TypedDict):
    """Dictionary version of SteamInfo model"""

    id: int
    created: datetime.datetime
    updated: datetime.datetime
    profile: SteamPlayerSummaryType | None
    country: str | None
    bans: SteamBansType | None
    has_bans: bool


class PlayerNameType(TypedDict):
    id: int
    name: str
    player_id: str
    created: datetime.datetime
    last_seen: datetime.datetime


class PlayerSessionType(TypedDict):
    id: int
    player_id: str
    start: datetime.datetime | None
    end: datetime.datetime | None
    created: datetime.datetime


class BasicPlayerProfileType(TypedDict):
    id: int
    player_id: str
    steam_id: (
        str | None
    )  # Note: If player_id is the Steam ID, then steam_id might be None.
    created: datetime.datetime
    names: list[PlayerNameType]
    steaminfo: SteamInfoType | None


class BlacklistSyncMethod(str, enum.Enum):
    """Enumeration of all available methods when it comes to enforcing
    blacklists. Each method has its pros and cons."""

    KICK_ONLY = "kick_only"
    """Kick only: Kick a player as soon as they connect. This means the ban
    reason is always visible and variables remain up-to-date. However, the
    player must wait in queue before being told they are banned."""

    BAN_ON_CONNECT = "ban_on_connect"
    """Ban on connect: Ban a player as soon as they connect. This is a balance
    between the other two options and guarantees the player sees the ban reason
    (exactly) once."""

    BAN_IMMEDIATELY = "ban_immediately"
    """Ban immediately: Immediately ban the player from the server. Unless they
    are online at the time of the ban, they will never be able to actually see
    the reason they were banned."""


class BlacklistType(TypedDict):
    id: int
    name: str
    sync: BlacklistSyncMethod
    servers: list[int] | None


class BlacklistRecordType(TypedDict):
    id: int
    player_id: str
    reason: str
    admin_name: str
    created_at: datetime.datetime
    expires_at: datetime.datetime | None
    is_active: bool


class BlacklistWithRecordsType(BlacklistType):
    records: list[BlacklistRecordType]


class BlacklistRecordWithBlacklistType(BlacklistRecordType):
    blacklist: BlacklistType


class BlacklistRecordWithPlayerType(BlacklistRecordWithBlacklistType):
    player: BasicPlayerProfileType
    formatted_reason: str


class PlayerActionType(TypedDict):
    action_type: str
    reason: str | None
    by: str | None
    time: datetime.datetime


class DBLogLineType(TypedDict):
    id: int
    version: int
    creation_time: datetime.datetime
    event_time: datetime.datetime
    type: str | None
    player1_name: str | None
    player1_id: str | None
    player2_name: str | None
    player2_id: str | None
    raw: str
    content: str
    server: str
    weapon: str | None


class Player(TypedDict):
    id: str
    name: str


class PlayerTeamConfidence(enum.Enum):
    STRONG = "strong"
    MIXED = "mixed"


class PlayerTeamAssociation(TypedDict):
    # Indicates the side the player played for
    side: "Team"
    # Confidence that the value in team is actually correct, based on the impact the player had
    # by comparing kills and deaths from the teams the player played for in the round.
    confidence: PlayerTeamConfidence
    # The ratio of kills and deaths the player accumulated in the team indicated by the association.
    ratio: float


class UnitHistoryEntry(TypedDict):
    ts: int  # timestamp in seconds
    team: int  # team int value
    squad: int  # squad int value
    role: int  # role int value


class KillInfo(TypedDict):
    action: Literal["KILL", "DEATH"]
    player_id: str
    player_name: str
    ts: int
    weapon: str


PlayerEncounters = list[KillInfo]


class PlayerStatsType(TypedDict, total=False):
    id: int
    player_id: str
    map_id: int
    player: str | None
    platform: str | None
    steaminfo: SteamInfoType | None
    kills: int | None
    kills_streak: int | None
    kills_by_type: dict["WeaponType", int] | None
    deaths_by_type: dict["WeaponType", int] | None
    deaths: int | None
    deaths_without_kill_streak: int | None
    teamkills: int | None
    teamkills_streak: int | None
    deaths_by_tk: int | None
    deaths_by_tk_streak: int | None
    nb_vote_started: int | None
    nb_voted_yes: int | None
    nb_voted_no: int | None
    time_seconds: int | None
    last_spawn: datetime.datetime | None
    kills_per_minute: float | None
    deaths_per_minute: float | None
    kill_death_ratio: float | None
    longest_life_secs: int | None
    shortest_life_secs: int | None
    combat: int | None
    offense: int | None
    defense: int | None
    support: int | None
    most_killed: dict | None
    death_by: dict | None
    weapons: dict | None
    death_by_weapons: dict | None
    team: PlayerTeamAssociation | None
    units: list[UnitHistoryEntry] | None
    level: int | None
    vehicles_destroyed: int | None
    vehicle_kills: int | None
    kills_and_assists: int | None
    deaths_and_redeploys: int | None
    names: list[str] | None
    status: Literal["online", "offline", "idle"] | None
    encounters: PlayerEncounters | None


class PlayerStat(TypedDict):
    combat: int
    p_combat: int
    offense: int
    p_offense: int
    defense: int
    p_defense: int
    support: int
    p_support: int
    vehicle_kills: int
    p_vehicle_kills: int
    vehicles_destroyed: int
    p_vehicles_destroyed: int
    level: int
    p_kills_and_assists: int
    kills_and_assists: int
    p_deaths_and_redeploys: int
    deaths_and_redeploys: int
    units: list[UnitHistoryEntry] | None
    p_unit: UnitHistoryEntry
    p_coord: "WorldPositionType"
    has_spawned: bool
    names: list[str]
    status: Literal["offline", "online", "idle"]


class CachedLiveGameStats(TypedDict):
    snapshot_timestamp: datetime.datetime
    stats: list[PlayerStatsType]
    refresh_interval_sec: int


class GameLayout(TypedDict):
    requested: Sequence[str | int | None]
    set: list[str | int]


class MapScore(TypedDict):
    ts: int
    allied_score: int
    axis_score: int


class MapResult(TypedDict):
    axis: int
    allied: int


class MapMorale(TypedDict):
    ts: int
    allied_morale: int
    axis_morale: int


class MapInfoWithoutPlayerStats(TypedDict):
    _schema_version: NotRequired[int]
    name: str
    start: int | None
    end: int | None
    guessed: bool
    game_layout: GameLayout
    cap_flips: list[MapScore]
    morale_history: list[MapMorale]
    initial_morale: int | None
    match_time: int


class MapInfo(MapInfoWithoutPlayerStats):
    player_stats: dict[str, PlayerStat]


class MapInfoISODates(TypedDict):
    name: str
    start: str | None
    end: str | None
    guessed: bool
    player_stats: dict[str, PlayerStat]


class MapsType(TypedDict):
    id: int
    creation_time: datetime.datetime
    start: datetime.datetime
    end: datetime.datetime | None
    server_number: int | None
    map_name: str
    result: MapResult | None
    game_layout: GameLayout
    player_stats: list[PlayerStatsType]
    cap_flips: list[MapScore]
    morale_history: list[MapMorale]
    initial_morale: int | None
    match_time: int


class PlayerCommentType(TypedDict):
    id: int
    player_id: str
    creation_time: datetime.datetime
    by: str | None
    content: str


class PlayerAtCountType(TypedDict):
    player_id: str
    name: str
    vip: bool | None


class ServerCountType(TypedDict):
    server_number: int | None
    minute: datetime.datetime
    count: int
    players: list[PlayerAtCountType]
    map: str
    vip_count: int


class AdminUserType(TypedDict):
    username: str
    player_id: str


class AuditLogType(TypedDict):
    id: int
    username: str
    creation_time: datetime.datetime
    command: str
    command_arguments: str | None
    command_result: str | None


class PlayerActionState(enum.Enum):
    KICK = 0
    PUNISH = 1
    TEMPBAN = 2
    PERMABAN = 3
    MESSAGE = 4


class PenaltyCountType(TypedDict):
    KICK: int
    PUNISH: int
    TEMPBAN: int
    PERMABAN: int


class PlayerFlagType(TypedDict):
    id: int
    flag: str
    comment: str | None
    modified: datetime.datetime
    managed_by_vip_list: bool


class PlayerOptinsType(TypedDict):
    id: int
    optin_name: str
    optin_value: str | None
    modified: datetime.datetime


class WatchListType(TypedDict):
    id: int
    modified: datetime.datetime
    player_id: str
    is_watched: bool
    reason: str
    by: str
    count: int


# TODO: Remove? Not used anywhere
class UserConfigType(TypedDict):
    key: str
    value: str


class PlayerVIPType(TypedDict):
    server_number: int
    expiration: datetime.datetime | None


class VipListSyncMethod(str, enum.Enum):
    IGNORE_UNKNOWN = "ignore_unknown"
    REMOVE_UNKNOWN = "remove_unknown"


class VipListType(TypedDict):
    id: int
    name: str
    sync: VipListSyncMethod
    expired_retention_days: int | None
    default_expiration_seconds: int | None
    flags: list[str]
    servers: list[int] | None
    is_imported: bool
    has_active_shares: bool


class VipListRecordType(TypedDict):
    id: int
    vip_list_id: int
    player_id: str
    steam_id: str | None
    player_name: str | None
    admin_name: str
    created_at: datetime.datetime
    is_active: bool
    is_expired: bool
    expires_at: datetime.datetime | None
    description: str | None
    notes: str | None
    partner_approved: bool
    partner_excluded: bool
    partner_present: bool
    partner_deactivated_at: datetime.datetime | None


class VipListPendingRecordType(TypedDict):
    id: int
    vip_list_id: int
    player_id: str
    steam_id: str
    player_name: None
    admin_name: str
    created_at: datetime.datetime
    is_active: bool
    is_expired: bool
    expires_at: datetime.datetime | None
    description: str | None
    notes: str | None
    partner_approved: bool
    partner_excluded: bool
    partner_present: bool
    partner_deactivated_at: None
    record_type: str
    resolution_status: str
    resolution_error: str | None


class PlayerSoldierType(TypedDict):
    eos_id: str | None
    name: str | None
    level: int
    platform: str | None
    clan_tag: str | None
    updated: datetime.datetime


class PlayerAccountType(TypedDict):
    name: str | None
    discord_id: str | None
    is_member: bool
    country: str | None
    lang: str
    updated: datetime.datetime


class PlayerProfileType(BasicPlayerProfileType):
    sessions: list[PlayerSessionType]
    sessions_count: int
    total_playtime_seconds: int
    current_playtime_seconds: int
    received_actions: list[PlayerActionType]
    penalty_count: PenaltyCountType
    blacklists: list[BlacklistRecordWithBlacklistType]
    is_blacklisted: bool
    flags: list[PlayerFlagType]
    watchlist: WatchListType | None
    is_watched: bool
    vips: list[PlayerVIPType] | None
    is_vip: bool
    soldier: PlayerSoldierType
    account: PlayerAccountType


class PlayerProfileTypeEnriched(PlayerProfileType):
    bans: list[GameServerBanType]
    comments: list[PlayerCommentType]


class GetDetailedPlayer(TypedDict):
    name: str
    player_id: str
    profile: PlayerProfileType | None
    is_vip: bool
    unit_id: int | None
    unit_name: str | None
    loadout: str | None
    team: str | None
    faction: str | None
    role: str | None
    kills: int
    deaths: int
    team_kills: int
    vehicle_kills: int
    vehicles_destroyed: int
    combat: int
    offense: int
    defense: int
    support: int
    level: int
    platform: str
    eos_id: str
    steam_id: str | None
    world_position: "WorldPositionType"
    clan_tag: str
    map_playtime_seconds: int


class GetDetailedPlayers(TypedDict):
    players: dict[str, GetDetailedPlayer]
    fail_count: int


class GetPlayersType(TypedDict):
    name: str
    player_id: str
    platform: NotRequired[str | None]
    country: str | None
    steam_bans: SteamBansType | None
    is_vip: bool
    profile: PlayerProfileType | None


class StructuredLogLineType(TypedDict):
    action: str
    player_name_1: str | None
    player_id_1: str | None
    player_name_2: str | None
    player_id_2: str | None
    weapon: str | None
    message: str
    sub_content: str | None


class StructuredLogLineWithMetaData(TypedDict):
    version: int
    timestamp_ms: int
    event_time: datetime.datetime
    relative_time_ms: float | None
    raw: str
    line_without_time: str | None
    action: str
    player_name_1: str | None
    player_id_1: str | None
    player_name_2: str | None
    player_id_2: str | None
    weapon: str | None
    message: str
    sub_content: str | None


class ParsedLogsType(TypedDict):
    actions: list[str]
    players: list[str]
    logs: list[StructuredLogLineWithMetaData]


class GameStateType(TypedDict):
    """TypedDict for Rcon.get_gamestate"""

    num_allied_players: int
    num_axis_players: int
    allied_score: int
    axis_score: int
    allied_faction: int
    axis_faction: int
    allied_faction_id: int
    axis_faction_id: int
    allied_morale: int
    axis_morale: int
    initial_morale: int
    raw_time_remaining: str
    time_remaining: datetime.timedelta
    current_map: "LayerType"
    next_map: "LayerType"
    game_mode: "GameMode"
    queue_count: int
    max_queue_count: int
    vip_queue_count: int
    max_vip_queue_count: int
    match_time: int
    server_name: str


class VACGameBansConfigType(TypedDict):
    ban_on_vac_history_days: int
    max_game_ban_threshold: int
    ban_on_vac_history_reason: str
    whitelist_flags: list[str]


class VipId(TypedDict):
    player_id: str
    name: str


class VoteMapVote(TypedDict):
    player_id: str
    player_name: str
    map_id: str
    vote_count: int


class VoteMapVoter(TypedDict):
    player_id: str
    player_name: str
    count: int


class VoteMapMapResult(TypedDict):
    map: "Layer"
    voters: list[VoteMapVoter]
    votes_count: int


class VoteMapPlayerChoice(TypedDict):
    player_name: str
    player_id: str


class VoteMapStatus(TypedDict):
    enabled: bool
    paused: bool
    results: list[VoteMapMapResult]
    next_map: str | None
    last_reminder: datetime.datetime | None
    player_choice: VoteMapPlayerChoice | None


class VoteMapHistoryResult(TypedDict):
    map_id: str
    votes_count: int


class VoteMapHistory(TypedDict):
    ts: int
    map_id: str
    results: list[VoteMapHistoryResult]


# Have to inherit from str to allow for JSON serialization w/ pydantic
class AllLogTypes(str, enum.Enum):
    """Both native (from the game server) and synthetic (created by CRCON) log types"""

    admin = "ADMIN"
    admin_anti_cheat = "ADMIN ANTI-CHEAT"
    admin_banned = "ADMIN BANNED"
    admin_idle = "ADMIN IDLE"
    admin_kicked = "ADMIN KICKED"
    admin_misc = "ADMIN MISC"
    admin_perma_banned = "ADMIN PERMA BANNED"
    allies_chat = "CHAT[Allies]"
    allies_team_chat = "CHAT[Allies][Team]"
    allies_unit_chat = "CHAT[Allies][Unit]"
    axis_chat = "CHAT[Axis]"
    axis_team_chat = "CHAT[Axis][Team]"
    axis_unit_chat = "CHAT[Axis][Unit]"
    camera = "CAMERA"
    chat = "CHAT"
    connected = "CONNECTED"
    disconnected = "DISCONNECTED"
    kill = "KILL"
    match = "MATCH"
    match_end = "MATCH ENDED"
    match_start = "MATCH START"
    team_kill = "TEAM KILL"
    team_switch = "TEAMSWITCH"
    # Automatic kicks for team kills
    tk = "TK"
    tk_auto = "TK AUTO"
    tk_auto_banned = "TK AUTO BANNED"
    tk_auto_kicked = "TK AUTO KICKED"
    # Vote kicks
    vote = "VOTE"
    vote_completed = "VOTE COMPLETED"
    vote_expired = "VOTE EXPIRED"
    vote_passed = "VOTE PASSED"
    vote_started = "VOTE STARTED"


class InvalidLogTypeError(ValueError):
    def __init__(self, log_type: str) -> None:
        super().__init__()
        self.log_type = log_type

    def __str__(self) -> str:
        return self.__repr__()

    def __repr__(self) -> str:
        return f"{self.log_type} must be one of ({', '.join(r for r in AllLogTypes)})"

    def asdict(self):
        return {
            "type": InvalidLogTypeError.__name__,
            "log_type": self.log_type,
            "allowed_log_types": [log for log in AllLogTypes],
        }


class PublicInfoMapType(TypedDict):
    map: "LayerType"
    start: float | None


class PublicInfoPlayerType(TypedDict):
    allied: int
    axis: int


class PublicInfoScoreType(TypedDict):
    allied: int
    axis: int


class PublicInfoNameType(TypedDict):
    name: str
    short_name: str
    public_stats_port: int | None
    public_stats_port_https: int | None


class ServerConfigType(TypedDict):
    build_number: str
    build_revision: str
    password_protected: bool
    server_name: str
    supported_platforms: list[str]


class PublicConfig(ServerConfigType):
    game: str


class PublicInfoType(TypedDict):
    """TypedDict for rcon.views.get_public_info"""

    current_map: PublicInfoMapType
    next_map: PublicInfoMapType
    player_count: int
    max_player_count: int
    player_count_by_team: PublicInfoPlayerType
    score: PublicInfoScoreType
    allied_morale: int
    axis_morale: int
    initial_morale: int
    morale_history: list[MapMorale]
    time_remaining: float
    vote_status: VoteMapStatus
    name: PublicInfoNameType
    config: PublicConfig
    cap_flips: list[MapScore]
    match_time: int


class SlotsType(TypedDict):
    current_players: int
    max_players: int


class DjangoPermission(TypedDict):
    permission: str
    description: str


class DjangoGroup(TypedDict):
    name: str


class DjangoUserPermissions(TypedDict):
    permissions: list[DjangoPermission]
    groups: list[DjangoGroup]
    is_superuser: bool
    username: str
    player_id: str


class GameLayoutRandomConstraints(enum.IntFlag):
    ALWAYS_ADJACENT = enum.auto()
    ALWAYS_DIAGONAL = enum.auto()


class MessageTemplateCategory(enum.StrEnum):
    AUTO_SETTINGS = "AUTO_SETTINGS"
    BROADCAST = "BROADCAST"
    MESSAGE = "MESSAGE"
    REASON = "REASON"
    WELCOME = "WELCOME"


class MessageTemplateType(TypedDict):
    id: int
    title: str
    content: str
    category: MessageTemplateCategory
    created_at: datetime.datetime
    updated_at: datetime.datetime
    updated_by: str


class AllMessageTemplateTypes(TypedDict):
    AUTO_SETTINGS: list[MessageTemplateType]
    BROADCAST: list[MessageTemplateType]
    MESSAGE: list[MessageTemplateType]
    REASON: list[MessageTemplateType]
    WELCOME: list[MessageTemplateType]


class MapSequenceResponse(TypedDict):
    maps: list[str]
    current_index: int


class GetMapSequence(TypedDict):
    maps: list["Layer"]
    current_index: int


class MapRotationResponse(TypedDict):
    maps: list[str]
    current_index: int


class GetMapRotation(TypedDict):
    maps: list["Layer"]
    current_index: int
    next_index: int


class ScoreDataType(TypedDict):
    cOMBAT: int
    offense: int
    defense: int
    support: int


class StatsDataType(TypedDict):
    teamKills: int
    vehicleKills: int
    vehiclesDestroyed: int
    infantryKills: int
    deaths: int


class WorldPositionType(TypedDict):
    x: float
    y: float
    z: float


class PlayerInfoType(TypedDict):
    iD: str
    team: int
    role: int
    level: int
    loadout: str
    name: str
    platoon: str
    platoonIndex: int
    scoreData: ScoreDataType
    stats: StatsDataType
    platform: str
    clanTag: str
    eosId: NotRequired[str]
    steamId: NotRequired[str | None]
    worldPosition: WorldPositionType
