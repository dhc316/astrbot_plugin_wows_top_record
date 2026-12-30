import json
import os
import unittest
from unittest.mock import MagicMock, patch

import aiohttp

from core.models import ConfigMissingError, PlayerSummary, Region, ShipMeta, WGAPIError
from core.wg_client import WGClient
from tests._compat import CompatAsyncTestCase


def response(payload=None, *, status=200):
    """Session.get returns an async context manager, not a coroutine."""
    result = MagicMock(spec=aiohttp.ClientResponse, status=status)
    result.__aenter__.return_value = result
    result.json.return_value = payload
    return result


def ok(data):
    return response({"status": "ok", "data": data})


def image_response(chunks):
    reply = response(status=200)
    reply.content.iter_chunked.return_value.__aiter__.return_value = chunks
    return reply


def api_error(code, message):
    return response({"status": "error", "error": {"code": code, "message": message}})


class WGClientTests(CompatAsyncTestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(os.environ, {"WOWS_WG_APP_ID": "", "WOWS_LESTA_APP_ID": ""})
        )
        self.session = MagicMock(spec=aiohttp.ClientSession, closed=False)
        self.client = WGClient(
            application_id="test-wg-key",
            lesta_application_id="test-lesta-key",
            max_rps=1_000_000,
            session=self.session,
        )

    def test_invalid_rate_and_retry_limits(self):
        for rate in (0, -1, float("inf"), float("nan")):
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                WGClient(max_rps=rate, session=self.session)
        with self.assertRaises(ValueError):
            WGClient(max_retries=-1, session=self.session)

    async def test_missing_wg_key_fails_before_request(self):
        client = WGClient(lesta_application_id="lesta-only", session=self.session)
        with self.assertRaisesRegex(ConfigMissingError, "WOWS_WG_APP_ID"):
            await client.search_player(Region.ASIA, "Nick")
        self.session.get.assert_not_called()

    async def test_missing_lesta_key_fails_before_request(self):
        client = WGClient(application_id="wg-only", session=self.session)
        with self.assertRaisesRegex(ConfigMissingError, "WOWS_LESTA_APP_ID"):
            await client.search_player(Region.RU, "Nick")
        self.session.get.assert_not_called()

    async def test_ru_uses_lesta_endpoint_and_explicit_key(self):
        os.environ["WOWS_LESTA_APP_ID"] = "unused-env-key"
        client = WGClient("wg-key", lesta_application_id="ru-key", session=self.session)
        self.session.get.return_value = ok({"42": {"nickname": "Nick"}})
        account = await client.get_account_info(Region.RU, 42)
        self.assertEqual(account, {"nickname": "Nick"})
        self.session.get.assert_called_once()
        request = self.session.get.call_args
        self.assertEqual(request.args, ("https://api.korabli.su/wows/account/info/",))
        self.assertEqual(
            request.kwargs["params"], {"account_id": "42", "application_id": "ru-key"}
        )
        self.assertFalse(request.kwargs["allow_redirects"])

    async def test_environment_keys_are_selected_by_region(self):
        os.environ.update(WOWS_WG_APP_ID=" env-wg ", WOWS_LESTA_APP_ID=" env-ru ")
        client = WGClient(" ", " ", session=self.session, max_rps=1_000_000)
        self.session.get.side_effect = [ok({}), ok({})]
        await client.get_account_info(Region.NA, 1)
        await client.get_account_info(Region.RU, 2)
        requests = self.session.get.call_args_list
        keys = [request.kwargs["params"]["application_id"] for request in requests]
        self.assertEqual(keys, ["env-wg", "env-ru"])

    async def test_exact_search_trims_name_and_stops_after_hit(self):
        self.session.get.return_value = ok([{"nickname": "Dhc316", "account_id": "42"}])
        players = await self.client.search_player(Region.ASIA, " dhc316 ")
        self.assertEqual(players, [PlayerSummary(42, "Dhc316")])
        self.session.get.assert_called_once()
        request = self.session.get.call_args
        self.assertEqual(
            request.args, ("https://api.worldofwarships.asia/wows/account/list/",)
        )
        self.assertEqual(
            request.kwargs["params"],
            {
                "search": "dhc316",
                "type": "exact",
                "limit": 10,
                "application_id": "test-wg-key",
            },
        )

    async def test_three_character_search_falls_back_and_ranks_exact_match_first(self):
        self.session.get.side_effect = [
            ok([]),
            ok(
                [
                    {"nickname": "abc2", "account_id": 2},
                    {"nickname": "AbC", "account_id": 1},
                    {"nickname": "abc3", "account_id": 3},
                ]
            ),
        ]
        players = await self.client.search_player(Region.EU, "abc")
        self.assertEqual(
            players,
            [
                PlayerSummary(1, "AbC"),
                PlayerSummary(2, "abc2"),
                PlayerSummary(3, "abc3"),
            ],
        )
        params = [c.kwargs["params"] for c in self.session.get.call_args_list]
        self.assertEqual(
            [(p["type"], p["search"]) for p in params],
            [("exact", "abc"), ("startswith", "abc")],
        )

    async def test_short_name_skips_prefix_search(self):
        self.session.get.return_value = ok([])
        self.assertEqual(await self.client.search_player(Region.EU, " ab "), [])
        self.session.get.assert_called_once()
        self.assertEqual(self.session.get.call_args.kwargs["params"]["type"], "exact")

    async def test_retries_transient_http_and_api_errors(self):
        for reason, failure in (
            ("HTTP 429", response(status=429)),
            ("HTTP 503", response(status=503)),
            ("WG 407 REQUEST_LIMIT_EXCEEDED", api_error(407, "REQUEST_LIMIT_EXCEEDED")),
        ):
            with self.subTest(reason=reason):
                self.session.get.reset_mock()
                success = ok({"7": {"nickname": "Nick"}})
                self.session.get.side_effect = [failure, success]
                with patch("core.wg_client.asyncio.sleep") as sleep:
                    account = await self.client.get_account_info(Region.NA, 7)
                self.assertEqual(account, {"nickname": "Nick"})
                self.assertEqual(self.session.get.call_count, 2)
                first, retry = self.session.get.call_args_list
                self.assertEqual(first, retry)
                sleep.assert_any_await(0.5)

    async def test_wg_407_invalid_language_is_not_retried(self):
        self.session.get.return_value = api_error(407, "INVALID_LANGUAGE")
        with (
            patch("core.wg_client.asyncio.sleep") as sleep,
            self.assertRaises(WGAPIError) as raised,
        ):
            await self.client.get_account_info(Region.ASIA, 7)

        self.session.get.assert_called_once()
        sleep.assert_not_awaited()
        self.assertEqual(raised.exception.code, 407)
        self.assertEqual(raised.exception.api_message, "INVALID_LANGUAGE")

    async def test_retry_budget_exhaustion_raises_last_error(self):
        self.session.get.side_effect = [
            response(status=429),
            response(status=503),
            api_error(407, "REQUEST_LIMIT_EXCEEDED"),
        ]
        with patch("core.wg_client.asyncio.sleep") as sleep:
            with self.assertRaises(WGAPIError) as raised:
                await self.client.get_account_info(Region.NA, 7)
        self.assertEqual(self.session.get.call_count, 3)
        self.assertEqual(raised.exception.code, 407)
        self.assertEqual(raised.exception.api_message, "REQUEST_LIMIT_EXCEEDED")
        sleep.assert_any_await(1.0)

    async def test_http_400_is_not_retried_or_decoded(self):
        bad_request = response(status=400)
        self.session.get.return_value = bad_request
        with self.assertRaisesRegex(WGAPIError, "HTTP 400") as raised:
            await self.client.get_account_info(Region.EU, 7)
        self.assertEqual(raised.exception.code, 400)
        self.session.get.assert_called_once()
        bad_request.json.assert_not_awaited()

    async def test_malformed_json_and_invalid_payloads_are_not_retried(self):
        broken = response()
        broken.json.side_effect = json.JSONDecodeError("Invalid JSON", "{", 1)
        for reason, reply in (
            ("decode error", broken),
            ("not an object", response([])),
            ("missing error details", response({"status": "error"})),
            ("wrong account data shape", ok({"7": []})),
        ):
            with self.subTest(reason=reason):
                self.session.get.reset_mock()
                self.session.get.return_value = reply
                with self.assertRaisesRegex(WGAPIError, "无法识别的数据"):
                    await self.client.get_account_info(Region.EU, 7)
                self.session.get.assert_called_once()

    async def test_api_diagnostics_redact_either_key(self):
        cases = ((Region.ASIA, "test-wg-key"), (Region.RU, "test-lesta-key"))
        for region, key in cases:
            with self.subTest(region=region):
                self.session.get.reset_mock()
                detail = f"Invalid application_id={key}"
                self.session.get.return_value = api_error(403, detail)
                with self.assertRaises(WGAPIError) as raised:
                    await self.client.get_account_info(region, 7)
                error = raised.exception
                self.assertEqual(error.code, 403)
                self.assertIsNone(error.api_message)
                self.assertNotIn(key, str(error))
                self.session.get.assert_called_once()

    async def test_transport_error_does_not_expose_request_url(self):
        client = WGClient("private-key", max_retries=0, session=self.session)
        url = "https://api.worldofwarships.eu/?application_id=private-key"
        self.session.get.side_effect = aiohttp.ClientError(url)
        with self.assertRaises(WGAPIError) as raised:
            await client.get_account_info(Region.EU, 1)
        self.assertNotIn("private-key", str(raised.exception))
        self.assertIsNone(raised.exception.api_message)

    async def test_encyclopedia_deduplicates_before_batching_and_merges_results(self):
        first_batch = list(range(100, 0, -1))
        ids = [100, *first_batch, 50, 101, 101, 1]
        self.session.get.side_effect = [
            ok(
                {
                    "100": {
                        "name": "Alpha",
                        "tier": 8,
                        "type": "Cruiser",
                        "nation": "usa",
                        "is_premium": True,
                    },
                    "99": None,
                    "98": {"name": " "},
                    "999": {"name": "Unrequested"},
                }
            ),
            ok({"101": {"name": "Bravo"}}),
        ]
        ships = await self.client.get_ships_encyclopedia(Region.EU, ids)
        self.assertEqual(
            ships,
            {
                100: ShipMeta(100, "Alpha", 8, "Cruiser", "usa", True),
                101: ShipMeta(101, "Bravo", None, None, None),
            },
        )
        requests = self.session.get.call_args_list
        self.assertEqual(len(requests), 2)
        endpoint = "https://api.worldofwarships.eu/wows/encyclopedia/ships/"
        for request, expected in zip(requests, (first_batch, [101]), strict=True):
            self.assertEqual(request.args, (endpoint,))
            params = request.kwargs["params"]
            self.assertEqual(params["ship_id"], ",".join(map(str, expected)))
            self.assertEqual(params["language"], "zh-cn")
            self.assertEqual(
                params["fields"],
                "ship_id,name,nation,tier,type,is_premium,is_special,images",
            )

    async def test_encyclopedia_extracts_special_flag_and_prefers_medium_image(self):
        medium = "https://cdn.example/medium.png"
        small = "https://cdn.example/small.png"
        self.session.get.return_value = ok(
            {
                "7": {
                    "name": "Alpha",
                    "is_special": True,
                    "images": {"small": small, "medium": medium},
                },
                "8": {"name": "Bravo", "images": {"small": small}},
                "9": {
                    "name": "Charlie",
                    "images": {"medium": "http://cdn.example/9.png"},
                },
            }
        )

        ships = await self.client.get_ships_encyclopedia(Region.EU, [7, 8, 9])

        self.assertTrue(ships[7].is_special)
        self.assertFalse(ships[7].is_premium)
        self.assertFalse(ships[8].is_special)
        self.assertEqual(ships[7].image_url, medium)
        self.assertEqual(ships[8].image_url, small)
        self.assertIsNone(ships[9].image_url)

    async def test_vortex_prefers_mark_and_normalizes_zh_sg_names(self):
        self.session.get.return_value = response(
            {
                "data": {
                    "7": {
                        "localization": {
                            "mark": {"zh_sg": " 阿拉斯加\xa0B "},
                            "shortmark": {"zh_sg": "阿拉斯加"},
                        }
                    },
                    "8": {"localization": {"shortmark": {"zh_sg": "白龙"}}},
                    "9": {"localization": {"mark": {"zh_cn": "小鲨鱼"}}},
                }
            }
        )

        names = await self.client.get_vortex_zh_sg_names(Region.ASIA)

        self.assertEqual(names, {7: "阿拉斯加 B", 8: "白龙"})
        self.session.get.assert_called_once()
        self.assertEqual(
            self.session.get.call_args.args,
            ("https://vortex.worldofwarships.asia/api/encyclopedia/zh-sg/vehicles/",),
        )

    async def test_vortex_skips_lesta_without_http_request(self):
        self.assertEqual(await self.client.get_vortex_zh_sg_names(Region.RU), {})
        self.session.get.assert_not_called()

    async def test_vortex_http_error_returns_empty_names_without_decoding(self):
        failure = response(status=500)
        self.session.get.return_value = failure
        self.assertEqual(await self.client.get_vortex_zh_sg_names(Region.EU), {})
        self.session.get.assert_called_once()
        failure.json.assert_not_awaited()

    async def test_vortex_network_error_returns_empty_names(self):
        self.session.get.side_effect = aiohttp.ClientConnectionError("offline")
        self.assertEqual(await self.client.get_vortex_zh_sg_names(Region.NA), {})
        self.session.get.assert_called_once()

    async def test_download_image_joins_chunks_on_http_200(self):
        url = "https://cdn.example/7.png"
        self.session.get.return_value = image_response([b"abc", b"def"])

        self.assertEqual(await self.client.download_image(url), b"abcdef")
        self.session.get.assert_called_once()
        self.assertEqual(self.session.get.call_args.args, (url,))

    async def test_download_image_returns_none_on_http_404(self):
        reply = response(status=404)
        self.session.get.return_value = reply

        self.assertIsNone(await self.client.download_image("https://cdn.example/7.png"))
        self.session.get.assert_called_once()
        reply.content.iter_chunked.assert_not_called()

    async def test_download_image_rejects_non_https_before_request(self):
        self.assertIsNone(await self.client.download_image("http://cdn.example/7.png"))
        self.session.get.assert_not_called()

    async def test_download_image_enforces_two_mib_limit_across_chunks(self):
        url = "https://cdn.example/7.png"
        chunks = [b"x" * (64 * 1024)] * 32
        self.session.get.side_effect = [
            image_response(chunks),
            image_response(chunks + [b"x"]),
        ]

        data = await self.client.download_image(url)
        self.assertEqual(len(data), 2 * 1024 * 1024)
        self.assertIsNone(await self.client.download_image(url))

    async def test_close_leaves_injected_session_open(self):
        await self.client.start()
        await self.client.close()
        self.session.close.assert_not_called()
        self.assertFalse(self.session.closed)


if __name__ == "__main__":
    unittest.main()
