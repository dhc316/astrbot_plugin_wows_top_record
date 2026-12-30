import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from core.binding_store import BindingStore
from core.models import PlayerBinding, Region
from tests._compat import CompatAsyncTestCase


class BindingStoreTests(CompatAsyncTestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "bindings.json"
        self.store = BindingStore(self.path)
        self.binding = PlayerBinding(
            user_id="user-1",
            region=Region.EU,
            account_id=123456,
            nickname="舰长",
            bound_at="2026-01-02 03:04:05",
        )

    async def test_get_missing_or_empty_file(self):
        self.assertIsNone(await self.store.get("user-1"))
        for contents in ("", "{}"):
            with self.subTest(contents=contents):
                self.path.write_text(contents, encoding="utf-8")
                self.assertIsNone(await BindingStore(self.path).get("user-1"))

    async def test_set_round_trips_all_fields(self):
        await self.store.set(self.binding)

        restored = BindingStore(self.path)
        await restored.load()
        binding = await restored.get("user-1")
        self.assertEqual(binding, self.binding)
        self.assertIs(binding.region, Region.EU)

    async def test_remove_persists_and_reports_absence(self):
        await self.store.set(self.binding)

        self.assertIs(await self.store.remove("user-1"), True)
        self.assertIs(await self.store.remove("user-1"), False)
        self.assertIsNone(await BindingStore(self.path).get("user-1"))

    async def test_concurrent_sets_preserve_every_binding(self):
        bindings = [
            PlayerBinding(
                str(i), Region.ASIA, 1000 + i, f"Captain{i}", self.binding.bound_at
            )
            for i in range(20)
        ]
        await asyncio.gather(*(self.store.set(binding) for binding in bindings))

        restored = BindingStore(self.path)
        await restored.load()
        for binding in bindings:
            with self.subTest(user_id=binding.user_id):
                self.assertEqual(await self.store.get(binding.user_id), binding)
                self.assertEqual(await restored.get(binding.user_id), binding)

    async def test_corrupt_json_loads_as_empty_and_allows_new_writes(self):
        await self.store.set(self.binding)
        self.path.write_text('{"user-1":', encoding="utf-8")

        await self.store.load()
        self.assertIsNone(await self.store.get("user-1"))
        self.assertFalse(await self.store.remove("user-1"))

        await self.store.set(self.binding)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(list(saved), ["user-1"])
        self.assertEqual(await BindingStore(self.path).get("user-1"), self.binding)


if __name__ == "__main__":
    unittest.main()
