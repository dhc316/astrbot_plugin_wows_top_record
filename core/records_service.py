"""Parse WoWS commands and assemble ranked random-battle records."""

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
    RecordMetric,
    RecordsReport,
    Region,
    ShipMeta,
    ShipRecordRow,
    WoWSError,
)
from .ship_cache import ShipMetaCache
from .wg_client import WGClient


_PREFIXES = {"wws", "/wws", "//wws", "wows", "/wows", "//wows"}


def _clamp_top_n(value: int) -> int:
    return max(1, min(value, 20))


def _invalid(message: str) -> ParsedCommand:
    return ParsedCommand(action="invalid", error_message=message)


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
        if len(args) not in (1, 2):
            return _invalid("查询格式：/wws me <指标> [数量]")
        region = None
        nickname = None
    else:
        region = Region.from_alias(command)
        if region is None:
            return _invalid("无法识别命令或服务器，请发送 /wws 帮助 查看用法。")
        if len(args) not in (2, 3):
            return _invalid("查询格式：/wws <服务器> <昵称> <指标> [数量]")
        nickname, args = args[0], args[1:]

    metric = RecordMetric.from_alias(args[0])
    if metric is None:
        return _invalid("未知指标，请使用伤害、经验、击沉、击落、点亮或潜在伤害。")

    top_n = default_top_n
    if len(args) == 2:
        if not re.fullmatch(r"[+-]?[0-9]+", args[1]):
            return _invalid("榜单数量必须是整数，例如：/wws me 伤害 10")
        try:
            top_n = int(args[1])
        except ValueError:
            return _invalid("榜单数量过长，请输入 1 到 20 之间的整数。")
    return ParsedCommand(
        action="query_me" if region is None else "query_player",
        region=region,
        nickname=nickname,
        metric=metric,
        top_n=_clamp_top_n(top_n),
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
        self, user_id: str, metric: RecordMetric, top_n: int | None = None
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
        )

    async def query_player_records(
        self,
        region: Region,
        nickname: str,
        metric: RecordMetric,
        top_n: int | None = None,
    ) -> RecordsReport:
        player = await self._find_player(region, nickname)
        return await self.build_records_report(
            region,
            player.account_id,
            metric,
            self._default_top_n if top_n is None else top_n,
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
    ) -> RecordsReport:
        account_info = await self._wg.get_account_info(region, account_id)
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

        ships = await self._wg.get_ships_stats(region, account_id)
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
        records.sort(key=lambda row: (-row.value, -row.battles, row.ship_id))
        top_n = _clamp_top_n(top_n)
        selected = records[:top_n]
        ship_ids = [row.ship_id for row in selected]
        vortex_fetcher = (
            getattr(self._wg, "get_vortex_zh_sg_names", None)
            if self._use_zh_sg_names
            else None
        )
        if vortex_fetcher is not None:
            metadata = await self._ship_cache.resolve(
                region,
                ship_ids,
                self._wg.get_ships_encyclopedia,
                name_override_fetcher=vortex_fetcher,
            )
        else:
            metadata = await self._ship_cache.resolve(
                region, ship_ids, self._wg.get_ships_encyclopedia
            )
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
            total_ships=len(records),
            account_best=account_best,
            xp_mode=self._xp_mode,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
            rows=rows,
        )
