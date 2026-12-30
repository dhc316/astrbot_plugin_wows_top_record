"""Parse WoWS commands and assemble ranked random-battle records & ship profiles."""

from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import NamedTuple
from urllib.parse import urlsplit

from .binding_store import BindingStore
from .models import (
    HiddenProfileError,
    NoBattleDataError,
    ParsedCommand,
    PlayerBinding,
    PlayerNotFoundError,
    PlayerSummary,
    RecordFilter,
    RecordMetric,
    RecordsReport,
    Region,
    ShipMeta,
    ShipProfileReport,
    ShipRecordRow,
    WoWSError,
)
from .ship_cache import ShipMetaCache
from .wg_client import WGClient


_PREFIXES = {"wws", "/wws", "//wws", "wows", "/wows", "//wows"}
_SHIP_COMMANDS = {"船", "查船", "单船", "舰船", "ship"}

_TIER_ALIASES: dict[str, int] = {
    **{f"t{i}": i for i in range(1, 12)},
    **{f"{i}级": i for i in range(1, 12)},
    "i": 1,
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
    "vi": 6,
    "vii": 7,
    "viii": 8,
    "ix": 9,
    "x": 10,
    "★": 11,
    "超战": 11,
    "超级战舰": 11,
    "11级": 11,
    "super": 11,
}
_TIER_RANGE_END: dict[str, int] = {
    **_TIER_ALIASES,
    **{str(i): i for i in range(1, 12)},
}

_TYPE_ALIASES: dict[str, str] = {
    "bb": "Battleship",
    "battleship": "Battleship",
    "战列": "Battleship",
    "战列舰": "Battleship",
    "ca": "Cruiser",
    "cl": "Cruiser",
    "cruiser": "Cruiser",
    "巡洋": "Cruiser",
    "巡洋舰": "Cruiser",
    "dd": "Destroyer",
    "destroyer": "Destroyer",
    "驱逐": "Destroyer",
    "驱逐舰": "Destroyer",
    "cv": "AirCarrier",
    "aircarrier": "AirCarrier",
    "航母": "AirCarrier",
    "航空母舰": "AirCarrier",
    "ss": "Submarine",
    "sub": "Submarine",
    "submarine": "Submarine",
    "潜艇": "Submarine",
}

_NATION_ALIASES: dict[str, str] = {
    "jp": "japan",
    "jpn": "japan",
    "japan": "japan",
    "日": "japan",
    "日系": "japan",
    "日本": "japan",
    "us": "usa",
    "usa": "usa",
    "美": "usa",
    "美系": "usa",
    "美国": "usa",
    "su": "ussr",
    "ussr": "ussr",
    "russia": "ussr",
    "苏": "ussr",
    "苏系": "ussr",
    "苏联": "ussr",
    "毛": "ussr",
    "毛系": "ussr",
    "de": "germany",
    "ger": "germany",
    "germany": "germany",
    "德": "germany",
    "德系": "germany",
    "德国": "germany",
    "uk": "uk",
    "gb": "uk",
    "britain": "uk",
    "英": "uk",
    "英系": "uk",
    "英国": "uk",
    "fr": "france",
    "france": "france",
    "法": "france",
    "法系": "france",
    "法国": "france",
    "it": "italy",
    "italy": "italy",
    "意": "italy",
    "意系": "italy",
    "意大利": "italy",
    "泛亚": "pan_asia",
    "pan_asia": "pan_asia",
    "panasia": "pan_asia",
    "亚": "pan_asia",
    "欧": "europe",
    "欧洲": "europe",
    "欧系": "europe",
    "europe": "europe",
    "泛美": "pan_america",
    "pan_america": "pan_america",
    "panamerica": "pan_america",
    "英联邦": "commonwealth",
    "联邦": "commonwealth",
    "commonwealth": "commonwealth",
    "荷": "netherlands",
    "荷系": "netherlands",
    "荷兰": "netherlands",
    "netherlands": "netherlands",
    "西": "spain",
    "西系": "spain",
    "西班牙": "spain",
    "spain": "spain",
}


def _clamp_top_n(value: int) -> int:
    return max(1, min(value, 20))


def _invalid(message: str) -> ParsedCommand:
    return ParsedCommand(action="invalid", error_message=message)


def _try_parse_filter_token(
    token: str,
    tiers: set[int],
    ship_types: set[str],
    nations: set[str],
) -> bool:
    low = token.casefold()
    if low in _TIER_ALIASES:
        tiers.add(_TIER_ALIASES[low])
        return True
    if low in _TYPE_ALIASES:
        ship_types.add(_TYPE_ALIASES[low])
        return True
    if low in _NATION_ALIASES:
        nations.add(_NATION_ALIASES[low])
        return True
    ends = re.split(r"[-~—到至]", low)
    if len(ends) == 2 and all(end in _TIER_RANGE_END for end in ends):
        lo, hi = sorted((_TIER_RANGE_END[ends[0]], _TIER_RANGE_END[ends[1]]))
        tiers.update(range(lo, hi + 1))
        return True
    return False


def parse_wws_command(raw_message: str, default_top_n: int = 10) -> ParsedCommand:
    """Accept either the complete command or just its arguments."""
    tokens = raw_message.split()
    if tokens and tokens[0].casefold() in _PREFIXES:
        tokens = tokens[1:]
    if not tokens:
        return ParsedCommand(action="help")

    command, args = tokens[0].casefold(), tokens[1:]
    if command in {"帮助", "help", "使用", "菜单"}:
        return ParsedCommand(action="help")
    if command in {"绑定", "bind"}:
        if len(args) != 2:
            return _invalid("绑定格式：/wws 绑定 <服务器> <昵称>")
        region = Region.from_alias(args[0])
        if region is None:
            return _invalid("无法识别服务器，请使用亚服、欧服、美服或俄服。")
        return ParsedCommand(action="bind", region=region, nickname=args[1])
    if command in {"解绑", "unbind"}:
        return ParsedCommand(action="unbind")

    if command in {"me", "我的"}:
        if not args:
            return _invalid("查询格式：/wws me <指标> [数量] [筛选] 或 /wws me 船 <船名>")
        region = None
        nickname = None
    else:
        region = Region.from_alias(command)
        if region is None:
            return _invalid("无法识别命令或服务器，请发送 /wws 帮助 查看用法。")
        if len(args) < 2:
            return _invalid("查询格式：/wws <服务器> <昵称> <指标> [数量] [筛选]")
        nickname, args = args[0], args[1:]

    # Single-ship peak profile: /wws me 船 <船名> or /wws asia dhc316 船 <船名>
    if args[0].casefold() in _SHIP_COMMANDS:
        ship_query = " ".join(args[1:]).strip()
        if not ship_query:
            return _invalid("请填写战舰名称，例如：/wws me 船 猫鲨")
        return ParsedCommand(
            action="ship_me" if region is None else "ship_player",
            region=region,
            nickname=nickname,
            ship_query=ship_query,
        )

    metric = RecordMetric.from_alias(args[0])
    if metric is None:
        return _invalid("未知指标，请使用伤害、经验、击沉、击落、点亮或潜在伤害。")

    top_n: int | None = None
    tiers: set[int] = set()
    ship_types: set[str] = set()
    nations: set[str] = set()

    for token in args[1:]:
        if _try_parse_filter_token(token, tiers, ship_types, nations):
            continue
        if re.fullmatch(r"[+-]?[0-9]+", token):
            if top_n is not None:
                return _invalid("榜单数量重复，请只填写一个 1 到 20 之间的整数。")
            try:
                top_n = int(token)
            except ValueError:
                return _invalid("榜单数量过长，请输入 1 到 20 之间的整数。")
            continue
        if len(args) == 2 and not (tiers or ship_types or nations):
            return _invalid("榜单数量必须是整数，例如：/wws me 伤害 10")
        return _invalid(
            f"无法识别筛选条件「{token}」，支持等级(T8/T10/8-10/超战)、舰种(战列/巡洋/驱逐/航母/潜艇)或系别(日系/美系等)。"
        )

    resolved_top_n = _clamp_top_n(default_top_n if top_n is None else top_n)
    filters = RecordFilter(
        tiers=frozenset(tiers),
        ship_types=frozenset(ship_types),
        nations=frozenset(nations),
    )
    return ParsedCommand(
        action="query_me" if region is None else "query_player",
        region=region,
        nickname=nickname,
        metric=metric,
        top_n=resolved_top_n,
        filters=filters,
    )


class _ShipRecord(NamedTuple):
    ship_id: int
    value: int
    battles: int


def _has_icon(target: Path) -> bool:
    return target.is_file() and target.stat().st_size > 0


def _write_icon(target: Path, data: bytes) -> None:
    temp = NamedTemporaryFile(dir=target.parent, delete=False)
    try:
        with temp:
            temp.write(data)
        os.replace(temp.name, target)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _norm_ship_key(text: str) -> str:
    return re.sub(r"[\s·•.\-_'’`]+", "", text.casefold())


class RecordsService:
    def __init__(
        self,
        wg_client: WGClient,
        ship_cache: ShipMetaCache,
        binding_store: BindingStore,
        *,
        xp_mode: str = "base_165",
        default_top_n: int = 10,
        icon_cache_dir: Path | None = None,
        use_zh_sg_names: bool = True,
    ) -> None:
        self._wg = wg_client
        self._ship_cache = ship_cache
        self._binding_store = binding_store
        self._xp_mode = "raw" if xp_mode == "raw" else "base_165"
        self._default_top_n = _clamp_top_n(default_top_n)
        self._icon_cache_dir = icon_cache_dir
        self._use_zh_sg_names = bool(use_zh_sg_names)
        self._icon_slots = asyncio.Semaphore(10)

    @property
    def ship_cache(self) -> ShipMetaCache:
        return self._ship_cache

    @property
    def binding_store(self) -> BindingStore:
        return self._binding_store

    async def _find_player(self, region: Region, nickname: str) -> PlayerSummary:
        players = await self._wg.search_player(region, nickname)
        if not players:
            raise PlayerNotFoundError("未找到该玩家，请检查服务器和昵称。")
        return players[0]

    async def _resolve_meta(
        self, region: Region, ship_ids: list[int]
    ) -> dict[int, ShipMeta]:
        vortex_fetcher = (
            getattr(self._wg, "get_vortex_zh_sg_names", None)
            if self._use_zh_sg_names
            else None
        )
        if vortex_fetcher is not None:
            return await self._ship_cache.resolve(
                region,
                ship_ids,
                self._wg.get_ships_encyclopedia,
                name_override_fetcher=vortex_fetcher,
            )
        return await self._ship_cache.resolve(
            region, ship_ids, self._wg.get_ships_encyclopedia
        )

    async def bind_player(
        self, user_id: str, region: Region, nickname: str
    ) -> PlayerBinding:
        player = await self._find_player(region, nickname)
        binding = PlayerBinding(
            user_id=user_id,
            region=region,
            account_id=player.account_id,
            nickname=player.nickname,
            bound_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        await self._binding_store.set(binding)
        return binding

    async def unbind_player(self, user_id: str) -> bool:
        return await self._binding_store.remove(user_id)

    async def query_bound_records(
        self,
        user_id: str,
        metric: RecordMetric,
        top_n: int | None = None,
        *,
        filters: RecordFilter | None = None,
    ) -> RecordsReport:
        binding = await self._binding_store.get(user_id)
        if binding is None:
            raise WoWSError("你还没有绑定战舰世界账号，请先发送：/wws 绑定 <服务器> <昵称>")
        return await self.build_records_report(
            binding.region,
            binding.account_id,
            metric,
            self._default_top_n if top_n is None else top_n,
            fallback_nickname=binding.nickname,
            filters=filters,
        )

    async def query_player_records(
        self,
        region: Region,
        nickname: str,
        metric: RecordMetric,
        top_n: int | None = None,
        *,
        filters: RecordFilter | None = None,
    ) -> RecordsReport:
        player = await self._find_player(region, nickname)
        return await self.build_records_report(
            region,
            player.account_id,
            metric,
            self._default_top_n if top_n is None else top_n,
            fallback_nickname=player.nickname,
            filters=filters,
        )

    async def query_bound_ship_profile(
        self, user_id: str, ship_query: str
    ) -> ShipProfileReport:
        binding = await self._binding_store.get(user_id)
        if binding is None:
            raise WoWSError("你还没有绑定战舰世界账号，请先发送：/wws 绑定 <服务器> <昵称>")
        return await self.build_ship_profile(
            binding.region,
            binding.account_id,
            ship_query,
            fallback_nickname=binding.nickname,
        )

    async def query_player_ship_profile(
        self, region: Region, nickname: str, ship_query: str
    ) -> ShipProfileReport:
        player = await self._find_player(region, nickname)
        return await self.build_ship_profile(
            region,
            player.account_id,
            ship_query,
            fallback_nickname=player.nickname,
        )

    async def _ensure_ship_icons(
        self, metadata: dict[int, ShipMeta], ship_ids: list[int]
    ) -> dict[int, str]:
        directory = self._icon_cache_dir
        if directory is None:
            return {}
        try:
            await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
        except OSError:
            return {}

        icons: dict[int, str] = {}

        async def ensure_icon(ship_id: int) -> None:
            target = directory / f"{ship_id}.png"
            try:
                async with self._icon_slots:
                    if await asyncio.to_thread(_has_icon, target):
                        icons[ship_id] = str(target)
                        return
                    meta = metadata.get(ship_id)
                    if not meta or not meta.image_url:
                        return
                    url = urlsplit(meta.image_url)
                    if url.scheme != "https" or not url.hostname:
                        return
                    if not hasattr(self._wg, "download_image"):
                        return
                    data = await self._wg.download_image(meta.image_url)
                    if data:
                        await asyncio.to_thread(_write_icon, target, data)
                        icons[ship_id] = str(target)
            except Exception:
                # An unavailable icon must not discard the ship's record.
                return

        await asyncio.gather(*(ensure_icon(i) for i in dict.fromkeys(ship_ids)))
        return icons

    async def build_records_report(
        self,
        region: Region,
        account_id: int,
        metric: RecordMetric,
        top_n: int,
        *,
        fallback_nickname: str = "",
        filters: RecordFilter | None = None,
    ) -> RecordsReport:
        # Fetch account overview and ship stats concurrently to shave ~2s per query.
        account_info, ships = await asyncio.gather(
            self._wg.get_account_info(region, account_id),
            self._wg.get_ships_stats(region, account_id),
        )
        if account_info.get("hidden_profile") is True:
            raise HiddenProfileError("该玩家隐藏了游戏战绩，官方 API 无法查询。")

        pvp = (account_info.get("statistics") or {}).get("pvp") or {}
        battles = int(pvp.get("battles") or 0)
        wins = int(pvp.get("wins") or 0)
        win_rate = wins * 100.0 / battles if battles > 0 else 0.0
        field = metric.api_field
        convert_xp = metric is RecordMetric.XP and self._xp_mode == "base_165"

        def record_value(value: int) -> int:
            return int(round(value / 1.65)) if convert_xp else value

        best = pvp.get(field)
        account_best = record_value(int(best)) if best is not None else None

        records: list[_ShipRecord] = []
        for ship in ships:
            stats = ship.get("pvp") or {}
            ship_battles = int(stats.get("battles") or 0)
            value = int(stats.get(field) or 0)
            if ship_battles > 0 and value > 0:
                records.append(
                    _ShipRecord(int(ship["ship_id"]), record_value(value), ship_battles)
                )

        if not records:
            raise NoBattleDataError("该玩家暂无随机战有效纪录，无法生成榜单。")

        active_filter = filters or RecordFilter()
        top_n = _clamp_top_n(top_n)
        records.sort(key=lambda row: (-row.value, -row.battles, row.ship_id))

        if active_filter.is_empty:
            selected = records[:top_n]
            ship_ids = [row.ship_id for row in selected]
            metadata = await self._resolve_meta(region, ship_ids)
            total_ships = len(records)
            filter_desc = ""
        else:
            all_ids = [row.ship_id for row in records]
            metadata = await self._resolve_meta(region, all_ids)
            filtered = [
                row for row in records if active_filter.matches(metadata.get(row.ship_id))
            ]
            filter_desc = active_filter.describe()
            if not filtered:
                raise NoBattleDataError(
                    f"该玩家在「{filter_desc}」筛选条件下暂无随机战有效纪录。"
                )
            selected = filtered[:top_n]
            ship_ids = [row.ship_id for row in selected]
            total_ships = len(filtered)

        icons = await self._ensure_ship_icons(metadata, ship_ids)
        rows = []
        for rank, record in enumerate(selected, start=1):
            meta = metadata.get(record.ship_id)
            rows.append(
                ShipRecordRow(
                    rank=rank,
                    ship_id=record.ship_id,
                    ship_name=meta.name if meta else f"#{record.ship_id}",
                    tier=meta.tier if meta else None,
                    ship_type=meta.ship_type if meta else None,
                    nation=meta.nation if meta else None,
                    is_premium=meta.is_premium if meta else False,
                    is_special=meta.is_special if meta else False,
                    icon_path=icons.get(record.ship_id),
                    value=record.value,
                    battles=record.battles,
                )
            )

        return RecordsReport(
            nickname=account_info.get("nickname") or fallback_nickname,
            account_id=account_id,
            region=region,
            metric=metric,
            top_n=top_n,
            battles=battles,
            wins=wins,
            win_rate=win_rate,
            total_ships=total_ships,
            account_best=account_best,
            xp_mode=self._xp_mode,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
            rows=rows,
            filter_desc=filter_desc,
        )

    async def build_ship_profile(
        self,
        region: Region,
        account_id: int,
        ship_query: str,
        *,
        fallback_nickname: str = "",
    ) -> ShipProfileReport:
        """Build a full 6-metric peak record & career profile for one specific ship."""
        query = ship_query.strip()
        if not query:
            raise WoWSError("请填写要查询的战舰名称，例如：/wws me 船 猫鲨")

        account_info, ships = await asyncio.gather(
            self._wg.get_account_info(region, account_id),
            self._wg.get_ships_stats(region, account_id),
        )
        if account_info.get("hidden_profile") is True:
            raise HiddenProfileError("该玩家隐藏了游戏战绩，官方 API 无法查询。")

        stat_by_id: dict[int, dict] = {}
        for row in ships:
            pvp = row.get("pvp") or {}
            if int(pvp.get("battles") or 0) > 0 and row.get("ship_id"):
                stat_by_id[int(row["ship_id"])] = pvp
        if not stat_by_id:
            raise NoBattleDataError("该玩家暂无随机战有效纪录。")

        metadata = await self._resolve_meta(region, list(stat_by_id))
        q_fold = query.casefold()
        q_norm = _norm_ship_key(query)

        exact: list[ShipMeta] = []
        partial: list[ShipMeta] = []
        for sid, meta in metadata.items():
            if sid not in stat_by_id:
                continue
            name_fold = meta.name.casefold()
            name_norm = _norm_ship_key(meta.name)
            if name_fold == q_fold or (q_norm and name_norm == q_norm) or str(sid) == query:
                exact.append(meta)
            elif q_fold in name_fold or (q_norm and q_norm in name_norm):
                partial.append(meta)

        if len(exact) == 1:
            chosen = exact[0]
        elif len(exact) > 1:
            exact.sort(key=lambda m: (-(m.tier or 0), m.ship_id))
            chosen = exact[0]
        elif len(partial) == 1:
            chosen = partial[0]
        elif len(partial) > 1:
            partial.sort(key=lambda m: (len(m.name), -(m.tier or 0), m.ship_id))
            candidates = "、".join(m.name for m in partial[:6])
            raise WoWSError(
                f"找到多艘匹配战舰：{candidates}，请输入更完整的船名。"
            )
        else:
            raise WoWSError(
                f"该玩家随机战记录中未找到「{query}」，请检查船名或确认该船已有随机战出战记录。"
            )

        pvp = stat_by_id[chosen.ship_id]
        battles = int(pvp.get("battles") or 0)
        wins = int(pvp.get("wins") or 0)
        survived = int(pvp.get("survived_battles") or 0)
        win_rate = wins * 100.0 / battles if battles > 0 else 0.0
        survival_rate = survived * 100.0 / battles if battles > 0 else 0.0
        avg_damage = int(round(int(pvp.get("damage_dealt") or 0) / battles)) if battles > 0 else 0
        avg_xp = int(round(int(pvp.get("xp") or 0) / battles)) if battles > 0 else 0
        avg_frags = round(int(pvp.get("frags") or 0) / battles, 2) if battles > 0 else 0.0
        total_agro_sum = int(pvp.get("art_agro") or 0) + int(pvp.get("torpedo_agro") or 0)
        avg_agro = int(round(total_agro_sum / battles)) if battles > 0 else 0

        mb = pvp.get("main_battery") or {}
        mb_shots = int(mb.get("shots") or 0)
        mb_hits = int(mb.get("hits") or 0)
        hit_rate = round(mb_hits * 100.0 / mb_shots, 1) if mb_shots > 0 else None

        raw_max_xp = int(pvp.get("max_xp") or 0)
        max_xp = int(round(raw_max_xp / 1.65)) if self._xp_mode == "base_165" else raw_max_xp

        icons = await self._ensure_ship_icons({chosen.ship_id: chosen}, [chosen.ship_id])
        return ShipProfileReport(
            nickname=account_info.get("nickname") or fallback_nickname,
            account_id=account_id,
            region=region,
            ship_id=chosen.ship_id,
            ship_name=chosen.name,
            tier=chosen.tier,
            ship_type=chosen.ship_type,
            nation=chosen.nation,
            is_premium=chosen.is_premium,
            is_special=chosen.is_special,
            icon_path=icons.get(chosen.ship_id),
            battles=battles,
            wins=wins,
            survived_battles=survived,
            win_rate=win_rate,
            survival_rate=survival_rate,
            avg_damage=avg_damage,
            avg_xp=avg_xp,
            avg_frags=avg_frags,
            avg_agro=avg_agro,
            main_battery_hit_rate=hit_rate,
            max_damage=int(pvp.get("max_damage_dealt") or 0),
            max_xp=max_xp,
            max_frags=int(pvp.get("max_frags_battle") or 0),
            max_planes=int(pvp.get("max_planes_killed") or 0),
            max_spotted=int(pvp.get("max_ships_spotted") or 0),
            max_agro=int(pvp.get("max_total_agro") or 0),
            xp_mode=self._xp_mode,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        )
