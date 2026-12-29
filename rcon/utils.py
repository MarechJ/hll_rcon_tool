import inspect
import logging
import os
import secrets
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime, timedelta
from itertools import islice
from typing import (
    Any,
    TypeVar,
    cast,
    overload,
)

import hllrcon
import orjson
import redis
import redis.exceptions

from rcon.cache_utils import get_redis_pool
from rcon.game.base import GameProfile
from rcon.game.registry import game_switch
from rcon.maps import (
    UNKNOWN_MAP_NAME,
    Layer,
    Team,
    parse_map_string,
    parse_map_string_attacker,
)
from rcon.models import GameLayout
from rcon.types import (
    GameEnum,
    GetDetailedPlayer,
    MapInfo,
    MapInfoWithoutPlayerStats,
    PlayerInfoType,
    PlayerStat,
    PlayerStatsType,
    StructuredLogLineWithMetaData,
)

logger = logging.getLogger("rcon")

PLAYER_ID = "player_id"
NAME = "name"
ROLE = "role"


class DefaultStringFormat(dict):
    """Base class for str.format usage to not crash with invalid keys"""

    def __missing__(self, key):
        logger.error("Invalid key=%s used in string format")
        return key


INDEFINITE_VIP_DATE = datetime(
    year=3000,
    month=1,
    day=1,
    tzinfo=UTC,
)


ALL_ROLES = (
    "armycommander",
    "officer",
    "rifleman",
    "assault",
    "automaticrifleman",
    "medic",
    "support",
    "heavymachinegunner",
    "antitank",
    "engineer",
    "tankcommander",
    "crewman",
    "spotter",
    "sniper",
    "artilleryobserver",
    "operator",
    "gunner",
)

ALL_ROLES_KEY_INDEX_MAP = {v: i for i, v in enumerate(ALL_ROLES)}


T = TypeVar("T")

# Represents a redis stream ID, these are by default
# the unix timestamp of when the element was added
# with a 0 indexed sequence number when there are
# multiple entries at the same timestamp
# ex: "1526919030474-0"
StreamID = str | None

REDIS_STREAM_OUT_OF_ORDER = (
    "The ID specified in XADD is equal or smaller than the target stream top item"
)
REDIS_STREAM_INVALID_ID = "Invalid stream ID specified as stream command argument"


class StreamOlderElement(Exception):
    """Raised when trying to add an element older than the newest element"""


class StreamInvalidID(Exception):
    """Raised when a stream does not contain the requested element"""


class StreamNoElements(Exception):
    """Raised when a stream query returns no elements"""


class Stream[T]:
    def __init__(
        self, key, serializer=orjson.dumps, deserializer=orjson.loads, maxlen=10_000
    ) -> None:
        self.red = redis.StrictRedis(connection_pool=get_redis_pool())
        self.key = key
        self.serializer = serializer
        self.deserializer = deserializer
        self.maxlen = maxlen

    def _to_compatible_object(self, obj: dict[Any, Any]) -> T:
        return {self.serializer(k): self.serializer(v) for k, v in obj.items()}

    def _from_compatible_object(self, raw_obj: dict[bytes, bytes]):
        return {self.deserializer(k): self.deserializer(v) for k, v in raw_obj.items()}

    def __len__(self) -> int:
        return self.red.xlen(self.key)  # type: ignore

    def __getitem__(self, key: StreamID) -> tuple[StreamID, T]:
        id_: bytes
        obj: dict[bytes, bytes]
        try:
            id_, obj = next(self.range(min_id=key, max_id=key))
            return (id_.decode(), self._to_compatible_object(obj))
        except IndexError:
            raise KeyError(key)

    def add(
        self,
        obj: dict[Any, Any],
        custom_id: str | None = None,
        approximate_size=True,
        make_non_existent_stream=True,
        min_id_to_retain: StreamID | None = None,
        limit: int | None = None,
    ) -> StreamID:
        """Serialize and add the given object returning its redis stream ID"""
        custom_id = custom_id or "*"

        # Redis can only store key/value pairs that are
        # bytes | memoryview | str | int | float
        # so we serialize keys and values when adding
        # and deserialize when returning
        compatible_dict = self._to_compatible_object(obj)

        try:
            added_id: StreamID = self.red.xadd(
                name=self.key,
                fields=compatible_dict,
                id=custom_id,
                maxlen=self.maxlen,
                approximate=approximate_size,
                nomkstream=not make_non_existent_stream,
                minid=min_id_to_retain,
                limit=limit,
            )
            return added_id.decode()
        except redis.exceptions.ResponseError as e:
            if e.args[0] == REDIS_STREAM_OUT_OF_ORDER:
                raise StreamOlderElement
            else:
                raise

    def delete(self, *ids) -> int:
        """Delete ids from the stream returning the number deleted"""
        return self.red.xdel(self.key, *ids)

    def read(
        self,
        last_id: str | None = None,
        count: int | None = None,
        block_ms: int | None = None,
    ):
        if last_id is None:
            last_id = "$"

        try:
            response = self.red.xread(
                streams={self.key: last_id}, count=count, block=block_ms
            )
        except redis.exceptions.ResponseError:
            raise StreamInvalidID(REDIS_STREAM_INVALID_ID)

        body: dict[bytes, bytes]
        if response:
            body = response[0][1]
            return [
                (id_.decode(), self._from_compatible_object(obj)) for id_, obj in body
            ]
        else:
            raise StreamNoElements

    def range(
        self, min_id="-", max_id="+", count: int | None = None, exclusive_start=False
    ):
        if exclusive_start:
            min_id = "(" + min_id

        response: Iterable[tuple[bytes, dict[bytes, bytes]]] = self.red.xrange(
            self.key, min=min_id, max=max_id, count=count
        )
        id_: bytes
        body: dict[bytes, bytes]
        if response:
            for id_, body in response:
                yield id_.decode(), self._from_compatible_object(body)

    def rev_range(
        self, max_id="+", min_id="-", count: int | None = None, exclusive_start=False
    ):
        if exclusive_start:
            max_id = "(" + max_id

        response: Iterable[tuple[bytes, dict[bytes, bytes]]] = self.red.xrevrange(
            self.key, max=max_id, min=min_id, count=count
        )

        id_: bytes
        body: dict[bytes, bytes]
        if response:
            for id_, body in response:
                yield id_.decode(), self._from_compatible_object(body)

    def info(self, full: bool = False):
        response = self.red.xinfo_stream(self.key, full=full)
        return response

    def head(self) -> tuple[StreamID, T] | None:
        try:
            id_, obj = next(iter(self.range(count=1)))
            return id_, obj
        except IndexError:
            return None

    def tail(self) -> tuple[StreamID, T] | None:
        try:
            id_, obj = next(iter(self.rev_range(count=1)))
            return id_, obj
        except IndexError:
            return None


class FixedLenList[T]:
    def __init__(
        self,
        key: str,
        max_len: int = 100,
        serializer: Callable[[T], bytes | str] = orjson.dumps,
        deserializer: Callable[[bytes | str], T] = orjson.loads,
    ) -> None:
        self.red = redis.StrictRedis(connection_pool=get_redis_pool())
        self.max_len = max_len
        self.serializer = serializer
        self.deserializer = deserializer
        self.key = key

    def add(self, obj: T) -> None:
        """Push to the left and trim to max_len."""
        self.red.lpush(self.key, self.serializer(obj))
        self.red.ltrim(self.key, 0, self.max_len - 1)

    def remove(self, obj: T) -> None:
        """Remove all occurrences of obj."""
        self.red.lrem(self.key, 0, self.serializer(obj))

    def update(self, index: int, obj: T) -> None:
        """Replace the element at index."""
        self.red.lset(self.key, index, self.serializer(obj))

    def lpush(self, obj: T) -> None:
        """Push to the left (no trimming)."""
        self.red.lpush(self.key, self.serializer(obj))

    def lpop(self) -> T | None:
        """Pop from the left. Returns None if empty."""
        val = self.red.lpop(self.key)
        if val is None:
            return None
        return self.deserializer(val)

    @overload
    def __getitem__(self, index: int) -> T: ...

    @overload
    def __getitem__(self, index: slice) -> list[T]: ...

    def __getitem__(self, index: slice | int) -> T | list[T]:
        if isinstance(index, slice):
            if index.step is not None:
                raise ValueError("Step is not supported")
            start = index.start or 0
            end = index.stop if index.stop is not None else -1
            return [self.deserializer(o) for o in self.red.lrange(self.key, start, end)]

        val = self.red.lindex(self.key, index)
        if val is None:
            raise IndexError("Index out of bound")
        return self.deserializer(val)

    def __setitem__(self, index: int, obj: T) -> None:
        self.update(index, obj)

    def __delitem__(self, index: int) -> None:
        val = self.red.lindex(self.key, index)
        if val is None:
            raise IndexError("Index out of bound")
        self.red.lrem(self.key, 1, val)

    def __iter__(self) -> Iterator[T]:
        for o in self.red.lrange(self.key, 0, -1):
            yield self.deserializer(o)

    def __len__(self) -> int:
        return self.red.llen(self.key)

    def __contains__(self, obj: T) -> bool:
        # Note: this is O(N) – fine for modest max_len
        return self.serializer(obj) in self.red.lrange(self.key, 0, -1)

    def clear(self) -> None:
        self.red.delete(self.key)


def logs_deserializer(data: bytes | str) -> StructuredLogLineWithMetaData:
    """
    A custom deserializer that ensures conversion of datetime strings
    to datetime.datetime objects
    """
    obj = orjson.loads(data)

    if "event_time" in obj:
        if isinstance(obj["event_time"], (int, float)):
            obj["event_time"] = datetime.fromtimestamp(obj["event_time"], tz=UTC)
        elif isinstance(obj["event_time"], str):
            event_time = datetime.fromisoformat(obj["event_time"])
            obj["event_time"] = (
                event_time.replace(tzinfo=UTC)
                if event_time.tzinfo is None
                else event_time
            )

    return obj


class LogsHistory(FixedLenList[StructuredLogLineWithMetaData]):
    def __init__(self, key: str = "logs_history", max_len: int = 100_000):
        super().__init__(key, max_len, deserializer=logs_deserializer)


class MapsHistory(FixedLenList[MapInfo]):
    def __init__(self, key="maps_history", max_len=500):
        super().__init__(key, max_len)

    def get_safe_history(self) -> list[MapInfoWithoutPlayerStats]:
        """Exclude player_stats from the dataset. Used for public endpoints"""
        return [
            cast(
                MapInfoWithoutPlayerStats,
                {key: value for key, value in entry.items() if key != "player_stats"},
            )
            for entry in self[:]
        ]

    def get_current_map(self) -> MapInfo | None:
        try:
            return self[0]
        except IndexError:
            return None

    def save_map_end(
        self, old_map: str | None = None, end_timestamp: int | None = None
    ):
        ts = end_timestamp or int(datetime.now(tz=UTC).timestamp())
        logger.info("Saving end of map %s at time %s", old_map, ts)
        prev = self.lpop() or MapInfo(
            name=old_map,
            start=None,
            end=None,
            guessed=True,
            player_stats={},
            game_layout={"requested": [], "set": []},
            cap_flips=[],
            morale_history=[],
            initial_morale=None,
            match_time=0,
        )
        prev["end"] = ts
        self.lpush(prev)
        return prev

    def save_new_map(
        self,
        new_map,
        guessed=True,
        start_timestamp: int | None = None,
        game_layout: GameLayout | None = None,
        match_time: int = 0,
        initial_morale: int | None = None,
    ):
        ts = start_timestamp or int(datetime.now(tz=UTC).timestamp())
        logger.info("Saving start of new map %s at time %s", new_map, ts)
        game_layout = game_layout or GameLayout(requested=[], set=[])
        new = MapInfo(
            name=new_map,
            start=ts,
            end=None,
            guessed=guessed,
            player_stats={},
            game_layout=game_layout,
            cap_flips=[],
            morale_history=[],
            initial_morale=initial_morale,
            match_time=match_time,
        )
        self.add(new)
        return new


class ApiKey:
    def __init__(self):
        num = os.getenv("SERVER_NUMBER")
        if not num:
            raise ValueError("SERVER_NUMBER variable is not set, can't start")

        REDIS_PARTS = {
            "HOST": os.getenv("HLL_REDIS_HOST"),
            "PORT": os.getenv("HLL_REDIS_PORT"),
        }

        if not REDIS_PARTS["HOST"]:
            raise ValueError("HLL_REDIS_HOST must be set")

        if not REDIS_PARTS["PORT"]:
            raise ValueError("HLL_REDIS_PORT must be set")

        # For the multi server stuff (server discovery, forwarding, etc.)
        # they must share the same redis database for this, db 0 is unused by default
        self.red = redis.StrictRedis(
            host=REDIS_PARTS["HOST"], port=REDIS_PARTS["PORT"], db=0
        )
        self.key_prefix = "frontend_"
        self.key = f"{self.key_prefix}{num}"

    def generate_key(self):
        api_key = secrets.token_urlsafe(64)
        self.red.set(self.key, api_key)
        return api_key

    def get_key(self):
        key = self.red.get(self.key)
        if key:
            return key.decode()
        return key

    def delete_key(self):
        self.red.delete(self.key)

    def get_all_keys(self) -> dict[str, str]:
        return {
            k.decode(): self.red.get(k.decode()).decode()
            for k in self.red.keys(f"{self.key_prefix}*")
        }


def get_server_number() -> str:
    """Get the CRCON server number"""
    server_number = os.getenv("SERVER_NUMBER")
    # TODO: enforce that this is an int
    if not server_number:
        # Shouldn't get here because SERVER_NUMBER is a mandatory ENV Var
        raise ValueError("SERVER_NUMBER is not set")

    return server_number


def exception_in_chain(e: BaseException, c) -> bool:
    if isinstance(e, c):
        return True

    if e.__context__ is not None:
        s = exception_in_chain(e.__context__, c)
        if s:
            return True

    if e.__cause__ is not None:
        s = exception_in_chain(e.__cause__, c)
        if s:
            return True

    return False


def dict_differences(old: dict[Any, Any], new: dict[Any, Any]) -> dict[Any, Any]:
    """Compare old/new and return a dict of differences by key"""
    diff = {}
    for k, v in old.items():
        if isinstance(v, dict):
            sub_diff = dict_differences(v, new[k])
            if sub_diff:
                diff[k] = sub_diff
        else:
            if v != new[k]:
                diff[k] = new[k]

    return diff


def default_player_info_dict() -> GetDetailedPlayer:
    return {
        "name": "",
        "player_id": "",
        "profile": None,
        "is_vip": False,
        "unit_id": None,
        "unit_name": None,
        "loadout": None,
        "team": None,
        "faction": None,
        "role": None,
        "kills": 0,
        "deaths": 0,
        "team_kills": 0,
        "vehicle_kills": 0,
        "vehicles_destroyed": 0,
        "combat": 0,
        "offense": 0,
        "defense": 0,
        "support": 0,
        "level": 0,
        "platform": "",
        "eos_id": "",
        "steam_id": None,
        "world_position": {
            "x": 0.0,
            "y": 0.0,
            "z": 0.0,
        },
        "clan_tag": "",
        "map_playtime_seconds": 0,
    }


def parse_raw_player_info(raw: PlayerInfoType, game: GameEnum) -> GetDetailedPlayer:
    """Parse the result of the playerinfo command from the game server"""

    data = default_player_info_dict()

    # Remap keys and parse values
    data[NAME] = raw[NAME]
    data[PLAYER_ID] = raw["iD"]

    faction_cls = game_switch(game, hllrcon.HLLFaction, hllrcon.HLLVFaction)
    role_cls = game_switch(game, hllrcon.HLLRole, hllrcon.HLLVRole)

    try:
        faction = faction_cls.by_id(raw["team"])
    except ValueError:
        logger.exception("Unknown team %s", raw["team"])
        faction = None
    try:
        role = role_cls.by_id(raw["role"])
    except ValueError:
        logger.exception("Unknown role %s", raw["role"])
        role = None

    data["faction"] = faction.short_name.lower() if faction else None
    data["team"] = Team.from_hllrcon(faction.team).value if faction else None
    data["role"] = role.name.lower() if role else None
    data["loadout"] = raw["loadout"].lower()
    data["level"] = int(raw["level"])
    data["kills"] = int(raw["stats"]["infantryKills"])
    data["deaths"] = int(raw["stats"]["deaths"])
    data["team_kills"] = int(raw["stats"]["teamKills"])
    data["vehicle_kills"] = int(raw["stats"]["vehicleKills"])
    data["vehicles_destroyed"] = int(raw["stats"]["vehiclesDestroyed"])

    if role is role_cls.COMMANDER:
        data["unit_id"], data["unit_name"] = (-1, "command")
    elif not raw["platoon"]:
        data["unit_id"], data["unit_name"] = (0, "unassigned")
    else:
        data["unit_id"], data["unit_name"] = (
            ord(raw["platoon"][0]) - ord("A"),
            raw["platoon"].lower(),
        )

    data["combat"] = int(raw["scoreData"]["cOMBAT"])
    data["offense"] = int(raw["scoreData"]["offense"])
    data["defense"] = int(raw["scoreData"]["defense"])
    data["support"] = int(raw["scoreData"]["support"])

    data["platform"] = raw["platform"]
    data["clan_tag"] = raw["clanTag"]
    data["eos_id"] = game_switch(
        game, lambda: raw.get("eosId", ""), lambda: data[PLAYER_ID]
    )()
    data["steam_id"] = game_switch(
        game,
        lambda: data[PLAYER_ID] if len(data[PLAYER_ID]) == 17 else None,
        lambda: raw.get("steamId", None),
    )()
    data["world_position"] = raw["worldPosition"]

    return data


# ── Field lists (update these when new stats are introduced) ─────────────────
GAME_LOG_STAT_FIELDS: list[str] = [
    "kills",
    "kills_streak",
    "deaths",
    "deaths_without_kill_streak",
    "teamkills",
    "teamkills_streak",
    "deaths_by_tk",
    "deaths_by_tk_streak",
    "nb_vote_started",
    "nb_voted_yes",
    "nb_voted_no",
    "time_seconds",
    "kills_per_minute",
    "deaths_per_minute",
    "kill_death_ratio",
    "longest_life_secs",
    "shortest_life_secs",
    "weapons",
    "most_killed",
    "death_by",
    "death_by_weapons",
]

TEMP_FIELDS: dict[str, str | None] = {
    "combat": "p_combat",
    "offense": "p_offense",
    "defense": "p_defense",
    "support": "p_support",
    "vehicle_kills": "p_vehicle_kills",
    "vehicles_destroyed": "p_vehicles_destroyed",
    "kills_and_assists": "p_kills_and_assists",
    "deaths_and_redeploys": "p_deaths_and_redeploys",
    "level": None,
    "units": None,
}


def get_temp_default_stats(existing: PlayerStatsType | None) -> PlayerStat:
    """Return temp stat defaults (p_* [shortly for prev] fields reset to 0)."""
    if existing is not None:
        return {
            "combat": existing.combat,
            "p_combat": 0,
            "offense": existing.offense,
            "p_offense": 0,
            "defense": existing.defense,
            "p_defense": 0,
            "support": existing.support,
            "p_support": 0,
            "vehicle_kills": existing.vehicle_kills,
            "p_vehicle_kills": 0,
            "vehicles_destroyed": existing.vehicles_destroyed,
            "p_vehicles_destroyed": 0,
            "kills_and_assists": existing.kills,
            "p_kills_and_assists": 0,
            "deaths_and_redeploys": existing.deaths,
            "p_deaths_and_redeploys": 0,
            "units": existing.units,
            "p_unit": existing.p_unit,
            "level": existing.level,
            "p_coord": existing.p_coord,
            "has_spawned": existing.has_spawned,
            "names": existing.names,
            "status": existing.status,
        }
    return {
        "combat": 0,
        "p_combat": 0,
        "offense": 0,
        "p_offense": 0,
        "defense": 0,
        "p_defense": 0,
        "support": 0,
        "p_support": 0,
        "vehicle_kills": 0,
        "p_vehicle_kills": 0,
        "vehicles_destroyed": 0,
        "p_vehicles_destroyed": 0,
        "kills_and_assists": 0,
        "p_kills_and_assists": 0,
        "deaths_and_redeploys": 0,
        "p_deaths_and_redeploys": 0,
        "units": [],
        "p_unit": {"ts": 0, "team": -1, "squad": -1, "role": -1},
        "level": 0,
        "p_coord": {"x": 0.0, "y": 0.0, "z": 0.0},
        "has_spawned": False,
        "names": [],
        "status": "offline",
    }


def get_default_player_stats() -> PlayerStatsType:
    return {
        "id": 0,
        "player_id": "",
        "player": "",
        "platform": None,
        "steaminfo": None,
        "map_id": 0,
        "kills": 0,
        "kills_streak": 0,
        "deaths": 0,
        "deaths_without_kill_streak": 0,
        "teamkills": 0,
        "teamkills_streak": 0,
        "deaths_by_tk": 0,
        "deaths_by_tk_streak": 0,
        "nb_vote_started": 0,
        "nb_voted_yes": 0,
        "nb_voted_no": 0,
        "time_seconds": 0,
        "last_spawn": None,
        "kills_per_minute": 0,
        "deaths_per_minute": 0,
        "kill_death_ratio": 0,
        "longest_life_secs": 0,
        "shortest_life_secs": 0,
        "combat": 0,
        "offense": 0,
        "defense": 0,
        "support": 0,
        "most_killed": {},
        "death_by": {},
        "weapons": {},
        "death_by_weapons": {},
        "team": None,
        "units": [],
        "level": 0,
        "vehicles_destroyed": 0,
        "vehicle_kills": 0,
        "kills_and_assists": 0,
        "deaths_and_redeploys": 0,
    }


# https://docs.python.org/3.12/library/itertools.html#itertools.batched
def batched(iterable: Iterable[Any], n: int):
    if n < 1:
        raise ValueError("n must be at least one")
    it = iter(iterable)
    while batch := tuple(islice(it, n)):
        yield batch


class SafeStringFormat(dict):
    def __missing__(self, key):
        called_from = inspect.stack()[1]
        logger.error(
            "SafeStringFormat key='%s' not found, called from %s, line number: %s, context=%s",
            key,
            called_from.filename,
            called_from.lineno,
            called_from.code_context,
        )
        return f"{{{key}}}"


class SingletonMeta(type):
    _instances: dict

    def __init__(cls, name, bases, attrs):
        cls._instances = {}
        super().__init__(name, bases, attrs)

    def __call__(cls, *args, **kwargs):
        if cls not in cls._instances:
            cls._instances[cls] = super().__call__(*args, **kwargs)
        return cls._instances[cls]


class MissingType(metaclass=SingletonMeta):
    def __bool__(self):
        return False

    def __iter__(self):
        return
        yield

    def __repr__(self):
        return "MISSING"


MISSING = MissingType()


def server_numbers_to_mask(*server_numbers):
    result = 0
    for number in server_numbers:
        if number <= 0 or number > 32:
            raise ValueError("Server number must be between 1 and 32")
        # Shift the positive bit to create a mask and then merge that mask with the result
        # eg. [1, 2, 4] -> 0001, 0010, 1000 -> 1011
        result |= 1 << (number - 1)
    return result


def mask_to_server_numbers(mask: int) -> set[int]:
    server_numbers = set()
    # bin() returns '0b...', so we slice of the first two characters and then iterate over the remaining
    # characters from back to front.
    # eg. bin(7) -> '0b1011' -> [1, 1, 0, 1] -> [1, 2, 4]
    for i, c in enumerate(bin(mask)[:1:-1], 1):
        if c == "1":
            server_numbers.add(i)
    return server_numbers


def humanize_timedelta(td: timedelta | datetime | None) -> str:
    """Converts a timedelta to a human-readable string.

    Example:
    timedelta(-60*60*24*2.5) => "2 days ago"
    timedelta(60*60 - 5) => "in an hour"
    None => "forever"
    """
    if td is None:
        return "forever"

    if isinstance(td, datetime):
        td = td - datetime.now(tz=UTC)

    seconds = int(td.total_seconds())
    if seconds < 0:
        fmt = "{} ago"
        seconds = abs(seconds)
    else:
        fmt = "in {}"

    minutes = seconds / 60
    if int(minutes) <= 1:
        return fmt.format("a minute")
    elif minutes < 59:
        return fmt.format(f"{int(minutes)} minutes")

    hours = minutes / 60
    if int(hours) <= 1:
        return fmt.format("an hour")
    elif hours < 23.5:
        return fmt.format(f"{int(hours)} hours")

    days = hours / 24
    if int(days) <= 1:
        return fmt.format("a day")
    elif days < 6.9:
        return fmt.format(f"{int(days)} days")

    weeks = days / 7
    if int(weeks) <= 1:
        return fmt.format("a week")
    elif days < 29.9:
        return fmt.format(f"{int(weeks)} weeks")

    months = days / 30
    if int(months) <= 1:
        return fmt.format("a month")
    elif months < 11.95:
        return fmt.format(f"{int(months)} months")

    years = days / 365
    if int(years) <= 1:
        return fmt.format("a year")
    return fmt.format("{} years")


def strtobool(val) -> bool:
    """Convert a string representation of truth to true (1) or false (0).
    True values are 'y', 'yes', 't', 'true', 'on', and '1'; false values
    are 'n', 'no', 'f', 'false', 'off', and '0'.  Raises ValueError if
    'val' is anything else.
    """
    if val is None:
        return False

    if isinstance(val, bool):
        return val

    # sourced from https://stackoverflow.com/a/18472142 with modification
    val = val.lower()
    if val in ("y", "yes", "t", "true", "on", "1"):
        return True
    elif val in ("n", "no", "f", "false", "off", "0"):
        return False
    else:
        raise ValueError(f"invalid truth value {val}")


def parse_port(value: str | None) -> int | None:
    """Return a port number from an env value, or None if it is unset or not a
    plain integer (e.g. "127.0.0.1:7010", which disables the HTTP port)."""
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def guess_map_from_log(
    log: StructuredLogLineWithMetaData, game_profile: GameProfile
) -> Layer:
    """Guess a layer from a match log using the selected game's catalog."""
    try:
        name, env, game_mode = parse_map_string(log["raw"])
        attacker = parse_map_string_attacker(log["raw"])
    except (KeyError, TypeError, ValueError):
        return game_profile.parse_layer_or_unknown(UNKNOWN_MAP_NAME)

    return game_profile.resolve_layer(
        map_name=name,
        game_mode=game_mode,
        environment=env,
        attacker=attacker,
    )
