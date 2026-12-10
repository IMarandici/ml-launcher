import io
import json
import unittest
from unittest import mock

from launcher import doh


class FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DohHelpersTest(unittest.TestCase):
    def test_ipv4_filter(self):
        self.assertEqual(doh._ipv4("150.171.109.53"), "150.171.109.53")
        self.assertIsNone(doh._ipv4("not-an-ip"))
        self.assertIsNone(doh._ipv4("2603:1061:14:34::1"))

    def test_doh_lookup_reads_only_a_records(self):
        payload = {
            "Answer": [
                {"type": 5, "data": "minecraftapi.example.azurefd.net."},
                {"type": 1, "data": "150.171.109.198"},
                {"type": 1, "data": "bad-ip"},
                {"type": 28, "data": "2603:1061:14:34::1"},
            ]
        }
        with mock.patch(
            "urllib.request.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ):
            self.assertEqual(doh._doh_lookup("https://doh.example/"), ["150.171.109.198"])

    def test_resolve_pool_interleaves_sources_and_deduplicates(self):
        answers = {
            "cloudflare": ["1.1.1.1", "1.1.1.2"],
            "google": ["2.2.2.2"],
            "adguard": ["3.3.3.3"],
        }

        def fake_doh(url):
            for key, value in answers.items():
                if key in url:
                    return value
            return []

        with mock.patch("launcher.doh._doh_lookup", side_effect=fake_doh), \
                mock.patch("launcher.doh._system_lookup", return_value=["2.2.2.2"]), \
                mock.patch("launcher.doh.DOH_PROVIDERS", (
                    "https://cloudflare.example/{host}",
                    "https://google.example/{host}",
                    "https://adguard.example/{host}",
                )):
            pool = doh._resolve_pool("api.minecraftservices.com")

        self.assertEqual(pool, ["1.1.1.1", "2.2.2.2", "3.3.3.3", "1.1.1.2"])


class AddressPoolTest(unittest.TestCase):
    def test_non_auth_host_is_not_resolved(self):
        pool = doh.AddressPool()
        with mock.patch("launcher.doh._resolve_pool") as resolve:
            self.assertEqual(pool.order("example.com"), [])
            resolve.assert_not_called()

    def test_pool_is_cached_and_health_changes_order(self):
        pool = doh.AddressPool()
        with mock.patch(
            "launcher.doh._resolve_pool",
            return_value=["1.1.1.1", "2.2.2.2", "3.3.3.3"],
        ) as resolve:
            self.assertEqual(
                pool.order("api.minecraftservices.com"),
                ["1.1.1.1", "2.2.2.2", "3.3.3.3"],
            )
            resolve.assert_called_once()

            pool.mark("api.minecraftservices.com", "1.1.1.1", False)
            self.assertEqual(
                pool.order("api.minecraftservices.com"),
                ["2.2.2.2", "3.3.3.3", "1.1.1.1"],
            )

            pool.mark("api.minecraftservices.com", "2.2.2.2", True)
            self.assertEqual(
                pool.order("api.minecraftservices.com"),
                ["2.2.2.2", "3.3.3.3", "1.1.1.1"],
            )
            resolve.assert_called_once()

    def test_snapshot_reports_health(self):
        pool = doh.AddressPool()
        with mock.patch(
            "launcher.doh._resolve_pool", return_value=["1.1.1.1", "2.2.2.2"]
        ):
            pool.order("api.minecraftservices.com")
        pool.mark("api.minecraftservices.com", "1.1.1.1", True)
        snapshot = pool.snapshot("api.minecraftservices.com")
        self.assertEqual(snapshot[0]["ip"], "1.1.1.1")
        self.assertTrue(snapshot[0]["ok"])
        self.assertIsNone(snapshot[1]["ok"])


class ProbeTest(unittest.TestCase):
    def test_reachable_probe_accepts_http_error(self):
        import urllib.error
        from pathlib import Path
        from tempfile import mkdtemp

        from launcher.config import Config
        from launcher.net import HttpClient
        from launcher.paths import Paths

        paths = Paths(Path(mkdtemp()) / "ROOT")
        paths.prepare()
        http = HttpClient(paths, "test", retries=1, config=Config(paths.config_file))

        opener = mock.Mock()
        opener.open.side_effect = urllib.error.HTTPError(
            "https://api.minecraftservices.com/publickeys", 401, "no", {}, io.BytesIO()
        )
        http._opener = lambda: opener
        result = http._probe("https://api.minecraftservices.com/publickeys", 1, True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 401)


class PinTest(unittest.TestCase):
    def test_connection_tries_pool_ip_then_system_resolver(self):
        from launcher import net as net_module

        pool = mock.Mock()
        pool.order.return_value = ["9.9.9.9"]
        calls = []

        def fake_create(address, timeout=None, source_address=None):
            calls.append(address)
            raise TimeoutError("timed out")

        with mock.patch.object(net_module.socket, "create_connection", fake_create):
            conn = net_module._PinnedHTTPSConnection(
                "api.minecraftservices.com", pool=pool, timeout=5
            )
            with self.assertRaises(OSError):
                conn.connect()

        # Сначала пробуется адрес из пула, затем — обычное имя хоста.
        self.assertEqual(calls[0], ("9.9.9.9", 443))
        self.assertEqual(calls[-1][0], "api.minecraftservices.com")
        pool.mark.assert_called_with("api.minecraftservices.com", "9.9.9.9", False)
        # Замыкание на пул не остаётся внутри соединения после сбоя.
        self.assertIs(conn._create_connection, conn._original_create)

    def test_non_auth_host_bypasses_pool(self):
        from launcher import net as net_module

        pool = mock.Mock()
        conn = net_module._PinnedHTTPSConnection(
            "piston-meta.mojang.com", pool=pool, timeout=5
        )
        with mock.patch.object(
            net_module.http.client.HTTPSConnection, "connect"
        ) as base:
            conn.connect()
        base.assert_called_once()
        pool.order.assert_not_called()


if __name__ == "__main__":
    unittest.main()
