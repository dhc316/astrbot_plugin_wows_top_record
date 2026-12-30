"""AstrBot entry point for WoWS single-ship records (compatible with AstrBot v3.4+ & v4.x)."""

from __future__ import annotations

import asyncio
import base64
import re
import shutil
import tempfile
import time
import warnings
from pathlib import Path

import astrbot.api.message_components as Comp
from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

try:
    from astrbot.api import AstrBotConfig
except ImportError:
    AstrBotConfig = dict  # type: ignore[assignment,misc]

try:
    from astrbot.api.star import StarTools
except ImportError:
    StarTools = None  # type: ignore[assignment]

try:
    from astrbot.api.star import register as _astrbot_register
except ImportError:
    _astrbot_register = None

from .core.binding_store import BindingStore
from .core.models import Region, WoWSError
from .core.records_service import RecordsService, parse_wws_command
from .core.ship_cache import ShipMetaCache
from .core.wg_client import WGClient
from .ui import (
    format_records_text,
    format_ship_profile_text,
    render_help_card,
    render_records_card,
    render_ship_profile_card,
)

PLUGIN_NAME = "astrbot_plugin_wows_top_record"
LEGACY_PLUGIN_NAME = "astrbot_plugin_wows_wws"
PLUGIN_REPO = "https://github.com/dhc316/astrbot_plugin_wows_top_record"
PLUGIN_DESC = (
    "查询战舰世界账号单船历史最高纪录（TOP 1–20，支持等级/舰种/系别筛选）与单船六维巅峰档案，"
    "直连官方 API 并展示亚服原版中文船名与战舰图鉴；每艘船最多收录一条纪录。"
)
PLUGIN_VERSION = "2.1.0"
_HELP_TEXT = (
    "/wws <服务器> <昵称> <指标> [数量] [筛选]\n"
    "/wws 绑定 <服务器> <昵称> 或 /wws 解绑\n"
    "/wws me <指标> [数量] [筛选]\n"
    "/wws me 船 <船名> 或 /wws <服务器> <昵称> 船 <船名>\n"
    "服务器：亚服、欧服、美服、俄服\n"
    "指标：伤害、经验、击沉、击落、点亮、潜在伤害；数量：1–20\n"
    "筛选：T8/T8-T10/超战 · 战列/巡洋/驱逐/航母/潜艇 · 日系/美系等"
)


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _bounded_int(value: object, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return default
    try:
        return max(low, min(high, int(value)))
    except ValueError:
        return default


def _sender_id(event: AstrMessageEvent) -> str:
    sender_id = event.get_sender_id()
    if not sender_id:
        raise WoWSError("无法识别发送者，请在支持用户身份的平台使用账号绑定功能。")
    return sender_id


def _needs_legacy_register() -> bool:
    """Apply @register only on AstrBot <= v3.5.19 (v3.5.20+ / v4.x auto-discovers Star)."""
    try:
        from astrbot import __version__ as ver

        parts = tuple(int(p) for p in re.findall(r"\d+", str(ver))[:3])
        return len(parts) >= 2 and parts <= (3, 5, 19)
    except Exception:
        return True


def _compat_register(name: str, author: str, desc: str, version: str, repo: str = ""):
    if _astrbot_register is not None and _needs_legacy_register():
        def _apply(cls):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                if repo:
                    return _astrbot_register(name, author, desc, version, repo)(cls)
                return _astrbot_register(name, author, desc, version)(cls)
        return _apply
    return lambda cls: cls


def _migrate_legacy_data(new_dir: Path) -> None:
    """Smoothly copy bindings/cache once from legacy astrbot_plugin_wows_wws if present."""
    try:
        legacy_dir = new_dir.parent / LEGACY_PLUGIN_NAME
        if legacy_dir == new_dir or not legacy_dir.is_dir():
            return
        new_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("bindings.json", "ship_meta_cache.json"):
            src = legacy_dir / fname
            dst = new_dir / fname
            if src.is_file() and not dst.exists():
                shutil.copy2(src, dst)
    except OSError:
        pass


def _resolve_data_dir(plugin_name: str) -> Path:
    """Support AstrBot v4 StarTools.get_data_dir(name), v3.5 no-arg, and v3.4 fallback."""
    resolved: Path | None = None
    if StarTools is not None and hasattr(StarTools, "get_data_dir"):
        try:
            resolved = Path(StarTools.get_data_dir(plugin_name))
        except TypeError:
            try:
                resolved = Path(StarTools.get_data_dir())
            except Exception:
                pass
        except Exception:
            pass
    if resolved is None:
        resolved = Path("data") / "plugin_data" / plugin_name
        resolved.mkdir(parents=True, exist_ok=True)
    _migrate_legacy_data(resolved)
    return resolved


def _image_component(png: bytes, cache_dir: Path):
    """Send PNG bytes across AstrBot v4.x (fromBytes) and older v3.x (fromBase64/fromFileSystem)."""
    if hasattr(Comp.Image, "fromBytes"):
        return Comp.Image.fromBytes(png)
    if hasattr(Comp.Image, "fromBase64"):
        return Comp.Image.fromBase64(base64.b64encode(png).decode("ascii"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache_dir, prefix="card-", suffix=".png", delete=False) as fp:
        fp.write(png)
        path = fp.name
    # Bound temporary fallback card files on older AstrBot v3.4 installs.
    try:
        files = sorted(cache_dir.glob("card-*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
        now = time.time()
        for old in files[64:]:
            if now - old.stat().st_mtime > 600:
                old.unlink(missing_ok=True)
    except OSError:
        pass
    return Comp.Image.fromFileSystem(path)


def _event_text(event: AstrMessageEvent) -> str:
    msg = getattr(event, "message_str", None)
    if isinstance(msg, str) and msg.strip():
        return msg
    if hasattr(event, "get_message_str"):
        return str(event.get_message_str() or "")
    return ""


def _stop_event(event: AstrMessageEvent) -> None:
    if hasattr(event, "stop_event"):
        event.stop_event()


@_compat_register(
    PLUGIN_NAME,
    "dhc316",
    PLUGIN_DESC,
    PLUGIN_VERSION,
    PLUGIN_REPO,
)
class WoWSRecordsPlugin(Star):
    _query_timeout = 90

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        settings = config or {}
        self._default_top_n = _bounded_int(settings.get("default_top_n"), 10, 1, 20)
        xp_mode = _text(settings.get("xp_display_mode"))
        result_style = _text(settings.get("result_style")).casefold()
        self._result_style = "text" if result_style == "text" else "image"
        ttl_hours = _bounded_int(settings.get("ship_cache_ttl_hours"), 24, 1, 720)
        val = settings.get("use_zh_sg_names")
        use_zh_sg = val if isinstance(val, bool) else True
        self._use_zh_sg = use_zh_sg
        self._warm_task: asyncio.Task[None] | None = None
        self._initialized = False
        self._init_lock: asyncio.Lock | None = None
        timeout = _bounded_int(settings.get("request_timeout_sec"), 30, 5, 120)

        data_dir = _resolve_data_dir(PLUGIN_NAME)
        self._data_dir = data_dir
        self._client = WGClient(
            application_id=_text(settings.get("application_id")),
            lesta_application_id=_text(settings.get("lesta_application_id")),
            timeout_sec=timeout,
        )
        self._ship_cache = ShipMetaCache(
            data_dir / "ship_meta_cache.json", ttl_hours=ttl_hours
        )
        self._binding_store = BindingStore(data_dir / "bindings.json")
        self._service = RecordsService(
            self._client,
            self._ship_cache,
            self._binding_store,
            xp_mode="raw" if xp_mode == "raw" else "base_165",
            default_top_n=self._default_top_n,
            icon_cache_dir=data_dir / "ship_icons",
            use_zh_sg_names=use_zh_sg,
        )

    async def _warm_asia_names(self) -> None:
        try:
            await asyncio.sleep(2.0)
            count = await self._ship_cache.warm_name_overrides(
                Region.ASIA, self._client.get_vortex_zh_sg_names
            )
            if count:
                logger.info("WoWS zh_sg 亚服原版船名缓存就绪：%d 艘", count)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            logger.warning("WoWS zh_sg 船名预热跳过：%s", type(err).__name__)

    async def _ensure_initialized(self) -> None:
        """Lazily initialize on older AstrBot v3.x releases that do not call initialize()."""
        if self._initialized:
            return
        if self._init_lock is None:
            self._init_lock = asyncio.Lock()
        async with self._init_lock:
            if not self._initialized:
                await self.initialize()

    async def initialize(self) -> None:
        if self._initialized:
            return
        try:
            await self._client.start()
            await self._ship_cache.load()
            await self._binding_store.load()
            if self._use_zh_sg:
                self._warm_task = asyncio.create_task(self._warm_asia_names())
            self._initialized = True
        except (Exception, asyncio.CancelledError):
            await self._client.close()
            raise

    async def terminate(self) -> None:
        self._initialized = False
        if self._warm_task is not None and not self._warm_task.done():
            self._warm_task.cancel()
            try:
                await self._warm_task
            except (asyncio.CancelledError, Exception):
                pass
        self._warm_task = None
        await self._client.close()

    @filter.command("wws", alias={"wows"})
    async def wws_command(self, event: AstrMessageEvent):
        """查询战舰世界单船纪录，或管理账号绑定。"""
        _stop_event(event)
        try:
            await self._ensure_initialized()
            parsed = parse_wws_command(
                _event_text(event), default_top_n=self._default_top_n
            )
            if parsed.action == "invalid":
                yield event.plain_result(parsed.error_message or "请发送 /wws 帮助 查看用法。")
                return

            if parsed.action == "help":
                if self._result_style == "text":
                    yield event.plain_result(_HELP_TEXT)
                    return
                try:
                    png = await asyncio.to_thread(render_help_card, PLUGIN_VERSION)
                    img_comp = _image_component(png, self._data_dir / "cards")
                except Exception as err:
                    logger.error("WoWS 帮助卡片生成失败：%s", type(err).__name__)
                    yield event.plain_result(_HELP_TEXT)
                    return
                yield event.chain_result([img_comp])
                return

            if parsed.action == "bind":
                assert parsed.region is not None and parsed.nickname is not None
                binding = await asyncio.wait_for(
                    self._service.bind_player(
                        _sender_id(event), parsed.region, parsed.nickname
                    ),
                    timeout=self._query_timeout,
                )
                yield event.plain_result(
                    f"绑定成功：{binding.region.cn_name} {binding.nickname}。"
                    "发送 /wws me 伤害 查看纪录，或 /wws me 船 <船名> 查看单船档案。"
                )
                return

            if parsed.action == "unbind":
                removed = await self._service.unbind_player(_sender_id(event))
                yield event.plain_result(
                    "已解除战舰世界账号绑定。" if removed else "你尚未绑定战舰世界账号。"
                )
                return

            if parsed.action in {"ship_me", "ship_player"}:
                assert parsed.ship_query is not None
                if parsed.action == "ship_me":
                    profile_coro = self._service.query_bound_ship_profile(
                        _sender_id(event), parsed.ship_query
                    )
                else:
                    assert parsed.region is not None and parsed.nickname is not None
                    profile_coro = self._service.query_player_ship_profile(
                        parsed.region, parsed.nickname, parsed.ship_query
                    )
                profile = await asyncio.wait_for(profile_coro, timeout=self._query_timeout)
                if self._result_style == "text":
                    yield event.plain_result(format_ship_profile_text(profile))
                    return
                try:
                    png = await asyncio.to_thread(render_ship_profile_card, profile)
                    img_comp = _image_component(png, self._data_dir / "cards")
                except Exception as err:
                    logger.error("WoWS 单船档案卡生成失败，降级为文本：%s", type(err).__name__)
                    yield event.plain_result(format_ship_profile_text(profile))
                    return
                yield event.chain_result([img_comp])
                return

            assert parsed.metric is not None
            if parsed.action == "query_me":
                query = self._service.query_bound_records(
                    _sender_id(event),
                    parsed.metric,
                    parsed.top_n,
                    filters=parsed.filters,
                )
            else:
                assert parsed.action == "query_player"
                assert parsed.region is not None and parsed.nickname is not None
                query = self._service.query_player_records(
                    parsed.region,
                    parsed.nickname,
                    parsed.metric,
                    parsed.top_n,
                    filters=parsed.filters,
                )
            report = await asyncio.wait_for(query, timeout=self._query_timeout)
            if self._result_style == "text":
                yield event.plain_result(format_records_text(report))
                return
            try:
                png = await asyncio.to_thread(render_records_card, report)
                img_comp = _image_component(png, self._data_dir / "cards")
            except Exception as err:
                logger.error("WoWS 纪录卡片生成失败，降级为文本：%s", type(err).__name__)
                yield event.plain_result(format_records_text(report))
                return
            yield event.chain_result([img_comp])
        except WoWSError as err:
            yield event.plain_result(err.message)
        except (asyncio.TimeoutError, TimeoutError):
            yield event.plain_result("战舰世界请求超时，请稍后重试。")
        except Exception as err:
            # Exception messages and tracebacks may include authenticated URLs.
            logger.error("WoWS 命令处理失败：%s", type(err).__name__)
            yield event.plain_result("处理战舰世界命令时出错，请稍后重试。")
