import re
from collections.abc import Iterable, Mapping, Sequence
from enum import Enum
from logging import getLogger
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
)

import hllrcon
import pydantic
import typing_extensions

logger = getLogger(__name__)

RE_LAYER_NAME_SMALL = re.compile(
    r"^(?P<tag>[A-Z]{3,5})_S_(?P<year>\d{4})_(?:(?P<environment>\w+)_)?P_(?P<game_mode>\w+)$"
)
RE_LAYER_NAME_LARGE = re.compile(
    r"^(?P<tag>[A-Z]{3,5})_L_(?P<year>\d{4})_(?P<game_mode>\w+?)(?P<attackers>US|GER|Ger|COM|USSR|RUS|GB|CW|Brit|British|can)?(?:_(?P<environment>\w+))?$"
)
RE_LEGACY_LAYER_NAME = re.compile(
    r"^(?P<name>[a-zA-Z0-9]+)_(?:(?P<offensive>off(?:ensive)?)_?(?P<attackers>[a-zA-Z]+)|(?P<game_mode>[a-zA-Z]+)(?:_V2)?)(?:_(?P<environment>[a-zA-Z]+))?$"
)

UNKNOWN_MODE = "unknown"
UNKNOWN_MAP_NAME = "unknown"
UNKNOWN_MAP_TAG = "UNK"


# TypedDicts to represent the serialized output from the API and
# pydantic model dumps to python dicts
class MapType(typing_extensions.TypedDict):
    id: str
    name: str
    tag: str
    pretty_name: str
    shortname: str
    allies: "FactionType"
    axis: "FactionType"
    orientation: str
    objectives: typing_extensions.NotRequired[list[list[str]]]


class LayerType(typing_extensions.TypedDict):
    id: str
    map: MapType
    game_mode: str
    attackers: str | None
    environment: str
    pretty_name: str
    image_name: str
    image_url: str | None


class FactionType(typing_extensions.TypedDict):
    name: str
    team: str


# Sourced with some minor modifications from https://github.com/timraay/Gamewatch/blob/master/


# These pydantic models/enums can easily be copied in whole when writing Python code that
# interacts with the CRCON API and enables much easier parsing of results
# for example where result is a plain python dictionary containing a serialized Layer:
# Layer.model_validate(result)
class Orientation(str, Enum):
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"

    @classmethod
    def from_hllrcon(cls, orientation_: hllrcon.Orientation) -> "Orientation":
        return cls(orientation_.value)


class GameMode(str, Enum):
    WARFARE = "warfare"
    OFFENSIVE = "offensive"
    CONQUEST = "conquest"
    DOMINATION = "domination"
    SKIRMISH = "skirmish"
    PHASED = "phased"
    MAJORITY = "majority"
    # When adding a new game mode, also add it to the supported_game_modes set of all game
    # profiles that support it

    @classmethod
    def large(cls):
        return (
            cls.WARFARE,
            cls.OFFENSIVE,
            cls.CONQUEST,
            cls.DOMINATION,
        )

    @classmethod
    def small(cls):
        return (
            cls.SKIRMISH,
            cls.PHASED,
            cls.MAJORITY,
        )

    @classmethod
    def from_hllrcon(cls, game_mode_: hllrcon.AnyGameMode) -> "GameMode":
        return cls(game_mode_.id.lower())

    def is_large(self):
        return self in GameMode.large()

    def is_small(self):
        return self in GameMode.small()


def get_theoretical_match_time(game_mode: GameMode, match_time: int) -> int:
    """Return the full match window represented by the server timer."""
    if game_mode == GameMode.OFFENSIVE:
        if match_time == 90 * 60:
            # Server bug: the uncustomized Offensive timer is reported as the
            # 90-minute Warfare timer instead of the 30-minute objective timer.
            match_time = 30 * 60
        # The server reports the timer for one objective. An Offensive match can
        # use that timer up to five times.
        return match_time * 5
    return match_time


class Team(str, Enum):
    ALLIES = "allies"
    AXIS = "axis"
    UNKNOWN = "unknown"

    @classmethod
    def from_hllrcon(cls, team_: hllrcon.AnyTeam) -> "Team":
        # hllrcon uses Allies/Axis for HLL and South/North for HLL Vietnam,
        # but both games use the same stable side IDs.
        return {
            1: cls.ALLIES,
            2: cls.AXIS,
        }.get(team_.id, cls.UNKNOWN)


class Environment(str, Enum):
    DAWN = "dawn"
    DAY = "day"
    DUSK = "dusk"
    NIGHT = "night"
    OVERCAST = "overcast"
    RAIN = "rain"

    @classmethod
    def from_hllrcon(cls, layer_: hllrcon.AnyLayer) -> "Environment":
        """
        class TimeOfDay(StrEnum):
            DAWN = "Dawn"
            DAY = "Day"
            DUSK = "Dusk"
            NIGHT = "Night"


        class Weather(StrEnum):
            CLEAR = "Clear"
            OVERCAST = "Overcast"
            RAIN = "Rain"
            SNOW = "Snow"
        """
        if layer_.time_of_day == hllrcon.TimeOfDay.NIGHT:
            return Environment.NIGHT
        if layer_.time_of_day == hllrcon.TimeOfDay.DUSK:
            return Environment.DUSK
        if layer_.time_of_day == hllrcon.TimeOfDay.DAWN:
            return Environment.DAWN

        if layer_.weather in (hllrcon.Weather.RAIN, hllrcon.Weather.SNOW):
            return Environment.RAIN
        if layer_.weather == hllrcon.Weather.OVERCAST:
            return Environment.OVERCAST

        return Environment.DAY


class FactionName(Enum):
    US = "us"
    GER = "ger"
    RUS = "rus"
    SOV = "rus"  # noqa: PIE796 Supposed to be the same
    CW = "cw"
    GB = "cw"  # noqa: PIE796 Supposed to be the same
    B8A = "b8a"
    DAK = "dak"
    CAN = "can"
    NVA = "nva"


class Faction(pydantic.BaseModel):
    name: str
    team: Team

    @classmethod
    def from_hllrcon(cls, faction_: hllrcon.AnyFaction) -> "Faction":
        return cls(
            name=faction_.short_name.lower(),
            team=Team.from_hllrcon(faction_.team),
        )

    if TYPE_CHECKING:
        # Ensure type checkers see the correct return type
        def model_dump(
            self,
            *,
            mode: Literal["json", "python"] | str = "python",
            include: Any = None,
            exclude: Any = None,
            by_alias: bool = False,
            exclude_unset: bool = False,
            exclude_defaults: bool = False,
            exclude_none: bool = False,
            round_trip: bool = False,
            warnings: bool = True,
        ) -> FactionType: ...

    else:

        def model_dump(self, **kwargs):
            return super().model_dump(**kwargs)


class Map(pydantic.BaseModel):
    id: str
    name: str
    tag: str
    pretty_name: str
    shortname: str
    allies: "Faction"
    axis: "Faction"
    orientation: Orientation
    objectives: list[list[str]] | None = pydantic.Field(
        default=None, exclude_if=lambda value: value is None
    )

    def __str__(self) -> str:
        return self.id

    def __repr__(self) -> str:
        return str(self)

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other) -> bool:
        if isinstance(other, (Map, str)):
            return str(self).lower() == str(other).lower()
        return NotImplemented

    @classmethod
    def from_hllrcon(cls, map_: hllrcon.AnyMap) -> "Map":
        return cls(
            id=map_.id,
            name=map_.name,
            tag=map_.tag,
            pretty_name=map_.pretty_name,
            shortname=map_.short_name,
            allies=Faction.from_hllrcon(map_.allies),
            axis=Faction.from_hllrcon(map_.axis),
            orientation=Orientation.from_hllrcon(map_.orientation),
        )

    if TYPE_CHECKING:
        # Ensure type checkers see the correct return type
        def model_dump(
            self,
            *,
            mode: Literal["json", "python"] | str = "python",
            include: Any = None,
            exclude: Any = None,
            by_alias: bool = False,
            exclude_unset: bool = False,
            exclude_defaults: bool = False,
            exclude_none: bool = False,
            round_trip: bool = False,
            warnings: bool = True,
        ) -> MapType: ...


class Layer(pydantic.BaseModel):
    id: str
    map: Map
    game_mode: GameMode
    attackers: Team | None = None
    environment: Environment = Environment.DAY

    def __str__(self) -> str:
        return self.id

    def __repr__(self) -> str:
        return f"{self.__class__}(id={self.id}, map={self.map}, attackers={self.attackers}, environment={self.environment})"

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other) -> bool:
        if isinstance(other, (Layer, str)):
            return str(self).lower() == str(other).lower()
        return NotImplemented

    @classmethod
    def from_hllrcon(
        cls,
        layer_: hllrcon.AnyLayer,
        map_catalog: Mapping[str, Map] | None = None,
    ) -> "Layer":
        if map_catalog is None:
            map_catalog = MAPS

        return cls(
            id=layer_.id,
            map=map_catalog[layer_.map.id.lower()],
            game_mode=GameMode.from_hllrcon(layer_.game_mode),
            attackers=Team.from_hllrcon(layer_.attacking_team)
            if layer_.attacking_team
            else None,
            environment=Environment.from_hllrcon(layer_),
        )

    if TYPE_CHECKING:
        # Ensure type checkers see the correct return type
        def model_dump(
            self,
            *,
            mode: Literal["json", "python"] | str = "python",
            include: Any = None,
            exclude: Any = None,
            by_alias: bool = False,
            exclude_unset: bool = False,
            exclude_defaults: bool = False,
            exclude_none: bool = False,
            round_trip: bool = False,
            warnings: bool = True,
        ) -> LayerType: ...

    @property
    def attacking_faction(self):
        if self.attackers == Team.ALLIES:
            return self.map.allies
        elif self.attackers == Team.AXIS:
            return self.map.axis
        return None

    @pydantic.computed_field
    @property
    def pretty_name(self) -> str:
        out = self.map.pretty_name
        if self.game_mode == GameMode.OFFENSIVE:
            out += " Off."
            if self.attackers and self.attacking_faction:
                out += f" {self.attacking_faction.name.upper()}"
        elif self.game_mode.is_small():
            # TODO: Remove once more Skirmish modes release
            out += " Skirmish"
        else:
            out += f" {self.game_mode.value.capitalize()}"
        if self.environment != Environment.DAY:
            out += f" ({self.environment.value.title()})"
        return out

    @property
    def opposite_side(self) -> Literal[Team.AXIS, Team.ALLIES] | None:
        if self.attackers:
            return get_opposite_side(self.attackers)

    @pydantic.computed_field
    @property
    def image_name(self) -> str:
        # Lake Balaton tactical images are not bundled yet.
        if self.map.id == "lakebalaton":
            return "unknown.webp"
        # Khe Sanh's rainy layers share the bundled daytime tactical image.
        if self.map.id == "wdevg":
            return "wdevg-day.webp"
        return f"{self.map.id}-{self.environment.value}.webp".lower()


MAPS = {
    m.id.lower(): m
    for m in (
        Map(
            id=UNKNOWN_MAP_NAME,
            name=UNKNOWN_MAP_NAME,
            tag="",
            pretty_name=UNKNOWN_MAP_NAME,
            shortname=UNKNOWN_MAP_NAME,
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="stmereeglise",
            name="SAINTE-MÈRE-ÉGLISE",
            tag="SME",
            pretty_name="St. Mere Eglise",
            shortname="SME",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="stmariedumont",
            name="ST MARIE DU MONT",
            tag="BRC",
            pretty_name="St. Marie Du Mont",
            shortname="SMDM",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="utahbeach",
            name="UTAH BEACH",
            tag="UTA",
            pretty_name="Utah Beach",
            shortname="Utah",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="omahabeach",
            name="OMAHA BEACH",
            tag="OMA",
            pretty_name="Omaha Beach",
            shortname="Omaha",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="purpleheartlane",
            name="PURPLE HEART LANE",
            tag="PHL",
            pretty_name="Purple Heart Lane",
            shortname="PHL",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="carentan",
            name="CARENTAN",
            tag="CAR",
            pretty_name="Carentan",
            shortname="Carentan",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="hurtgenforest",
            name="HÜRTGEN FOREST",
            tag="HUR",
            pretty_name="Hurtgen Forest",
            shortname="Hurtgen",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="hill400",
            name="HILL 400",
            tag="HIL",
            pretty_name="Hill 400",
            shortname="Hill 400",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="foy",
            name="FOY",
            tag="FOY",
            pretty_name="Foy",
            shortname="Foy",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="kursk",
            name="KURSK",
            tag="KUR",
            pretty_name="Kursk",
            shortname="Kursk",
            allies=Faction(name=FactionName.RUS.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="stalingrad",
            name="STALINGRAD",
            tag="STA",
            pretty_name="Stalingrad",
            shortname="Stalingrad",
            allies=Faction(name=FactionName.RUS.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="remagen",
            name="REMAGEN",
            tag="REM",
            pretty_name="Remagen",
            shortname="Remagen",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="kharkov",
            name="Kharkov",
            tag="KHA",
            pretty_name="Kharkov",
            shortname="Kharkov",
            allies=Faction(name=FactionName.RUS.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="driel",
            name="DRIEL",
            tag="DRL",
            pretty_name="Driel",
            shortname="Driel",
            allies=Faction(name=FactionName.GB.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="elalamein",
            name="EL ALAMEIN",
            tag="ELA",
            pretty_name="El Alamein",
            shortname="Alamein",
            allies=Faction(name=FactionName.GB.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="mortain",
            name="MORTAIN",
            tag="MOR",
            pretty_name="Mortain",
            shortname="Mortain",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="elsenbornridge",
            name="ELSENBORN RIDGE",
            tag="EBR",
            pretty_name="Elsenborn Ridge",
            shortname="Elsenborn",
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="tobruk",
            name="TOBRUK",
            tag="TBK",
            pretty_name="Tobruk",
            shortname="Tobruk",
            allies=Faction(name=FactionName.GB.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="smolensk",
            name="SMOLENSK",
            tag="SMO",
            pretty_name="Smolensk",
            shortname="Smolensk",
            allies=Faction(name=FactionName.RUS.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.HORIZONTAL,
        ),
        Map(
            id="junobeach",
            name="JUNO BEACH",
            tag="JUN",
            pretty_name="Juno Beach",
            shortname="Juno",
            allies=Faction(name=FactionName.CAN.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
        Map(
            id="lakebalaton",
            name="LAKE BALATON",
            tag="BLT",
            pretty_name="Lake Balaton",
            shortname="Balaton",
            allies=Faction(name=FactionName.RUS.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        ),
    )
}

LAYERS = {
    layer.id.lower(): layer
    for layer in (
        # In older versions (prior to v9.8.0) map names could be recorded as bla_
        # if the map name could not be retrieved from the game server
        Layer(id="bla_", map=MAPS[UNKNOWN_MAP_NAME], game_mode=GameMode.WARFARE),
        Layer(
            id=UNKNOWN_MAP_NAME, map=MAPS[UNKNOWN_MAP_NAME], game_mode=GameMode.WARFARE
        ),
        Layer(
            id="CAR_L_1944_Conquest_Day",
            map=MAPS["carentan"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="junobeach_conquest_day",
            map=MAPS["junobeach"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="OMA_L_1944_Conquest_Day",
            map=MAPS["omahabeach"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="SMDM_L_1944_Conquest_Day",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="SME_L_1944_Conquest_Day",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="stmereeglise_warfare",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="stmereeglise_warfare_night",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="stmereeglise_offensive_us",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="stmereeglise_offensive_ger",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="SME_S_1944_Day_P_Skirmish",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="SME_S_1944_Morning_P_Skirmish",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAWN,
        ),
        Layer(
            id="SME_S_1944_Night_P_Skirmish",
            map=MAPS["stmereeglise"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="stmariedumont_warfare",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="stmariedumont_warfare_night",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="stmariedumont_off_us",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="stmariedumont_off_ger",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="utahbeach_warfare",
            map=MAPS["utahbeach"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="utahbeach_warfare_night",
            map=MAPS["utahbeach"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="utahbeach_offensive_us",
            map=MAPS["utahbeach"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="utahbeach_offensive_ger",
            map=MAPS["utahbeach"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="omahabeach_warfare",
            map=MAPS["omahabeach"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="omahabeach_warfare_night",
            map=MAPS["omahabeach"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DUSK,
        ),
        Layer(
            id="omahabeach_offensive_us",
            map=MAPS["omahabeach"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="omahabeach_offensive_ger",
            map=MAPS["omahabeach"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        # PHL v1 (U15.2 and before)
        Layer(
            id="purpleheartlane_warfare",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="purpleheartlane_warfare_night",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="purpleheartlane_offensive_us",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="purpleheartlane_offensive_ger",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        # PHL v2 (U15.3 and after)
        Layer(
            id="PHL_L_1944_Warfare",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.WARFARE,
            environment=Environment.RAIN,
        ),
        Layer(
            id="PHL_L_1944_Warfare_Night",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="PHL_L_1944_OffensiveUS",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="PHL_L_1944_OffensiveGER",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="PHL_S_1944_Rain_P_Skirmish",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.RAIN,
        ),
        Layer(
            id="PHL_S_1944_Morning_P_Skirmish",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAWN,
        ),
        Layer(
            id="PHL_S_1944_Night_P_Skirmish",
            map=MAPS["purpleheartlane"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="carentan_warfare",
            map=MAPS["carentan"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="carentan_warfare_night",
            map=MAPS["carentan"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="carentan_offensive_us",
            map=MAPS["carentan"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="carentan_offensive_ger",
            map=MAPS["carentan"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="CAR_S_1944_Day_P_Skirmish",
            map=MAPS["carentan"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="CAR_S_1944_Rain_P_Skirmish",
            map=MAPS["carentan"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.RAIN,
        ),
        Layer(
            id="CAR_S_1944_Dusk_P_Skirmish",
            map=MAPS["carentan"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="hurtgenforest_warfare_V2",
            map=MAPS["hurtgenforest"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="hurtgenforest_warfare_V2_night",
            map=MAPS["hurtgenforest"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="hurtgenforest_offensive_US",
            map=MAPS["hurtgenforest"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="hurtgenforest_offensive_ger",
            map=MAPS["hurtgenforest"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="hill400_warfare",
            map=MAPS["hill400"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="hill400_warfare_night",
            map=MAPS["hill400"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="hill400_offensive_US",
            map=MAPS["hill400"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="hill400_offensive_ger",
            map=MAPS["hill400"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="HIL_S_1944_Day_P_Skirmish",
            map=MAPS["hill400"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="HIL_S_1944_Dusk_P_Skirmish",
            map=MAPS["hill400"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="HIL_S_1944_Night_P_Skirmish",
            map=MAPS["hill400"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="foy_warfare",
            map=MAPS["foy"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="foy_warfare_night",
            map=MAPS["foy"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="foy_offensive_us",
            map=MAPS["foy"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="foy_offensive_ger",
            map=MAPS["foy"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="FOY_S_1944_P_Skirmish",
            map=MAPS["foy"],
            game_mode=GameMode.SKIRMISH,
        ),
        Layer(
            id="FOY_S_1944_Night_P_Skirmish",
            map=MAPS["foy"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="kursk_warfare",
            map=MAPS["kursk"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="kursk_warfare_night",
            map=MAPS["kursk"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="kursk_offensive_rus",
            map=MAPS["kursk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="kursk_offensive_ger",
            map=MAPS["kursk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        # Deprecated since U18
        Layer(
            id="stalingrad_warfare",
            map=MAPS["stalingrad"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="STA_L_1942_Warfare",
            map=MAPS["stalingrad"],
            game_mode=GameMode.WARFARE,
        ),
        # Deprecated since U18
        Layer(
            id="stalingrad_warfare_night",
            map=MAPS["stalingrad"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="STA_L_1942_Warfare_Night",
            map=MAPS["stalingrad"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        # Deprecated since U18
        Layer(
            id="stalingrad_offensive_rus",
            map=MAPS["stalingrad"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="STA_L_1942_OffensiveRUS",
            map=MAPS["stalingrad"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        # Deprecated since U18
        Layer(
            id="stalingrad_offensive_ger",
            map=MAPS["stalingrad"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="STA_L_1942_OffensiveGER",
            map=MAPS["stalingrad"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="STA_S_1942_P_Skirmish_Dusk",
            map=MAPS["stalingrad"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="STA_S_1942_P_Skirmish_Overcast",
            map=MAPS["stalingrad"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.OVERCAST,
        ),
        # Deprecated since U19.1
        Layer(
            id="remagen_warfare",
            map=MAPS["remagen"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="REM_L_1945_Warfare",
            map=MAPS["remagen"],
            game_mode=GameMode.WARFARE,
        ),
        # Deprecated since U19.1
        Layer(
            id="remagen_warfare_night",
            map=MAPS["remagen"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="REM_L_1945_WarfareNight",
            map=MAPS["remagen"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        # Deprecated since U19.1
        Layer(
            id="remagen_offensive_us",
            map=MAPS["remagen"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="REM_L_1945_OffensiveUS",
            map=MAPS["remagen"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        # Deprecated since U19.1
        Layer(
            id="remagen_offensive_ger",
            map=MAPS["remagen"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="REM_L_1945_OffensiveGER",
            map=MAPS["remagen"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="REM_S_1945_P_Skirmish_Day",
            map=MAPS["remagen"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="REM_S_1945_P_Skirmish_Night",
            map=MAPS["remagen"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="kharkov_warfare",
            map=MAPS["kharkov"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="kharkov_warfare_night",
            map=MAPS["kharkov"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="kharkov_offensive_rus",
            map=MAPS["kharkov"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="kharkov_offensive_ger",
            map=MAPS["kharkov"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="KHA_S_1944_P_Skirmish",
            map=MAPS["kharkov"],
            game_mode=GameMode.SKIRMISH,
        ),
        Layer(
            id="KHA_S_1944_Night_P_Skirmish",
            map=MAPS["kharkov"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="driel_warfare",
            map=MAPS["driel"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="driel_warfare_night",
            map=MAPS["driel"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="driel_offensive_us",
            map=MAPS["driel"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="driel_offensive_ger",
            map=MAPS["driel"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="DRL_S_1944_P_Skirmish",
            map=MAPS["driel"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAWN,
        ),
        Layer(
            id="DRL_S_1944_Night_P_Skirmish",
            map=MAPS["driel"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="DRL_S_1944_Day_P_Skirmish",
            map=MAPS["driel"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="elalamein_warfare",
            map=MAPS["elalamein"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="elalamein_warfare_night",
            map=MAPS["elalamein"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DUSK,
        ),
        Layer(
            id="elalamein_offensive_CW",
            map=MAPS["elalamein"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="elalamein_offensive_ger",
            map=MAPS["elalamein"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="ELA_S_1942_P_Skirmish",
            map=MAPS["elalamein"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="ELA_S_1942_Night_P_Skirmish",
            map=MAPS["elalamein"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="SMDM_S_1944_Day_P_Skirmish",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.SKIRMISH,
        ),
        Layer(
            id="SMDM_S_1944_Night_P_Skirmish",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="SMDM_S_1944_Rain_P_Skirmish",
            map=MAPS["stmariedumont"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.RAIN,
        ),
        Layer(
            id="mortain_warfare_day",
            map=MAPS["mortain"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="mortain_warfare_dusk",
            map=MAPS["mortain"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DUSK,
        ),
        Layer(
            id="mortain_warfare_overcast",
            map=MAPS["mortain"],
            game_mode=GameMode.WARFARE,
            environment=Environment.OVERCAST,
        ),
        Layer(
            id="mortain_warfare_night",
            map=MAPS["mortain"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="mortain_offensiveUS_day",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="mortain_offensiveUS_overcast",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.OVERCAST,
        ),
        Layer(
            id="mortain_offensiveUS_dusk",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DUSK,
        ),
        Layer(
            id="mortain_offensiveUS_night",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="mortain_offensiveger_day",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="mortain_offensiveger_overcast",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.OVERCAST,
        ),
        Layer(
            id="mortain_offensiveger_dusk",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DUSK,
        ),
        Layer(
            id="mortain_offensiveger_night",
            map=MAPS["mortain"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="mortain_skirmish_day",
            map=MAPS["mortain"],
            game_mode=GameMode.SKIRMISH,
        ),
        Layer(
            id="mortain_skirmish_overcast",
            map=MAPS["mortain"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.OVERCAST,
        ),
        Layer(
            id="mortain_skirmish_dusk",
            map=MAPS["mortain"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="mortain_skirmish_night",
            map=MAPS["mortain"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="elsenbornridge_warfare_day",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.WARFARE,
        ),
        Layer(
            id="elsenbornridge_warfare_morning",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAWN,
        ),
        Layer(
            id="elsenbornridge_warfare_evening",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DUSK,
        ),
        Layer(
            id="elsenbornridge_warfare_night",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="elsenbornridge_offensiveUS_day",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="elsenbornridge_offensiveUS_morning",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DAWN,
        ),
        Layer(
            id="elsenbornridge_offensiveUS_evening",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DUSK,
        ),
        Layer(
            id="elsenbornridge_offensiveUS_night",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="elsenbornridge_offensiveger_day",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
        ),
        Layer(
            id="elsenbornridge_offensiveger_morning",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DAWN,
        ),
        Layer(
            id="elsenbornridge_offensiveger_evening",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DUSK,
        ),
        Layer(
            id="elsenbornridge_offensiveger_night",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="elsenbornridge_skirmish_day",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.SKIRMISH,
        ),
        Layer(
            id="elsenbornridge_skirmish_morning",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAWN,
        ),
        Layer(
            id="elsenbornridge_skirmish_evening",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="elsenbornridge_skirmish_night",
            map=MAPS["elsenbornridge"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="tobruk_warfare_day",
            map=MAPS["tobruk"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAY,
        ),
        Layer(
            id="tobruk_warfare_dusk",
            map=MAPS["tobruk"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DUSK,
        ),
        Layer(
            id="tobruk_warfare_morning",
            map=MAPS["tobruk"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAWN,
        ),
        Layer(
            id="tobruk_offensivebritish_day",
            map=MAPS["tobruk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DAY,
        ),
        Layer(
            id="tobruk_offensiveger_day",
            map=MAPS["tobruk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DAY,
        ),
        Layer(
            id="tobruk_offensivebritish_dusk",
            map=MAPS["tobruk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DUSK,
        ),
        Layer(
            id="tobruk_offensiveger_dusk",
            map=MAPS["tobruk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DUSK,
        ),
        Layer(
            id="tobruk_offensivebritish_morning",
            map=MAPS["tobruk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DAWN,
        ),
        Layer(
            id="tobruk_offensiveger_morning",
            map=MAPS["tobruk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DAWN,
        ),
        Layer(
            id="tobruk_skirmish_day",
            map=MAPS["tobruk"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="tobruk_skirmish_dusk",
            map=MAPS["tobruk"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="tobruk_skirmish_morning",
            map=MAPS["tobruk"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAWN,
        ),
        Layer(
            id="smolensk_warfare_day",
            map=MAPS["smolensk"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAY,
        ),
        Layer(
            id="smolensk_warfare_dusk",
            map=MAPS["smolensk"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DUSK,
        ),
        Layer(
            id="smolensk_warfare_night",
            map=MAPS["smolensk"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="smolensk_offensiveGer_day",
            map=MAPS["smolensk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DAY,
        ),
        Layer(
            id="smolensk_offensiveGer_dusk",
            map=MAPS["smolensk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.DUSK,
        ),
        Layer(
            id="smolensk_offensiveGer_night",
            map=MAPS["smolensk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.AXIS,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="smolensk_offensiveRus_day",
            map=MAPS["smolensk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DAY,
        ),
        Layer(
            id="smolensk_offensiveRus_dusk",
            map=MAPS["smolensk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.DUSK,
        ),
        Layer(
            id="smolensk_offensiveRus_night",
            map=MAPS["smolensk"],
            game_mode=GameMode.OFFENSIVE,
            attackers=Team.ALLIES,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="smolensk_skirmish_day",
            map=MAPS["smolensk"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="smolensk_skirmish_dusk",
            map=MAPS["smolensk"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="smolensk_skirmish_night",
            map=MAPS["smolensk"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="junobeach_skirmish_day",
            map=MAPS["junobeach"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="junobeach_skirmish_morning",
            map=MAPS["junobeach"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAWN,
        ),
        Layer(
            id="junobeach_skirmish_night",
            map=MAPS["junobeach"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="junobeach_warfare_day",
            map=MAPS["junobeach"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAY,
        ),
        Layer(
            id="junobeach_warfare_morning",
            map=MAPS["junobeach"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAWN,
        ),
        Layer(
            id="junobeach_warfare_night",
            map=MAPS["junobeach"],
            game_mode=GameMode.WARFARE,
            environment=Environment.NIGHT,
        ),
        Layer(
            id="junobeach_offensivecan_day",
            map=MAPS["junobeach"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAY,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="junobeach_offensivecan_morning",
            map=MAPS["junobeach"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAWN,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="junobeach_offensivecan_night",
            map=MAPS["junobeach"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.NIGHT,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="junobeach_offensiveger_day",
            map=MAPS["junobeach"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAY,
            attackers=Team.AXIS,
        ),
        Layer(
            id="junobeach_offensiveger_morning",
            map=MAPS["junobeach"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAWN,
            attackers=Team.AXIS,
        ),
        Layer(
            id="junobeach_offensiveger_night",
            map=MAPS["junobeach"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.NIGHT,
            attackers=Team.AXIS,
        ),
        Layer(
            id="lakebalaton_warfare_day",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAY,
        ),
        Layer(
            id="lakebalaton_warfare_dusk",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DUSK,
        ),
        Layer(
            id="lakebalaton_warfare_dawn",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.WARFARE,
            environment=Environment.DAWN,
        ),
        Layer(
            id="lakebalaton_offensiverus_day",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAY,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="lakebalaton_offensiverus_dusk",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DUSK,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="lakebalaton_offensiverus_dawn",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAWN,
            attackers=Team.ALLIES,
        ),
        Layer(
            id="lakebalaton_offensiveger_day",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAY,
            attackers=Team.AXIS,
        ),
        Layer(
            id="lakebalaton_offensiveger_dusk",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DUSK,
            attackers=Team.AXIS,
        ),
        Layer(
            id="lakebalaton_offensiveger_dawn",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.OFFENSIVE,
            environment=Environment.DAWN,
            attackers=Team.AXIS,
        ),
        Layer(
            id="lakebalaton_skirmish_day",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAY,
        ),
        Layer(
            id="lakebalaton_skirmish_dusk",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DUSK,
        ),
        Layer(
            id="lakebalaton_skirmish_dawn",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.SKIRMISH,
            environment=Environment.DAWN,
        ),
        Layer(
            id="HIL_L_1944_Conquest_Day",
            map=MAPS["hill400"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="UTA_L_1944_Conquest_Day",
            map=MAPS["utahbeach"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="smolensk_conquest_day",
            map=MAPS["smolensk"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="tobruk_conquest_day",
            map=MAPS["tobruk"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="KHA_L_1943_Conquest_Day",
            map=MAPS["kharkov"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="kharkov_conquest_day",
            map=MAPS["kharkov"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
        Layer(
            id="lakebalaton_conquest_day",
            map=MAPS["lakebalaton"],
            game_mode=GameMode.CONQUEST,
            environment=Environment.DAY,
        ),
    )
}


def parse_layer(layer_name: str | Layer) -> Layer:
    if isinstance(layer_name, Layer):
        layer_name = str(layer_name)
    elif is_server_loading_map(map_name=layer_name):
        return LAYERS[UNKNOWN_MAP_NAME]

    layer = LAYERS.get(layer_name.lower())
    if layer:
        return layer

    getLogger().warning("Unknown layer %s", layer_name)

    layer_match = RE_LAYER_NAME_LARGE.match(layer_name) or RE_LAYER_NAME_SMALL.match(
        layer_name
    )
    if not layer_match:
        return _parse_legacy_layer(layer_name)

    layer_data = layer_match.groupdict()

    tag = layer_data["tag"]
    map_ = None
    for m in MAPS.values():
        if m.tag == tag:
            map_ = m
            break
    if map_ is None:
        map_ = Map(
            id=tag.lower(),
            name=tag,
            tag=tag,
            pretty_name=tag.capitalize(),
            shortname=tag,
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        )

    attackers = None
    try:
        game_mode = GameMode[layer_data["game_mode"].upper()]
    except KeyError:
        game_mode = GameMode.WARFARE
    else:
        if game_mode == GameMode.OFFENSIVE:
            attackers = Team.ALLIES

    if layer_data["environment"]:
        try:
            environment = Environment[layer_data["environment"].upper()]
        except KeyError:
            environment = Environment.DAY
    else:
        environment = Environment.DAY

    return Layer(
        id=layer_name,
        map=map_,
        game_mode=game_mode,
        attackers=attackers,
        environment=environment,
    )


def _parse_legacy_layer(layer_name: str):
    layer_match = RE_LEGACY_LAYER_NAME.match(layer_name)
    if not layer_match:
        raise ValueError(f"Unparsable layer '{layer_name}'")

    layer_data = layer_match.groupdict()

    name = layer_data["name"]
    map_ = MAPS.get(layer_data["name"].lower())
    if not map_:
        map_ = Map(
            id=name,
            name=name.capitalize(),
            tag=name.upper(),
            pretty_name=name.capitalize(),
            shortname=name.capitalize(),
            allies=Faction(name=FactionName.US.value, team=Team.ALLIES),
            axis=Faction(name=FactionName.GER.value, team=Team.AXIS),
            orientation=Orientation.VERTICAL,
        )

    result = Layer(id=layer_name, map=map_, game_mode=GameMode.WARFARE)

    if layer_data["offensive"]:
        result.game_mode = GameMode.OFFENSIVE
        try:
            result.attackers = Team[FactionName[layer_data["attackers"].upper()].value]
        except KeyError:
            pass

    elif layer_data["game_mode"]:
        try:
            result.game_mode = GameMode[layer_data["game_mode"].upper()]
        except KeyError:
            pass

    environment = layer_data["environment"]
    if environment:
        try:
            result.environment = Environment[environment.upper()]
        except KeyError:
            pass

    return result


def get_opposite_side(team: Team) -> Literal[Team.AXIS, Team.ALLIES]:
    return Team.AXIS if team == Team.ALLIES else Team.ALLIES


def sort_maps_by_gamemode(maps: Sequence[Layer]) -> list[Layer]:
    warfare = [m for m in maps if m.game_mode == GameMode.WARFARE]
    offensive = [m for m in maps if m.game_mode == GameMode.OFFENSIVE]
    conquest = [m for m in maps if m.game_mode == GameMode.CONQUEST]
    domination = [m for m in maps if m.game_mode == GameMode.DOMINATION]
    skirmish = [m for m in maps if m.game_mode == GameMode.SKIRMISH]
    phased = [m for m in maps if m.game_mode == GameMode.PHASED]
    majority = [m for m in maps if m.game_mode == GameMode.MAJORITY]

    return warfare + offensive + conquest + domination + skirmish + phased + majority


def numbered_maps(maps: list[Layer]) -> dict[str, Layer]:
    # Control the order of the maps so they present in a sensible fashion in messages
    ordered_maps = sort_maps_by_gamemode(maps)
    return {str(idx): map_ for idx, map_ in enumerate(ordered_maps)}


def categorize_maps(maps: Iterable[Layer]) -> dict[GameMode, list[Layer]]:
    categories = {
        GameMode.OFFENSIVE: [
            map_ for map_ in maps if map_.game_mode == GameMode.OFFENSIVE
        ],
        GameMode.WARFARE: [map_ for map_ in maps if map_.game_mode == GameMode.WARFARE],
        GameMode.CONQUEST: [
            map_ for map_ in maps if map_.game_mode == GameMode.CONQUEST
        ],
        GameMode.DOMINATION: [
            map_ for map_ in maps if map_.game_mode == GameMode.DOMINATION
        ],
        GameMode.SKIRMISH: [
            map_ for map_ in maps if map_.game_mode == GameMode.SKIRMISH
        ],
    }

    return categories


def safe_get_map_name(map_name: str, pretty: bool = True) -> str:
    """Return the RCON map name if not found"""
    map_ = parse_layer(map_name)

    if map_ is None:
        return map_name

    if pretty:
        return map_.pretty_name
    else:
        return map_.map.name


def is_server_loading_map(map_name: str) -> bool:
    return "untitled" in map_name.lower()


def get_all_layers_by_map(
    map: Map, game_mode: GameMode | None = None, team: Team | None = None
) -> set[Layer]:
    if game_mode:
        return {
            layer
            for layer in LAYERS.values()
            if layer.map == map
            and layer.game_mode == game_mode
            and layer.attackers == team
        }
    return {layer for layer in LAYERS.values() if layer.map == map}


env_alternation = "|".join(re.escape(e.value) for e in Environment)
mode_alternation = "|".join(re.escape(m.value) for m in GameMode)
# Match logs may qualify a mode with the attacking faction. These are log
# protocol tokens rather than display names (for example, "United States"),
# so keep the accepted aliases explicit.
attacker_alternation = "|".join(
    re.escape(value)
    for value in ("NVA", "USA", "US", "GER", "RUS", "USSR", "GB", "CW", "CAN")
)

ended_pattern = re.compile(
    rf"""
    MATCH\s+ENDED
    \s+
    `
    (?P<name>.+?)
    (?:
        \s+(?P<env>{env_alternation})
    )?
    (?:
        \s+(?P<attacker>{attacker_alternation})
    )?
    \s+(?P<mode>{mode_alternation})
    `
    """,
    re.IGNORECASE | re.VERBOSE,
)

start_pattern = re.compile(
    rf"""
    MATCH\s+START
    \s+
    (?P<name>.+?)
    (?:
        \s+(?P<env>{env_alternation})
    )?
    (?:
        \s+(?P<attacker>{attacker_alternation})
    )?
    \s+(?P<mode>{mode_alternation})
    (?:\s|$)
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _match_map_string(s: str) -> re.Match[str]:
    m = ended_pattern.search(s) or start_pattern.search(s)
    if not m:
        raise ValueError(f"Could not parse map details from: {s!r}")
    return m


def parse_map_string(s: str) -> tuple[str, Environment | None, GameMode]:
    m = _match_map_string(s)

    name = m.group("name").strip()
    env_str = m.group("env")
    mode_str = m.group("mode")

    env = Environment(env_str.lower()) if env_str is not None else None
    mode = GameMode(mode_str.lower())

    return name, env, mode


def parse_map_string_attacker(s: str) -> Team | None:
    """Return the logical attacking side encoded in a match log, if present."""
    attacker = _match_map_string(s).group("attacker")
    if attacker is None:
        return None
    return {
        "nva": Team.AXIS,
        "us": Team.ALLIES,
        "usa": Team.ALLIES,
    }[attacker.casefold()]
