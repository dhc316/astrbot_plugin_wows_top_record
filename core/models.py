"""Domain types shared by the WoWS client, records service and plugin."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal, NamedTuple


class WoWSError(Exception):
    """A domain error whose message can be shown directly to the player."""

    def __init__(self, message: str = "战绩查询失败，请稍后重试。") -> None:
        super().__init__(message)
        self.message = message


class ConfigMissingError(WoWSError):
    """The selected server has no configured API key."""


class WGAPIError(WoWSError):
    """Keep API diagnostics separate from the user-facing message."""

    def __init__(
        self,
        code: int | None = None,
        api_message: str | None = None,
        *,
        message: str = "战舰世界接口请求失败，请稍后重试。",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.api_message = api_message


class PlayerNotFoundError(WoWSError):
    """No matching player was found."""


class HiddenProfileError(WoWSError):
    """The player has hidden their statistics."""


class NoBattleDataError(WoWSError):
    """The player has no qualifying random battles."""


class Region(str, Enum):
    ASIA = "asia"
    EU = "eu"
    NA = "na"
    RU = "ru"

    @property
    def base_url(self) -> str:
        return _REGIONS[self].base_url

    @property
    def cn_name(self) -> str:
        return _REGIONS[self].cn_name

    @property
    def is_lesta(self) -> bool:
        return self is Region.RU

    @classmethod
    def from_alias(cls, raw: str) -> Region | None:
        return _REGION_ALIASES.get(raw.strip().casefold())


class _RegionInfo(NamedTuple):
    base_url: str
    cn_name: str
    alias: str


_REGIONS = {
    Region.ASIA: _RegionInfo("https://api.worldofwarships.asia", "亚服", "亚洲"),
    Region.EU: _RegionInfo("https://api.worldofwarships.eu", "欧服", "欧洲"),
    Region.NA: _RegionInfo("https://api.worldofwarships.com", "美服", "北美"),
    Region.RU: _RegionInfo("https://api.korabli.su", "俄服", "lesta"),
}
_REGION_ALIASES = {
    alias: region
    for region, info in _REGIONS.items()
    for alias in (region.value, info.cn_name, info.alias)
}


class RecordMetric(str, Enum):
    DAMAGE = "damage"
    XP = "xp"
    FRAGS = "frags"
    PLANES = "planes"
    SPOTTED = "spotted"
    AGRO = "agro"

    @property
    def api_field(self) -> str:
        return _METRICS[self].api_field

    @property
    def cn_label(self) -> str:
        return f"单场{self.short_label}"

    @property
    def short_label(self) -> str:
        return _METRICS[self].short_label

    @property
    def unit_suffix(self) -> str:
        return _METRICS[self].unit_suffix

    @classmethod
    def from_alias(cls, raw: str) -> RecordMetric | None:
        return _METRIC_ALIASES.get(raw.strip().casefold())


class _MetricInfo(NamedTuple):
    api_field: str
    short_label: str
    unit_suffix: str
    aliases: tuple[str, ...]


_METRICS = {
    RecordMetric.DAMAGE: _MetricInfo("max_damage_dealt", "伤害", "", ("dmg",)),
    RecordMetric.XP: _MetricInfo("max_xp", "经验", " XP", ("exp",)),
    RecordMetric.FRAGS: _MetricInfo(
        "max_frags_battle", "击沉", " 艘", ("frag", "kill", "kills", "击杀")
    ),
    RecordMetric.PLANES: _MetricInfo(
        "max_planes_killed", "击落", " 架", ("plane", "飞机")
    ),
    RecordMetric.SPOTTED: _MetricInfo(
        "max_ships_spotted", "点亮", " 艘", ("spot", "侦察")
    ),
    RecordMetric.AGRO: _MetricInfo(
        "max_total_agro", "潜在伤害", "", ("potential", "潜在", "抗伤")
    ),
}
_METRIC_ALIASES = {
    alias: metric
    for metric, info in _METRICS.items()
    for alias in (metric.value, info.api_field, info.short_label, *info.aliases)
}


@dataclass(frozen=True, slots=True)
class PlayerSummary:
    account_id: int
    nickname: str


@dataclass(frozen=True, slots=True)
class PlayerBinding:
    user_id: str
    region: Region
    account_id: int
    nickname: str
    bound_at: str


@dataclass(frozen=True, slots=True)
class ShipMeta:
    ship_id: int
    name: str
    tier: int | None
    ship_type: str | None
    nation: str | None
    is_premium: bool = False
    is_special: bool = False
    image_url: str | None = None


@dataclass(frozen=True, slots=True)
class ShipRecordRow:
    rank: int
    ship_id: int
    ship_name: str
    tier: int | None
    ship_type: str | None
    nation: str | None
    is_premium: bool
    value: int
    battles: int
    is_special: bool = False
    icon_path: str | None = None


@dataclass(frozen=True, slots=True)
class RecordsReport:
    nickname: str
    account_id: int
    region: Region
    metric: RecordMetric
    top_n: int
    battles: int
    wins: int
    win_rate: float
    total_ships: int
    account_best: int | None
    xp_mode: str
    generated_at: str
    rows: list[ShipRecordRow]


@dataclass(frozen=True, slots=True)
class ParsedCommand:
    action: Literal["help", "bind", "unbind", "query_me", "query_player", "invalid"]
    region: Region | None = None
    nickname: str | None = None
    metric: RecordMetric | None = None
    top_n: int | None = None
    error_message: str | None = None
