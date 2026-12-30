"""Asynchronous Wargaming and Lesta public API client."""

import asyncio
import math
import os
import time
from typing import Any

import aiohttp

from .models import ConfigMissingError, PlayerSummary, Region, ShipMeta, WGAPIError

_RETRY_HTTP = frozenset({429, 500, 502, 503, 504})
_VORTEX_TLDS = {Region.ASIA: "asia", Region.EU: "eu", Region.NA: "com"}
_SHIP_FIELDS = "ship_id,name,nation,tier,type,is_premium,is_special,images"
_MAX_IMAGE_BYTES = 2 * 1024 * 1024
_INVALID_RESPONSE = "战舰世界接口返回了无法识别的数据，请稍后重试。"


def _image_url(images: object) -> str | None:
    if isinstance(images, dict):
        for size in ("medium", "small"):
            url = images.get(size)
            if isinstance(url, str) and url.startswith("https://"):
                return url
    return None


class WGClient:
    def __init__(
        self,
        application_id: str = "",
        lesta_application_id: str = "",
        *,
        max_rps: float = 5.0,
        timeout_sec: float = 30.0,
        max_retries: int = 2,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        if not math.isfinite(max_rps) or max_rps <= 0:
            raise ValueError("max_rps must be positive and finite")
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")

        self._wg_id = application_id.strip() or os.getenv("WOWS_WG_APP_ID", "").strip()
        self._lesta_id = (
            lesta_application_id.strip() or os.getenv("WOWS_LESTA_APP_ID", "").strip()
        )
        self._session = session
        self._owns_session = session is None
        self._timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self._max_retries = max_retries
        self._interval = 1.0 / max_rps
        self._next_request = 0.0
        self._rate_lock = asyncio.Lock()

    async def start(self) -> None:
        if self._owns_session and (self._session is None or self._session.closed):
            self._session = aiohttp.ClientSession(timeout=self._timeout, trust_env=True)

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    def _key_for(self, region: Region) -> str:
        if region.is_lesta:
            if not self._lesta_id:
                raise ConfigMissingError(
                    "查询俄服需要 Lesta 密钥，请配置 lesta_application_id "
                    "或环境变量 WOWS_LESTA_APP_ID。"
                )
            return self._lesta_id

        if not self._wg_id:
            raise ConfigMissingError(
                f"查询{region.cn_name}需要 WG 密钥，请配置 application_id "
                "或环境变量 WOWS_WG_APP_ID。"
            )
        return self._wg_id

    async def _wait_for_slot(self) -> None:
        async with self._rate_lock:
            delay = self._next_request - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_request = time.monotonic() + self._interval

    def _api_error(self, error: object) -> WGAPIError:
        if not isinstance(error, dict):
            return WGAPIError(message=_INVALID_RESPONSE)

        try:
            code = int(error["code"])
        except (KeyError, TypeError, ValueError, OverflowError):
            code = None

        detail = error.get("message")
        if not isinstance(detail, str):
            detail = None
        elif any(key and key in detail for key in (self._wg_id, self._lesta_id)):
            detail = None

        if code == 407 and detail == "REQUEST_LIMIT_EXCEEDED":
            message = "接口请求过于频繁，请稍后重试。"
        elif code is not None:
            message = f"战舰世界接口请求失败（错误码 {code}）。"
        else:
            message = "战舰世界接口请求失败，请稍后重试。"
        return WGAPIError(code, detail, message=message)

    async def _request(
        self, region: Region, endpoint: str, params: dict[str, Any]
    ) -> Any:
        query = {**params, "application_id": self._key_for(region)}
        await self.start()
        session = self._session
        if session is None or session.closed:
            raise WGAPIError(message="接口连接已关闭，请稍后重试。")

        url = region.base_url + endpoint
        for attempt in range(self._max_retries + 1):
            await self._wait_for_slot()
            try:
                async with session.get(
                    url, params=query, timeout=self._timeout, allow_redirects=False
                ) as response:
                    status = response.status
                    if not 200 <= status < 300:
                        failure = WGAPIError(
                            code=status,
                            message=f"战舰世界接口请求失败（HTTP {status}）。",
                        )
                        if status not in _RETRY_HTTP:
                            raise failure
                    else:
                        payload = await response.json(content_type=None)
                        if not isinstance(payload, dict):
                            raise WGAPIError(message=_INVALID_RESPONSE)
                        if payload.get("status") == "ok":
                            return payload.get("data")
                        failure = self._api_error(payload.get("error"))
                        if not (
                            failure.code == 407
                            and failure.api_message == "REQUEST_LIMIT_EXCEEDED"
                        ):
                            raise failure
            except (asyncio.TimeoutError, TimeoutError):
                failure = WGAPIError(message="战舰世界接口请求超时，请稍后重试。")
            except aiohttp.ClientError:
                # Transport exceptions may contain the complete request URL.
                failure = WGAPIError(message="无法连接战舰世界接口，请稍后重试。")
            except ValueError:
                raise WGAPIError(message=_INVALID_RESPONSE) from None

            if attempt == self._max_retries:
                raise failure
            await asyncio.sleep(0.5 * 2**attempt)

    async def search_player(self, region: Region, nickname: str) -> list[PlayerSummary]:
        name = nickname.strip()
        modes = ("exact", "startswith") if len(name) >= 3 else ("exact",)
        for mode in modes:
            data = await self._request(
                region,
                "/wows/account/list/",
                {"search": name, "type": mode, "limit": 10},
            )
            if not data:
                continue
            if not isinstance(data, list):
                raise WGAPIError(message=_INVALID_RESPONSE)

            players: list[PlayerSummary] = []
            for row in data:
                if not isinstance(row, dict):
                    continue
                player_name = row.get("nickname")
                if not isinstance(player_name, str) or not player_name.strip():
                    continue
                try:
                    account_id = int(row["account_id"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                players.append(PlayerSummary(account_id, player_name))

            if players:
                target = name.casefold()
                players.sort(key=lambda player: player.nickname.casefold() != target)
                return players[:10]
        return []

    async def get_account_info(
        self, region: Region, account_id: int
    ) -> dict[str, Any]:
        key = str(account_id)
        data = await self._request(region, "/wows/account/info/", {"account_id": key})
        if not isinstance(data, dict):
            raise WGAPIError(message=_INVALID_RESPONSE)
        account = data.get(key)
        if account is None:
            return {}
        if not isinstance(account, dict):
            raise WGAPIError(message=_INVALID_RESPONSE)
        return account

    async def get_ships_stats(
        self, region: Region, account_id: int
    ) -> list[dict[str, Any]]:
        key = str(account_id)
        data = await self._request(region, "/wows/ships/stats/", {"account_id": key})
        if not isinstance(data, dict):
            raise WGAPIError(message=_INVALID_RESPONSE)
        rows = data.get(key)
        if rows is None:
            return []
        if not isinstance(rows, list):
            raise WGAPIError(message=_INVALID_RESPONSE)
        return [row for row in rows if isinstance(row, dict)]

    async def get_ships_encyclopedia(
        self, region: Region, ship_ids: list[int]
    ) -> dict[int, ShipMeta]:
        ships: dict[int, ShipMeta] = {}
        unique_ids = list(dict.fromkeys(ship_ids))
        for start in range(0, len(unique_ids), 100):
            batch = unique_ids[start : start + 100]
            data = await self._request(
                region,
                "/wows/encyclopedia/ships/",
                {
                    "ship_id": ",".join(map(str, batch)),
                    "language": "zh-cn",
                    "fields": _SHIP_FIELDS,
                },
            )
            if not isinstance(data, dict):
                raise WGAPIError(message=_INVALID_RESPONSE)

            for ship_id in batch:
                row = data.get(str(ship_id))
                if not isinstance(row, dict):
                    continue
                name = row.get("name")
                if not isinstance(name, str) or not name.strip():
                    continue
                tier = row.get("tier")
                ship_type = row.get("type")
                nation = row.get("nation")
                ships[ship_id] = ShipMeta(
                    ship_id=ship_id,
                    name=name,
                    tier=tier if isinstance(tier, int) else None,
                    ship_type=ship_type if isinstance(ship_type, str) else None,
                    nation=nation if isinstance(nation, str) else None,
                    is_premium=row.get("is_premium") is True,
                    is_special=row.get("is_special") is True,
                    image_url=_image_url(row.get("images")),
                )
        return ships

    async def get_vortex_zh_sg_names(self, region: Region) -> dict[int, str]:
        """Fetch optional localized ship names without sending API credentials."""
        if region.is_lesta:
            return {}

        url = (
            f"https://vortex.worldofwarships.{_VORTEX_TLDS[region]}"
            "/api/encyclopedia/zh-sg/vehicles/"
        )
        try:
            await self.start()
            session = self._session
            if session is None or session.closed:
                return {}
            async with session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=35),
                headers={"Accept-Encoding": "gzip, deflate"},
                allow_redirects=True,
            ) as response:
                if not 200 <= response.status < 300:
                    return {}
                payload = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, TimeoutError, ValueError, RecursionError):
            return {}

        vehicles = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(vehicles, dict):
            return {}

        names: dict[int, str] = {}
        for key, vehicle in vehicles.items():
            if not isinstance(vehicle, dict):
                continue
            try:
                ship_id = int(key)
            except (TypeError, ValueError, OverflowError):
                continue
            localization = vehicle.get("localization")
            if not isinstance(localization, dict):
                continue
            for field in ("mark", "shortmark"):
                mark = localization.get(field)
                name = mark.get("zh_sg") if isinstance(mark, dict) else None
                if not isinstance(name, str):
                    continue
                name = name.replace("\xa0", " ").strip()
                if name:
                    names[ship_id] = name
                    break
        return names

    async def download_image(self, url: str) -> bytes | None:
        """Fetch an optional ship icon without sending API credentials."""
        if not isinstance(url, str) or not url.startswith("https://"):
            return None

        try:
            await self.start()
            session = self._session
            if session is None or session.closed:
                return None
            timeout = aiohttp.ClientTimeout(total=min(15.0, self._timeout.total or 15.0))
            async with session.get(url, timeout=timeout, allow_redirects=True) as response:
                if not 200 <= response.status < 300:
                    return None
                data = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    if len(data) + len(chunk) > _MAX_IMAGE_BYTES:
                        return None
                    data.extend(chunk)
                return bytes(data) if data else None
        except Exception:
            # Icon failures must not interrupt a records query.
            return None
