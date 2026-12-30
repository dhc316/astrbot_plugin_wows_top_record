import asyncio
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import AsyncMock, call, patch

from core.models import Region, ShipMeta
from core.ship_cache import ShipMetaCache
from tests._compat import CompatAsyncTestCase


class ShipMetaCacheTests(CompatAsyncTestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "ships.json"
        self.cache = ShipMetaCache(self.path, ttl_hours=1)
        self.alpha = ShipMeta(1, "巡洋舰", 8, "Cruiser", "usa", True)
        self.bravo = ShipMeta(2, "Bravo", None, None, None)

    async def test_miss_persists_metadata_and_fresh_instance_hits_disk_cache(self):
        ships = {1: self.alpha, 2: self.bravo}
        fetch = AsyncMock(return_value=ships)
        self.assertFalse(self.path.exists())
        self.assertEqual(await self.cache.resolve(Region.ASIA, [1, 2], fetch), ships)
        fetch.assert_awaited_once_with(Region.ASIA, [1, 2])

        persisted = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(persisted["asia"]["1"]["meta"], asdict(self.alpha))
        self.assertGreater(persisted["asia"]["1"]["fetched_at"], 0)

        fresh = ShipMetaCache(self.path)
        await fresh.load()
        fetch.reset_mock()
        self.assertEqual(await fresh.resolve(Region.ASIA, [2, 1], fetch), ships)
        fetch.assert_not_called()

    async def test_only_unique_missing_ids_are_fetched_in_first_seen_order(self):
        fetch = AsyncMock(side_effect=[{2: self.bravo, 1: self.alpha}, {}])
        ships = await self.cache.resolve(Region.EU, [2, 2, 1, 2, 1], fetch)
        self.assertEqual(ships, {1: self.alpha, 2: self.bravo})
        fetch.assert_awaited_once_with(Region.EU, [2, 1])

        fetch.reset_mock()
        mixed = await self.cache.resolve(Region.EU, [1, 3, 3, 2], fetch)
        self.assertEqual(mixed, ships)
        fetch.assert_awaited_once_with(Region.EU, [3])

    async def test_empty_request_does_not_fetch_or_write(self):
        fetch = AsyncMock()
        self.assertEqual(await self.cache.resolve(Region.EU, [], fetch), {})
        fetch.assert_not_called()
        self.assertFalse(self.path.exists())

    async def test_same_id_in_different_regions_has_independent_metadata(self):
        lesta_ship = replace(self.alpha, name="Lesta ship")
        fetch = AsyncMock(side_effect=[{1: self.alpha}, {1: lesta_ship}])
        await self.cache.resolve(Region.NA, [1], fetch)
        ships = await self.cache.resolve(Region.RU, [1], fetch)
        self.assertEqual(ships, {1: lesta_ship})
        fetch.assert_awaited_with(Region.RU, [1])

        fresh = ShipMetaCache(self.path)
        fetch.reset_mock()
        self.assertEqual(await fresh.resolve(Region.NA, [1], fetch), {1: self.alpha})
        self.assertEqual(await fresh.resolve(Region.RU, [1], fetch), {1: lesta_ship})
        fetch.assert_not_called()

    async def test_zh_sg_names_persist_by_region_without_replacing_papi_names(self):
        original = replace(self.alpha, name="小鲨鱼")
        fetch = AsyncMock(return_value={1: original})
        names = AsyncMock(side_effect=[{1: "猫鲨"}, {1: "另一译名"}])
        regions = [(Region.ASIA, "猫鲨"), (Region.EU, "另一译名")]
        for region, expected in regions:
            ships = await self.cache.resolve(
                region, [1], fetch, name_override_fetcher=names
            )
            self.assertEqual(ships, {1: replace(original, name=expected)})
        self.assertEqual(names.await_args_list, [call(Region.ASIA), call(Region.EU)])

        fetch.reset_mock()
        names.reset_mock()
        fresh = ShipMetaCache(self.path)
        for region, expected in regions:
            ships = await fresh.resolve(region, [1], fetch, name_override_fetcher=names)
            self.assertEqual(ships, {1: replace(original, name=expected)})
            self.assertEqual(await fresh.resolve(region, [1], fetch), {1: original})
        fetch.assert_not_called()
        names.assert_not_called()

    @patch("core.ship_cache.time")
    async def test_zh_sg_ttl_expires_independently_of_ship_metadata(self, clock):
        clock.time.return_value = 1_700_000_000
        fetch = AsyncMock(side_effect=[{1: self.alpha}, {2: self.bravo}])
        names = AsyncMock(side_effect=[{2: "旧译名"}, {2: "新译名"}])
        await self.cache.resolve(Region.ASIA, [1], fetch, name_override_fetcher=names)

        # The regional name list also covers ships first requested later.
        clock.time.return_value += 3599
        ships = await self.cache.resolve(
            Region.ASIA, [2], fetch, name_override_fetcher=names
        )
        self.assertEqual(ships[2].name, "旧译名")
        names.assert_awaited_once_with(Region.ASIA)

        clock.time.return_value += 1
        fetch.reset_mock()
        names.reset_mock()
        fresh = ShipMetaCache(self.path, ttl_hours=1)
        ships = await fresh.resolve(
            Region.ASIA, [2], fetch, name_override_fetcher=names
        )
        self.assertEqual(ships[2].name, "新译名")
        names.assert_awaited_once_with(Region.ASIA)
        fetch.assert_not_called()

    async def test_empty_zh_sg_response_is_not_cached(self):
        fetch = AsyncMock(return_value={1: self.alpha})
        names = AsyncMock(side_effect=[{}, {1: "猫鲨"}])
        first = await self.cache.resolve(
            Region.EU, [1], fetch, name_override_fetcher=names
        )
        self.assertEqual(first, {1: self.alpha})

        retry = await self.cache.resolve(
            Region.EU, [1], fetch, name_override_fetcher=names
        )
        self.assertEqual(retry[1].name, "猫鲨")
        self.assertEqual(names.await_count, 2)
        fetch.assert_awaited_once_with(Region.EU, [1])

    @patch("core.ship_cache.time")
    async def test_ttl_expires_individually_at_exact_boundary(self, clock):
        start = 1_700_000_000
        updated = replace(self.alpha, name="Renamed")
        fetch = AsyncMock(side_effect=[{1: self.alpha}, {2: self.bravo}, {1: updated}])
        clock.time.return_value = start
        await self.cache.resolve(Region.EU, [1], fetch)

        clock.time.return_value = start + 3599
        ships = await self.cache.resolve(Region.EU, [1, 2], fetch)
        self.assertEqual(ships, {1: self.alpha, 2: self.bravo})
        fetch.assert_awaited_with(Region.EU, [2])

        clock.time.return_value = start + 3600
        fetch.reset_mock()
        fresh = ShipMetaCache(self.path, ttl_hours=1)
        ships = await fresh.resolve(Region.EU, [1, 2], fetch)
        self.assertEqual(ships, {1: updated, 2: self.bravo})
        fetch.assert_awaited_once_with(Region.EU, [1])

    @patch("core.ship_cache.time")
    async def test_retired_ship_is_removed_and_absent_ids_are_omitted(self, clock):
        clock.time.return_value = 1_700_000_000
        fetch = AsyncMock(side_effect=[{1: self.alpha}, {2: self.bravo}])
        await self.cache.resolve(Region.NA, [1], fetch)
        clock.time.return_value += 3601
        ships = await self.cache.resolve(Region.NA, [1, 2, 3], fetch)
        fetch.assert_awaited_with(Region.NA, [1, 2, 3])
        self.assertEqual(ships, {2: self.bravo})
        persisted = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(set(persisted["na"]), {"2"})

    async def test_corrupt_json_is_replaced_with_a_reusable_cache(self):
        self.path.write_text('{"asia":', encoding="utf-8")
        fetch = AsyncMock(return_value={1: self.alpha})
        ships = await self.cache.resolve(Region.ASIA, [1], fetch)
        fetch.assert_awaited_once_with(Region.ASIA, [1])
        self.assertEqual(ships, {1: self.alpha})

        fetch.reset_mock()
        fresh = ShipMetaCache(self.path)
        self.assertEqual(await fresh.resolve(Region.ASIA, [1], fetch), ships)
        fetch.assert_not_called()

    async def test_overlapping_queries_share_the_fetch(self):
        fetch = AsyncMock(return_value={1: self.alpha})
        results = await asyncio.gather(
            self.cache.resolve(Region.ASIA, [1], fetch),
            self.cache.resolve(Region.ASIA, [1], fetch),
        )
        self.assertEqual(results, [{1: self.alpha}, {1: self.alpha}])
        fetch.assert_awaited_once_with(Region.ASIA, [1])


if __name__ == "__main__":
    unittest.main()
