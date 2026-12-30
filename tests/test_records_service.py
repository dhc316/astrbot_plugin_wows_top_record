import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import create_autospec

from core.binding_store import BindingStore
from core.models import (
    HiddenProfileError,
    NoBattleDataError,
    PlayerNotFoundError,
    PlayerSummary,
    RecordFilter,
    RecordMetric,
    RecordsReport,
    Region,
    ShipMeta,
    ShipProfileReport,
    WoWSError,
)
from core.records_service import RecordsService
from core.ship_cache import ShipMetaCache
from core.wg_client import WGClient
from tests._compat import CompatAsyncTestCase


def damage_record(ship_id, battles, damage):
    return {
        "ship_id": ship_id,
        "pvp": {"battles": battles, "max_damage_dealt": damage},
    }


class RecordsServiceTests(CompatAsyncTestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.icon_cache_dir = directory / "icons"
        self.store = BindingStore(directory / "bindings.json")
        self.cache = ShipMetaCache(directory / "ships.json")
        self.wg = create_autospec(WGClient, instance=True, spec_set=True)
        self.wg.search_player.return_value = [PlayerSummary(42, "Captain")]
        self.wg.get_account_info.return_value = {
            "nickname": "Captain",
            "hidden_profile": False,
            "statistics": {
                "pvp": {
                    "battles": 100,
                    "wins": 55,
                    "max_damage_dealt": 120_000,
                    "max_xp": 3301,
                }
            },
        }
        self.wg.get_ships_stats.return_value = [damage_record(7, 12, 120_000)]
        self.wg.get_ships_encyclopedia.return_value = {
            7: ShipMeta(7, "Baltimore", 8, "Cruiser", "usa")
        }
        self.wg.get_vortex_zh_sg_names.return_value = {}
        self.service = RecordsService(self.wg, self.cache, self.store, xp_mode="raw")

    async def test_bind_persists_canonical_player(self):
        binding = await self.service.bind_player("u", Region.EU, "captain")

        self.wg.search_player.assert_awaited_once_with(Region.EU, "captain")
        self.assertEqual(binding.user_id, "u")
        self.assertIs(binding.region, Region.EU)
        self.assertEqual(binding.account_id, 42)
        self.assertEqual(binding.nickname, "Captain")
        self.assertTrue(binding.bound_at)
        self.assertEqual(await self.store.get("u"), binding)

    async def test_bind_unknown_player_preserves_previous_binding(self):
        previous = await self.service.bind_player("u", Region.EU, "Captain")
        self.wg.search_player.return_value = []

        with self.assertRaises(PlayerNotFoundError):
            await self.service.bind_player("u", Region.NA, "Unknown")

        self.assertEqual(await self.store.get("u"), previous)

    async def test_unbind_player(self):
        await self.service.bind_player("u", Region.EU, "Captain")

        self.assertTrue(await self.service.unbind_player("u"))
        self.assertIsNone(await self.store.get("u"))
        self.assertFalse(await self.service.unbind_player("u"))

    async def test_query_unbound_user_does_not_contact_wg(self):
        with self.assertRaisesRegex(WoWSError, "还没有绑定"):
            await self.service.query_bound_records("u", RecordMetric.DAMAGE)

        self.wg.search_player.assert_not_awaited()
        self.wg.get_account_info.assert_not_awaited()
        self.wg.get_ships_stats.assert_not_awaited()

    async def test_query_bound_records_uses_saved_region_and_account(self):
        await self.service.bind_player("u", Region.EU, "Captain")
        self.wg.get_account_info.return_value.pop("nickname")

        report = await self.service.query_bound_records("u", RecordMetric.DAMAGE, 5)

        self.wg.search_player.assert_awaited_once()
        self.wg.get_account_info.assert_awaited_once_with(Region.EU, 42)
        self.wg.get_ships_stats.assert_awaited_once_with(Region.EU, 42)
        self.assertIsInstance(report, RecordsReport)
        self.assertIs(report.region, Region.EU)
        self.assertEqual(report.account_id, 42)
        self.assertEqual(report.nickname, "Captain")
        self.assertIs(report.metric, RecordMetric.DAMAGE)
        self.assertEqual(report.top_n, 5)
        self.assertEqual(report.win_rate, 55.0)
        self.assertEqual(report.rows[0].ship_name, "Baltimore")

    async def test_default_report_uses_zh_sg_ship_names(self):
        self.wg.get_ships_stats.return_value.append(damage_record(8, 10, 100_000))
        self.wg.get_ships_encyclopedia.return_value = {
            7: ShipMeta(7, "小鲨鱼", 10, "Destroyer", "japan"),
            8: ShipMeta(8, "鹫", 10, "AirCarrier", "japan"),
        }
        self.wg.get_vortex_zh_sg_names.return_value = {7: "猫鲨", 8: "白龙"}

        report = await self.service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 5
        )

        self.assertEqual([row.ship_name for row in report.rows], ["猫鲨", "白龙"])
        self.wg.get_vortex_zh_sg_names.assert_awaited_once_with(Region.ASIA)

    async def test_disabled_zh_sg_keeps_papi_name_without_vortex_lookup(self):
        service = RecordsService(
            self.wg, self.cache, self.store, use_zh_sg_names=False
        )
        self.wg.get_ships_encyclopedia.return_value = {
            7: ShipMeta(7, "鹫", 10, "AirCarrier", "japan")
        }
        self.wg.get_vortex_zh_sg_names.return_value = {7: "白龙"}

        report = await service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 5
        )

        self.assertEqual(report.rows[0].ship_name, "鹫")
        self.wg.get_vortex_zh_sg_names.assert_not_awaited()

    async def test_hidden_profile_stops_before_ship_lookup(self):
        self.wg.get_account_info.return_value = {"hidden_profile": True}

        with self.assertRaises(HiddenProfileError):
            await self.service.build_records_report(
                Region.ASIA, 42, RecordMetric.DAMAGE, 5
            )

        self.wg.get_ships_encyclopedia.assert_not_awaited()
        self.wg.get_vortex_zh_sg_names.assert_not_awaited()

    async def test_account_info_and_ship_stats_fetch_concurrently(self):
        started = 0
        both_started = asyncio.Event()

        async def gate(result):
            nonlocal started
            started += 1
            if started == 2:
                both_started.set()
            await both_started.wait()
            return result

        info = self.wg.get_account_info.return_value
        stats = self.wg.get_ships_stats.return_value

        async def fetch_info(r, a):
            return await gate(info)

        async def fetch_stats(r, a):
            return await gate(stats)

        self.wg.get_account_info.side_effect = fetch_info
        self.wg.get_ships_stats.side_effect = fetch_stats

        report = await asyncio.wait_for(
            self.service.build_records_report(Region.ASIA, 42, RecordMetric.DAMAGE, 5),
            timeout=5,
        )
        self.assertEqual(len(report.rows), 1)

    async def test_no_qualifying_pvp_records(self):
        invalid = [
            {"ship_id": 1},
            {"ship_id": 2, "pvp": None},
            {"ship_id": 3, "pvp": {"battles": 10, "max_xp": 500}},
            damage_record(4, 0, 999_999),
            damage_record(5, 10, 0),
        ]
        for ships in ([], invalid):
            with self.subTest(ships=ships):
                self.wg.get_ships_stats.return_value = ships
                with self.assertRaises(NoBattleDataError):
                    await self.service.build_records_report(
                        Region.ASIA, 42, RecordMetric.DAMAGE, 5
                    )
        self.wg.get_ships_encyclopedia.assert_not_awaited()

    async def test_sort_by_value_battles_then_id_before_slicing(self):
        self.wg.get_ships_stats.return_value = [
            damage_record(1, 90, 50_000),
            damage_record(2, 3, 80_000),
            damage_record(8, 4, 80_000),
            damage_record(7, 4, 80_000),
            damage_record(9, 1, 120_000),
            damage_record(6, 0, 999_999),
        ]

        report = await self.service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 4
        )

        self.assertEqual(report.total_ships, 5)
        self.assertEqual(report.top_n, 4)
        self.assertEqual(
            [(r.rank, r.ship_id, r.value, r.battles) for r in report.rows],
            [
                (1, 9, 120_000, 1),
                (2, 7, 80_000, 4),
                (3, 8, 80_000, 4),
                (4, 2, 80_000, 3),
            ],
        )
        self.wg.get_ships_encyclopedia.assert_awaited_once_with(
            Region.ASIA, [9, 7, 8, 2]
        )

    async def test_default_xp_mode_converts_account_and_ship_to_base_165(self):
        service = RecordsService(self.wg, self.cache, self.store)
        self.wg.get_account_info.return_value["statistics"]["pvp"]["max_xp"] = 7343
        self.wg.get_ships_stats.return_value = [
            {"ship_id": 7, "pvp": {"battles": 12, "max_xp": 7343}}
        ]

        report = await service.build_records_report(Region.ASIA, 42, RecordMetric.XP, 5)

        self.assertEqual(report.xp_mode, "base_165")
        self.assertEqual(report.account_best, 4450)
        self.assertEqual(report.rows[0].value, 4450)

    async def test_xp_modes_apply_to_ship_and_account_independently(self):
        self.wg.get_ships_stats.return_value = [
            {"ship_id": 7, "pvp": {"battles": 12, "max_xp": 2476}},
            {"ship_id": 8, "pvp": {"battles": 10, "max_xp": 1652}},
        ]
        # Both 3301 and 2476 round up after division by 1.65; 1652 rounds down.
        for mode, best, values in [
            ("raw", 3301, [2476, 1652]),
            ("base_165", 2001, [1501, 1001]),
        ]:
            with self.subTest(mode=mode):
                service = RecordsService(self.wg, self.cache, self.store, xp_mode=mode)
                report = await service.build_records_report(
                    Region.ASIA, 42, RecordMetric.XP, 5
                )

                self.assertEqual(report.xp_mode, mode)
                self.assertEqual(report.account_best, best)
                self.assertIs(type(report.account_best), int)
                self.assertEqual([row.value for row in report.rows], values)
                for row in report.rows:
                    self.assertIs(type(row.value), int)

    async def test_record_row_preserves_special_flag_independently_of_premium(self):
        ships = self.wg.get_ships_encyclopedia.return_value
        ships[7] = replace(ships[7], is_special=True)

        report = await self.service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 5
        )

        (row,) = report.rows
        self.assertTrue(row.is_special)
        self.assertFalse(row.is_premium)

    async def test_icons_download_concurrently_and_reuse_cached_files(self):
        service = RecordsService(
            self.wg, self.cache, self.store, icon_cache_dir=self.icon_cache_dir
        )
        self.wg.get_ships_stats.return_value = [
            damage_record(7, 12, 120_000),
            damage_record(8, 10, 100_000),
        ]
        ships = self.wg.get_ships_encyclopedia.return_value
        ships[7] = replace(ships[7], image_url="https://cdn.example/7.png")
        ships[8] = ShipMeta(
            8, "Cleveland", 8, "Cruiser", "usa", image_url="https://cdn.example/8.png"
        )
        # Neither download can finish until both have started (Python 3.10 safe).
        waiting = 0
        ready = asyncio.Event()

        async def download(url):
            nonlocal waiting
            waiting += 1
            if waiting == 2:
                ready.set()
            await ready.wait()
            return url.encode()

        self.wg.download_image.side_effect = download
        report = await asyncio.wait_for(
            service.build_records_report(Region.ASIA, 42, RecordMetric.DAMAGE, 5),
            timeout=5,
        )

        self.assertEqual(self.wg.download_image.await_count, 2)
        self.assertEqual([row.ship_id for row in report.rows], [7, 8])
        for row in report.rows:
            target = self.icon_cache_dir / f"{row.ship_id}.png"
            self.assertEqual(row.icon_path, str(target))
            self.assertEqual(target.read_bytes(), ships[row.ship_id].image_url.encode())

        self.wg.download_image.reset_mock(side_effect=True)
        self.wg.download_image.return_value = None
        cached = await service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 5
        )

        self.wg.download_image.assert_not_awaited()
        self.assertEqual(cached.rows, report.rows)

    async def test_failed_icon_download_keeps_record_without_cache_file(self):
        service = RecordsService(
            self.wg, self.cache, self.store, icon_cache_dir=self.icon_cache_dir
        )
        url = "https://cdn.example/7.png"
        ships = self.wg.get_ships_encyclopedia.return_value
        ships[7] = replace(ships[7], image_url=url)
        self.wg.download_image.return_value = None

        report = await service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 5
        )

        self.wg.download_image.assert_awaited_once_with(url)
        (row,) = report.rows
        self.assertEqual(row.ship_name, "Baltimore")
        self.assertEqual(row.value, 120_000)
        self.assertIsNone(row.icon_path)
        self.assertFalse((self.icon_cache_dir / "7.png").exists())

    async def test_missing_encyclopedia_entry_keeps_record_with_id_as_name(self):
        self.wg.get_ships_encyclopedia.return_value = {}

        report = await self.service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 5
        )

        (row,) = report.rows
        self.assertEqual(row.ship_name, "#7")
        self.assertEqual(row.value, 120_000)
        self.assertIsNone(row.tier)
        self.assertIsNone(row.ship_type)
        self.assertIsNone(row.nation)
        self.assertFalse(row.is_premium)
        self.assertFalse(row.is_special)

    async def test_filtered_records_by_tier_type_and_nation(self):
        self.wg.get_ships_stats.return_value = [
            damage_record(1, 20, 260_000),
            damage_record(2, 15, 220_000),
            damage_record(3, 10, 180_000),
        ]
        self.wg.get_ships_encyclopedia.return_value = {
            1: ShipMeta(1, "大和", 10, "Battleship", "japan"),
            2: ShipMeta(2, "基林", 10, "Destroyer", "usa"),
            3: ShipMeta(3, "本森", 8, "Destroyer", "usa"),
        }
        filt = RecordFilter(
            tiers=frozenset({8, 10}),
            ship_types=frozenset({"Destroyer"}),
            nations=frozenset({"usa"}),
        )

        report = await self.service.build_records_report(
            Region.ASIA, 42, RecordMetric.DAMAGE, 10, filters=filt
        )

        self.assertEqual(report.total_ships, 2)
        self.assertEqual([r.ship_name for r in report.rows], ["基林", "本森"])
        self.assertIn("T8/T10", report.filter_desc)
        self.assertIn("驱逐舰", report.filter_desc)
        self.assertIn("美系", report.filter_desc)

    async def test_filtered_records_empty_raises_no_battle_data(self):
        filt = RecordFilter(tiers=frozenset({11}))
        with self.assertRaisesRegex(NoBattleDataError, "超战"):
            await self.service.build_records_report(
                Region.ASIA, 42, RecordMetric.DAMAGE, 10, filters=filt
            )

    async def test_build_ship_profile_exact_and_partial_match(self):
        service = RecordsService(self.wg, self.cache, self.store, xp_mode="base_165")
        self.wg.get_ships_stats.return_value = [
            {
                "ship_id": 7,
                "pvp": {
                    "battles": 100,
                    "wins": 62,
                    "survived_battles": 55,
                    "damage_dealt": 12_000_000,
                    "xp": 210_000,
                    "frags": 135,
                    "art_agro": 150_000_000,
                    "torpedo_agro": 50_000_000,
                    "main_battery": {"shots": 2000, "hits": 700},
                    "max_damage_dealt": 285_000,
                    "max_xp": 7343,
                    "max_frags_battle": 7,
                    "max_planes_killed": 18,
                    "max_ships_spotted": 6,
                    "max_total_agro": 3_200_000,
                },
            }
        ]
        self.wg.get_ships_encyclopedia.return_value = {
            7: ShipMeta(7, "小鲨鱼", 10, "Destroyer", "japan", is_special=True)
        }
        self.wg.get_vortex_zh_sg_names.return_value = {7: "猫鲨"}

        profile = await service.build_ship_profile(Region.ASIA, 42, "猫鲨")

        self.assertIsInstance(profile, ShipProfileReport)
        self.assertEqual(profile.ship_name, "猫鲨")
        self.assertTrue(profile.is_special)
        self.assertEqual(profile.battles, 100)
        self.assertAlmostEqual(profile.win_rate, 62.0)
        self.assertAlmostEqual(profile.survival_rate, 55.0)
        self.assertEqual(profile.avg_damage, 120_000)
        self.assertEqual(profile.avg_agro, 2_000_000)
        self.assertAlmostEqual(profile.avg_frags, 1.35)
        self.assertAlmostEqual(profile.main_battery_hit_rate, 35.0)
        self.assertEqual(profile.max_damage, 285_000)
        self.assertEqual(profile.max_xp, 4450)
        self.assertEqual(profile.max_frags, 7)
        self.assertEqual(profile.max_planes, 18)
        self.assertEqual(profile.max_spotted, 6)
        self.assertEqual(profile.max_agro, 3_200_000)

    async def test_build_ship_profile_ambiguous_and_not_found(self):
        self.wg.get_ships_stats.return_value = [
            damage_record(7, 10, 100_000),
            damage_record(8, 12, 110_000),
        ]
        self.wg.get_ships_encyclopedia.return_value = {
            7: ShipMeta(7, "大和", 10, "Battleship", "japan"),
            8: ShipMeta(8, "大和 黑色", 10, "Battleship", "japan", is_premium=True),
        }

        with self.assertRaisesRegex(WoWSError, "找到多艘匹配战舰"):
            await self.service.build_ship_profile(Region.ASIA, 42, "大")

        with self.assertRaisesRegex(WoWSError, "未找到"):
            await self.service.build_ship_profile(Region.ASIA, 42, "不存在战舰")


if __name__ == "__main__":
    unittest.main()
