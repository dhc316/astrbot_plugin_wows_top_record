"""Region-specific ship encyclopedia cache with per-ship expiration."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeAlias

from .binding_store import _read_json, _save_json
from .models import Region, ShipMeta

_Cache: TypeAlias = dict[str, dict[int, tuple[float, ShipMeta]]]
_VortexNames: TypeAlias = dict[str, tuple[float, dict[int, str]]]
_Fetcher: TypeAlias = Callable[[Region, list[int]], Awaitable[dict[int, ShipMeta]]]
_VORTEX_KEY = "_vortex_zh_sg"
_REGION_VALUES = frozenset(region.value for region in Region)


def _read_vortex_names(data: object, now: float) -> _VortexNames:
    result: _VortexNames = {}
    if not isinstance(data, dict):
        return result
    for region in Region:
        entry = data.get(region.value)
        if region.is_lesta or not isinstance(entry, dict):
            continue
        timestamp = entry.get("fetched_at")
        raw_names = entry.get("names")
        if type(timestamp) not in (int, float) or not 0 < timestamp <= now:
            continue
        if not isinstance(raw_names, dict):
            continue
        names: dict[int, str] = {}
        for key, name in raw_names.items():
            if not isinstance(name, str) or not name.strip():
                continue
            try:
                names[int(key)] = name
            except ValueError:
                continue
        if names:
            result[region.value] = (float(timestamp), names)
    return result


def _read_cache(path: Path) -> tuple[_Cache, _VortexNames]:
    cache: _Cache = {}
    now = time.time()
    data = _read_json(path)
    vortex_names = _read_vortex_names(data.pop(_VORTEX_KEY, None), now)
    for region, entries in data.items():
        if region not in _REGION_VALUES or not isinstance(entries, dict):
            continue
        ships: dict[int, tuple[float, ShipMeta]] = {}
        for key, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            timestamp = entry.get("fetched_at")
            if not isinstance(timestamp, (float, int)) or not 0 < timestamp <= now:
                continue
            meta = entry.get("meta")
            if not isinstance(meta, dict):
                continue
            try:
                ship = ShipMeta(**meta)
            except TypeError:
                continue
            if type(ship.ship_id) is not int or str(ship.ship_id) != key:
                continue
            if not isinstance(ship.name, str) or not ship.name.strip():
                continue
            if ship.tier is not None and type(ship.tier) is not int:
                continue
            if not isinstance(ship.ship_type, str | None):
                continue
            if not isinstance(ship.nation, str | None):
                continue
            if not isinstance(ship.is_premium, bool):
                continue
            if not isinstance(ship.is_special, bool):
                continue
            if not isinstance(ship.image_url, str | None):
                continue
            ships[ship.ship_id] = (float(timestamp), ship)
        cache[region] = ships
    return cache, vortex_names


class ShipMetaCache:
    def __init__(self, cache_path: Path, ttl_hours: int = 24) -> None:
        self._path = cache_path
        self._ttl_seconds = min(720, max(1, ttl_hours)) * 3600
        self._lock = asyncio.Lock()
        self._vortex_locks: dict[str, asyncio.Lock] = {}
        self._cache: _Cache = {}
        self._vortex_names: _VortexNames = {}
        self._loaded = False

    def _region_vortex_lock(self, region: Region) -> asyncio.Lock:
        lock = self._vortex_locks.get(region.value)
        if lock is None:
            lock = asyncio.Lock()
            self._vortex_locks[region.value] = lock
        return lock

    async def _load_locked(self) -> None:
        self._cache, self._vortex_names = await asyncio.to_thread(_read_cache, self._path)
        self._loaded = True

    async def load(self) -> None:
        async with self._lock:
            await self._load_locked()

    async def _commit(self, updated: _Cache, vortex_names: _VortexNames) -> None:
        data: dict[str, object] = {
            region: {
                ship_id: {"fetched_at": timestamp, "meta": meta}
                for ship_id, (timestamp, meta) in entries.items()
            }
            for region, entries in updated.items()
        }
        if vortex_names:
            data[_VORTEX_KEY] = {
                region: {"fetched_at": timestamp, "names": names}
                for region, (timestamp, names) in vortex_names.items()
            }
        self._loaded = False
        await _save_json(self._path, data)
        self._cache = updated
        self._vortex_names = vortex_names
        self._loaded = True

    async def resolve(
        self,
        region: Region,
        ship_ids: list[int],
        fetcher: _Fetcher,
        *,
        name_override_fetcher: Callable[[Region], Awaitable[dict[int, str]]] | None = None,
    ) -> dict[int, ShipMeta]:
        if not ship_ids:
            return {}

        # Refresh optional zh_sg names before taking _lock so lock order is strictly
        # _vortex_lock -> _lock everywhere (deadlock-free & deduplicated across pre-warm).
        if name_override_fetcher is not None and not region.is_lesta:
            await self.warm_name_overrides(region, name_override_fetcher)

        # Hold the lock across the fetch so overlapping requests share the result.
        async with self._lock:
            if not self._loaded:
                await self._load_locked()

            entries = self._cache.get(region.value, {})
            now = time.time()
            resolved: dict[int, ShipMeta] = {}
            missing: list[int] = []
            for ship_id in dict.fromkeys(ship_ids):
                entry = entries.get(ship_id)
                if entry is not None and 0 <= now - entry[0] < self._ttl_seconds:
                    resolved[ship_id] = entry[1]
                else:
                    missing.append(ship_id)

            cache = self._cache
            if missing:
                fetched = await fetcher(region, missing)
                fetched_at = time.time()
                updated = entries.copy()
                for ship_id in missing:
                    meta = fetched.get(ship_id)
                    if meta is None or meta.ship_id != ship_id:
                        # Retired ships may be absent from the encyclopedia.
                        updated.pop(ship_id, None)
                        continue
                    updated[ship_id] = (fetched_at, meta)
                    resolved[ship_id] = meta
                if updated != entries:
                    cache = {**cache, region.value: updated}

            if name_override_fetcher is not None and not region.is_lesta:
                cached = self._vortex_names.get(region.value)
                # Never write localized names into the original PAPI metadata.
                if cached is not None:
                    for ship_id, meta in resolved.items():
                        if name := cached[1].get(ship_id):
                            resolved[ship_id] = replace(meta, name=name)

            if cache is not self._cache:
                await self._commit(cache, self._vortex_names)
            return resolved

    async def warm_name_overrides(
        self,
        region: Region,
        name_override_fetcher: Callable[[Region], Awaitable[dict[int, str]]],
    ) -> int:
        """Pre-warm Vortex zh_sg names in the background without blocking or duplicating fetches."""
        if region.is_lesta:
            return 0
        async with self._region_vortex_lock(region):
            async with self._lock:
                if not self._loaded:
                    await self._load_locked()
                cached = self._vortex_names.get(region.value)
                now = time.time()
                if cached is not None and 0 <= now - cached[0] < self._ttl_seconds:
                    return len(cached[1])
            fetched_names = await name_override_fetcher(region)
            if not fetched_names:
                return 0
            async with self._lock:
                if not self._loaded:
                    await self._load_locked()
                vortex_names = {
                    **self._vortex_names,
                    region.value: (time.time(), fetched_names),
                }
                await self._commit(self._cache, vortex_names)
            return len(fetched_names)
