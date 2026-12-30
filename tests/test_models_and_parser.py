import unittest
from dataclasses import FrozenInstanceError

from core.models import ParsedCommand, RecordFilter, RecordMetric, Region, ShipMeta
from core.records_service import parse_wws_command


class ModelTests(unittest.TestCase):
    def test_region_aliases_and_routing(self):
        cases = (
            (Region.ASIA, ("asia", "亚服", "亚洲"), "api.worldofwarships.asia", False),
            (Region.EU, ("eu", "欧服", "欧洲"), "api.worldofwarships.eu", False),
            (Region.NA, ("na", "美服", "北美"), "api.worldofwarships.com", False),
            (Region.RU, ("ru", "俄服", "lesta"), "api.korabli.su", True),
        )
        for region, aliases, host, is_lesta in cases:
            with self.subTest(region=region):
                self.assertEqual(region.base_url, f"https://{host}")
                self.assertIs(region.is_lesta, is_lesta)
            for alias in aliases:
                with self.subTest(alias=alias):
                    self.assertIs(Region.from_alias(alias), region)
                    self.assertIs(Region.from_alias(f" \t{alias.upper()}\n"), region)

    def test_metric_aliases_and_api_fields(self):
        cases = (
            (RecordMetric.DAMAGE, "max_damage_dealt", "damage dmg 伤害"),
            (RecordMetric.XP, "max_xp", "xp exp 经验"),
            (RecordMetric.FRAGS, "max_frags_battle", "frags frag kill kills 击沉 击杀"),
            (RecordMetric.PLANES, "max_planes_killed", "planes plane 击落 飞机"),
            (RecordMetric.SPOTTED, "max_ships_spotted", "spotted spot 点亮 侦察"),
            (RecordMetric.AGRO, "max_total_agro", "agro potential 潜在伤害 潜在 抗伤"),
        )
        for metric, field, aliases in cases:
            with self.subTest(metric=metric):
                self.assertEqual(metric.api_field, field)
            for alias in [field, *aliases.split()]:
                with self.subTest(alias=alias):
                    self.assertIs(RecordMetric.from_alias(alias), metric)
                    self.assertIs(RecordMetric.from_alias(f" {alias.upper()} "), metric)

    def test_unknown_aliases(self):
        for alias in ("", " \t", "unknown", "不存在"):
            with self.subTest(alias=alias):
                self.assertIsNone(Region.from_alias(alias))
                self.assertIsNone(RecordMetric.from_alias(alias))

    def test_ship_metadata_is_immutable(self):
        ship = ShipMeta(1, "Ship", 1, None, None)
        with self.assertRaises(FrozenInstanceError):
            ship.name = "Changed"


class CommandParserTests(unittest.TestCase):
    def test_help_and_prefixes(self):
        for raw in (
            "",
            " \t",
            "/wws",
            "//wws help",
            "wows 帮助",
            "wws 使用",
            "/wows 菜单",
            "//WOWS HELP",
            "help",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(parse_wws_command(raw), ParsedCommand("help"))

    def test_binding_preserves_nickname_case(self):
        for raw, region in (
            ("绑定 亚服 MyName", Region.ASIA),
            ("/wws bind eu MyName", Region.EU),
            ("  /WoWs  BIND\tLeStA  MyName  ", Region.RU),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(
                    parse_wws_command(raw),
                    ParsedCommand("bind", region=region, nickname="MyName"),
                )

    def test_unbind_ignores_trailing_arguments(self):
        for raw in ("解绑", "unbind", "/wws 解绑", "unbind extra"):
            with self.subTest(raw=raw):
                self.assertEqual(parse_wws_command(raw), ParsedCommand("unbind"))

    def test_bound_player_queries_and_count_limits(self):
        for raw, metric, count in (
            ("me damage", RecordMetric.DAMAGE, 10),
            ("我的 经验 25", RecordMetric.XP, 20),
            ("me 伤害 0", RecordMetric.DAMAGE, 1),
            ("/wws ME kills -3", RecordMetric.FRAGS, 1),
            ("me plane +7", RecordMetric.PLANES, 7),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(
                    parse_wws_command(raw),
                    ParsedCommand("query_me", metric=metric, top_n=count),
                )

    def test_named_player_query(self):
        self.assertEqual(
            parse_wws_command("asia dhc316 agro 15"),
            ParsedCommand(
                "query_player",
                region=Region.ASIA,
                nickname="dhc316",
                metric=RecordMetric.AGRO,
                top_n=15,
            ),
        )
        self.assertEqual(
            parse_wws_command("/wws 北美 MyName MAX_SHIPS_SPOTTED", default_top_n=6),
            ParsedCommand(
                "query_player",
                region=Region.NA,
                nickname="MyName",
                metric=RecordMetric.SPOTTED,
                top_n=6,
            ),
        )

    def test_default_count_is_also_clamped(self):
        for default, expected in ((-1, 1), (21, 20)):
            with self.subTest(default=default):
                command = parse_wws_command("me xp", default_top_n=default)
                self.assertEqual(command.top_n, expected)

    def test_invalid_arguments_report_the_reason(self):
        cases = (
            ("bind unknown Nick", "无法识别服务器"),
            ("unknown Nick xp", "无法识别命令或服务器"),
            ("me bogus", "未知指标"),
            ("eu Nick bogus", "未知指标"),
            ("me xp 1.5", "必须是整数"),
            ("na Nick xp ten", "必须是整数"),
            ("me xp 1_0", "必须是整数"),
            ("绑定", "绑定格式"),
            ("bind asia", "绑定格式"),
            ("bind asia Nick extra", "绑定格式"),
            ("me", "查询格式"),
            ("我的 经验 5 extra", "无法识别筛选条件"),
            ("asia Nick", "查询格式"),
            ("eu Nick xp 5 extra", "无法识别筛选条件"),
            ("me 伤害 5 10", "榜单数量重复"),
            ("me 船", "请填写战舰名称"),
        )
        for raw, reason in cases:
            with self.subTest(raw=raw):
                command = parse_wws_command(raw)
                self.assertEqual(command.action, "invalid")
                self.assertIn(reason, command.error_message)

    def test_filter_arguments_parsing(self):
        cmd1 = parse_wws_command("/wws me 伤害 10 T10 驱逐舰")
        self.assertEqual(cmd1.action, "query_me")
        self.assertEqual(cmd1.metric, RecordMetric.DAMAGE)
        self.assertEqual(cmd1.top_n, 10)
        self.assertEqual(
            cmd1.filters,
            RecordFilter(
                tiers=frozenset({10}),
                ship_types=frozenset({"Destroyer"}),
            ),
        )

        cmd2 = parse_wws_command("me 经验 T8-T10 美系 巡洋舰", default_top_n=8)
        self.assertEqual(cmd2.action, "query_me")
        self.assertEqual(cmd2.top_n, 8)
        self.assertEqual(
            cmd2.filters,
            RecordFilter(
                tiers=frozenset({8, 9, 10}),
                ship_types=frozenset({"Cruiser"}),
                nations=frozenset({"usa"}),
            ),
        )

        cmd3 = parse_wws_command("/wws asia dhc316 伤害 5 超战 日系")
        self.assertEqual(cmd3.action, "query_player")
        self.assertEqual(cmd3.region, Region.ASIA)
        self.assertEqual(cmd3.nickname, "dhc316")
        self.assertEqual(cmd3.top_n, 5)
        self.assertEqual(
            cmd3.filters,
            RecordFilter(tiers=frozenset({11}), nations=frozenset({"japan"})),
        )

    def test_ship_profile_command_parsing(self):
        cmd1 = parse_wws_command("/wws me 船 猫鲨")
        self.assertEqual(
            cmd1,
            ParsedCommand("ship_me", ship_query="猫鲨"),
        )
        cmd2 = parse_wws_command("/wws asia dhc316 ship USS Des Moines")
        self.assertEqual(
            cmd2,
            ParsedCommand(
                "ship_player",
                region=Region.ASIA,
                nickname="dhc316",
                ship_query="USS Des Moines",
            ),
        )


if __name__ == "__main__":
    unittest.main()
