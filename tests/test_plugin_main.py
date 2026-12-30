import os
import sys
import tempfile
import unittest
from importlib import import_module
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch, sentinel

from PIL import Image


def astrbot_stubs():
    """Supply only the AstrBot imports used by main.py, not plugin logic."""

    class Star:
        def __init__(self, context):
            self.context = context

    astrbot = ModuleType("astrbot")
    api = astrbot.api = ModuleType("astrbot.api")
    api.AstrBotConfig = dict
    api.logger = Mock()

    event = api.event = ModuleType("astrbot.api.event")
    event.AstrMessageEvent = object
    event.filter = SimpleNamespace(command=lambda name, **kwargs: lambda fn: fn)

    star = api.star = ModuleType("astrbot.api.star")
    star.Context = object
    star.Star = Star
    star.StarTools = SimpleNamespace(get_data_dir=Mock())

    components = api.message_components = ModuleType("astrbot.api.message_components")
    components.Image = SimpleNamespace(fromBytes=Mock())
    return {m.__name__: m for m in (astrbot, api, event, star, components)}


class PluginMainTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # The plugin root is a namespace package. Keep its relative imports
        # together without changing sys.path or mixing in top-level core types.
        package = ModuleType("_wws_test_plugin")
        package.__path__ = [str(Path(__file__).resolve().parents[1])]
        modules = {package.__name__: package}
        # AstrBot creates its config and database during import. A source
        # checkout may be on PYTHONPATH without all its runtime dependencies.
        root = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.enterClassContext(patch.dict(os.environ, ASTRBOT_ROOT=root))
        try:
            import_module("astrbot.api.star")
            import_module("astrbot.api.event.filter")
            import_module("astrbot.api.message_components")
        except ModuleNotFoundError:
            modules.update(astrbot_stubs())

        cls.enterClassContext(patch.dict(sys.modules, modules))
        cls.main = import_module(f"{package.__name__}.main")
        cls.core = import_module(f"{package.__name__}.core")

    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.object(self.main.StarTools, "get_data_dir", return_value=directory)
        )
        self.logger = self.enterContext(patch.object(self.main, "logger"))
        self.plugin = self.main.WoWSRecordsPlugin(Mock(), {"application_id": "test-id"})
        # Exercise the real client lifecycle, but never send a network request.
        self.wg = self.plugin._client
        for method in (
            "search_player",
            "get_account_info",
            "get_ships_stats",
            "get_ships_encyclopedia",
            "get_vortex_zh_sg_names",
        ):
            self.enterContext(patch.object(self.wg, method, autospec=True))
        self.wg.get_vortex_zh_sg_names.return_value = {}

    async def test_initialize_and_terminate(self):
        cache = self.plugin._ship_cache
        store = self.plugin._binding_store
        with (
            patch.object(cache, "load", wraps=cache.load) as ships,
            patch.object(store, "load", wraps=store.load) as bindings,
        ):
            await self.plugin.initialize()

        session = self.wg._session
        try:
            self.assertIsNotNone(session)
            self.assertFalse(session.closed)
            ships.assert_awaited_once_with()
            bindings.assert_awaited_once_with()
        finally:
            await self.plugin.terminate()
        self.assertTrue(session.closed)

    async def test_initialize_failure_closes_client_and_propagates(self):
        store = self.plugin._binding_store
        with (
            patch.object(store, "load", side_effect=OSError("disk")),
            patch.object(self.wg, "close", wraps=self.wg.close) as close,
            self.assertRaisesRegex(OSError, "disk"),
        ):
            await self.plugin.initialize()

        close.assert_awaited_once_with()
        self.assertIsNone(self.wg._session)

    async def start_plugin(self):
        await self.plugin.initialize()
        self.addAsyncCleanup(self.plugin.terminate)

    async def command(self, message):
        event = Mock(message_str=message)
        event.get_sender_id.return_value = "user-1"
        event.plain_result.side_effect = lambda text: text
        event.chain_result.side_effect = lambda chain: chain

        replies = [reply async for reply in self.plugin.wws_command(event)]
        event.stop_event.assert_called_once_with()
        self.assertEqual(len(replies), 1, message)
        return replies[0]

    async def assert_png_reply(self, message):
        # Capture the real renderer's bytes at the AstrBot transport boundary.
        with patch.object(
            self.main.Comp.Image, "fromBytes", return_value=sentinel.image
        ) as image:
            reply = await self.command(message)
        self.assertEqual(reply, [sentinel.image])
        image.assert_called_once()
        (png,) = image.call_args.args
        self.assertIsInstance(png, bytes)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        with Image.open(BytesIO(png)) as decoded:
            self.assertEqual(decoded.format, "PNG")
            decoded.verify()

    async def test_help_renders_png(self):
        await self.start_plugin()
        await self.assert_png_reply("/wws help")
        self.wg.search_player.assert_not_awaited()

    async def test_bind_query_damage_and_unbind(self):
        self.wg.search_player.return_value = [self.core.PlayerSummary(316, "dhc316")]
        self.wg.get_account_info.return_value = {
            "nickname": "dhc316",
            "hidden_profile": False,
            "statistics": {
                "pvp": {"battles": 100, "wins": 55, "max_damage_dealt": 120_006}
            },
        }
        self.wg.get_ships_stats.return_value = [
            {"ship_id": i, "pvp": {"battles": 10, "max_damage_dealt": 120_000 + i}}
            for i in range(1, 7)
        ]
        self.wg.get_ships_encyclopedia.return_value = {
            i: self.core.ShipMeta(i, f"Ship {i}", 8, "Cruiser", "usa")
            for i in range(1, 7)
        }
        await self.start_plugin()

        self.assertEqual(
            await self.command("/wws 绑定 asia dhc316"),
            "绑定成功：亚服 dhc316。发送 /wws me 伤害 查看纪录。",
        )
        await self.assert_png_reply("/wws me damage 5")
        asia = self.core.Region.ASIA
        self.wg.search_player.assert_awaited_once_with(asia, "dhc316")
        self.wg.get_account_info.assert_awaited_once_with(asia, 316)
        self.wg.get_ships_stats.assert_awaited_once_with(asia, 316)
        self.wg.get_ships_encyclopedia.assert_awaited_once_with(asia, [6, 5, 4, 3, 2])
        self.wg.get_vortex_zh_sg_names.assert_awaited_once_with(asia)

        self.assertEqual(await self.command("/wws 解绑"), "已解除战舰世界账号绑定。")
        self.assertIn("还没有绑定", await self.command("/wws me damage 5"))
        self.wg.get_account_info.assert_awaited_once()

    async def test_zh_sg_config_controls_report_ship_names(self):
        asia = self.core.Region.ASIA
        self.wg.get_account_info.return_value = {"nickname": "dhc316"}
        self.wg.get_ships_stats.return_value = [
            {"ship_id": 7, "pvp": {"battles": 10, "max_damage_dealt": 120_000}}
        ]
        self.wg.get_ships_encyclopedia.return_value = {
            7: self.core.ShipMeta(7, "小鲨鱼", 10, "Destroyer", "japan")
        }
        self.wg.get_vortex_zh_sg_names.return_value = {7: "猫鲨"}

        for enabled, expected in [(False, "小鲨鱼"), (True, "猫鲨")]:
            with self.subTest(enabled=enabled):
                with patch.object(self.main, "WGClient", return_value=self.wg):
                    plugin = self.main.WoWSRecordsPlugin(
                        Mock(), {"use_zh_sg_names": enabled}
                    )
                report = await plugin._service.build_records_report(
                    asia, 316, self.core.RecordMetric.DAMAGE, 5
                )
                self.assertEqual(report.rows[0].ship_name, expected)
                if enabled:
                    self.wg.get_vortex_zh_sg_names.assert_awaited_once_with(asia)
                else:
                    self.wg.get_vortex_zh_sg_names.assert_not_awaited()

    async def test_invalid_command_stops_before_lookup(self):
        await self.start_plugin()
        self.assertIn("绑定格式", await self.command("/wws 绑定"))
        self.wg.search_player.assert_not_awaited()

    async def test_domain_error_returns_chinese_message(self):
        await self.start_plugin()
        self.wg.search_player.side_effect = self.core.WoWSError("该玩家隐藏了战绩。")
        self.assertEqual(await self.command("/wws asia dhc316 damage"), "该玩家隐藏了战绩。")

    async def test_timeout_returns_retry_message(self):
        await self.start_plugin()
        self.wg.search_player.side_effect = TimeoutError()
        self.assertEqual(
            await self.command("/wws asia dhc316 damage"),
            "战舰世界请求超时，请稍后重试。",
        )

    async def test_unexpected_error_redacts_secrets_from_reply_and_logs(self):
        await self.start_plugin()
        secret = "private-test-token"
        self.wg.search_player.side_effect = RuntimeError(f"application_id={secret}")

        reply = await self.command("/wws asia dhc316 damage")

        self.assertEqual(reply, "处理战舰世界命令时出错，请稍后重试。")
        self.assertNotIn(secret, reply)
        self.assertNotIn(secret, repr(self.logger.mock_calls))


if __name__ == "__main__":
    unittest.main()
