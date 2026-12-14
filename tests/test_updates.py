import hashlib
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from launcher.app import App
from launcher.config import Config
from launcher.server import ServerState, make_handler
from launcher.tasks import Task
from launcher.updates import (
    UpdateError,
    UpdateService,
    asset_sha256,
    is_newer,
    normalize_version,
    release_asset,
    version_key,
)

PAYLOAD = b"ML Launcher update payload" * 64
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest()
TOKEN = "secure-token"


class GithubHandler(BaseHTTPRequestHandler):
    hits = 0

    def log_message(self, fmt, *args):
        return

    def _send(self, status: int, body: bytes = b"", content_type: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _authorized(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {TOKEN}"

    def do_GET(self):  # noqa: N802
        GithubHandler.hits += 1
        base = f"http://127.0.0.1:{self.server.server_port}"
        if self.path == "/repos/owner/ml-launcher/releases/latest":
            if not self._authorized():
                self._send(401, b'{"message":"Requires authentication"}')
                return
            release = {
                "tag_name": "v1.4.0",
                "name": "ML Launcher 1.4.0",
                "body": "Что нового: обновления из GitHub.",
                "html_url": "https://github.com/owner/ml-launcher/releases/tag/v1.4.0",
                "published_at": "2026-12-10T12:00:00Z",
                "assets": [
                    {
                        "name": "MLLauncher.exe",
                        "size": len(PAYLOAD),
                        "url": f"{base}/assets/1",
                        "browser_download_url": f"{base}/download/MLLauncher.exe",
                        "digest": f"sha256:{PAYLOAD_SHA}",
                    }
                ],
            }
            self._send(200, json.dumps(release).encode())
            return
        if self.path == "/repos/owner/empty/releases/latest":
            self._send(404, b'{"message":"Not Found"}')
            return
        if self.path == "/assets/1":
            if not self._authorized() or self.headers.get("Accept") != "application/octet-stream":
                self._send(403)
                return
            self._send(200, PAYLOAD, "application/octet-stream")
            return
        if self.path == "/download/MLLauncher.exe":
            self._send(200, PAYLOAD, "application/octet-stream")
            return
        self._send(404)


class UpdatesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "ROOT"
        self.app = App(self.root)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), GithubHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.service = self.make_service(repo="owner/ml-launcher", token=TOKEN)

    def _shutdown(self):
        self.server.shutdown()
        self.server.server_close()

    def make_service(self, *, repo: str = "owner/ml-launcher", token: str = TOKEN) -> UpdateService:
        self.app.config.patch_section("updates", {
            "repo": repo,
            "token": token,
            "api": self.base,
            "asset": "MLLauncher.exe",
        })
        return UpdateService(self.app)

    def json(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if data else {}
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.app_server.server_port}{path}",
            data=data, headers=headers, method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")

    # ------------------------------------------------------------- версии
    def test_normalize_and_compare_versions(self):
        self.assertEqual(normalize_version("v1.4.0"), "1.4.0")
        self.assertEqual(normalize_version("  V2.0 "), "2.0")
        self.assertTrue(is_newer("1.4.0", "1.3.1"))
        self.assertTrue(is_newer("v1.10.0", "1.9.9"))
        self.assertFalse(is_newer("1.3.1", "1.3.1"))
        self.assertFalse(is_newer("1.3.0", "1.3.1"))
        self.assertTrue(is_newer("1.4.0", "1.4.0-beta"))
        self.assertFalse(is_newer("1.4.0-beta", "1.4.0"))
        self.assertEqual(version_key("1.4.0")[0], (1, 4, 0))

    def test_release_asset_prefers_exe_name(self):
        release = {"assets": [
            {"name": "readme.txt"},
            {"name": "MLLauncher.exe", "size": 10},
            {"name": "other.exe", "size": 20},
        ]}
        self.assertEqual(release_asset(release)["name"], "MLLauncher.exe")
        fallback = {"assets": [{"name": "notes.md"}, {"name": "setup.exe"}]}
        self.assertEqual(release_asset(fallback)["name"], "setup.exe")
        self.assertIsNone(release_asset({"assets": []}))

    def test_asset_sha256_parsing(self):
        self.assertEqual(asset_sha256({"digest": f"sha256:{PAYLOAD_SHA}"}), PAYLOAD_SHA)
        self.assertEqual(asset_sha256({"digest": "sha256:zzz"}), "")
        self.assertEqual(asset_sha256({}), "")

    # ------------------------------------------------------------- проверка
    def test_check_reports_available_update(self):
        result = self.service.check(current="1.3.1")
        self.assertTrue(result["available"])
        self.assertEqual(result["latest"], "1.4.0")
        self.assertEqual(result["asset"]["sha256"], PAYLOAD_SHA)
        self.assertIn("обновления", result["notes"])
        # Кэш переживает пересоздание сервиса.
        again = UpdateService(self.app)
        self.assertTrue(again.last()["available"])

    def test_check_without_token_gets_401(self):
        service = self.make_service(token="")
        service.token = lambda: ""
        with self.assertRaises(UpdateError) as ctx:
            service.check(current="1.3.1")
        self.assertIn("токен", str(ctx.exception))

    def test_check_without_releases(self):
        service = self.make_service(repo="owner/empty")
        with self.assertRaises(UpdateError) as ctx:
            service.check(current="1.3.1")
        self.assertIn("релиз", str(ctx.exception))

    def test_check_rejects_bad_repo(self):
        service = self.make_service(repo="not a repo")
        with self.assertRaises(UpdateError):
            service.check(current="1.3.1")

    # ------------------------------------------------------------- загрузка
    def test_download_verifies_sha256_and_remembers_pending(self):
        info = self.service.check(current="1.3.1")
        task = Task(id="t1", kind="update", title="Обновление")
        pending = self.service.download(task, info=info)
        dest = Path(pending["path"])
        self.assertTrue(dest.is_file())
        self.assertEqual(dest.read_bytes(), PAYLOAD)
        self.assertEqual(pending["version"], "1.4.0")
        self.assertEqual(self.service.pending()["version"], "1.4.0")
        self.assertEqual(self.service.status()["pending_version"], "1.4.0")
        self.assertEqual(task.percent, 100.0)
        self.assertIn("SHA-256", "\n".join(task.logs))

    def test_download_detects_broken_checksum(self):
        info = self.service.check(current="1.3.1")
        info = {**info, "asset": {**info["asset"], "sha256": "0" * 64}}
        task = Task(id="t2", kind="update", title="Обновление")
        with self.assertRaises(UpdateError):
            self.service.download(task, info=info)
        self.assertIsNone(self.service.pending())
        leftovers = list((self.root / "updates").glob("MLLauncher-*.exe"))
        self.assertEqual(leftovers, [])

    def test_download_requires_newer_version(self):
        info = self.service.check(current="1.4.0")
        self.assertFalse(info["available"])
        task = Task(id="t3", kind="update", title="Обновление")
        with self.assertRaises(UpdateError):
            self.service.download(task, info=info)

    # ------------------------------------------------------------ установка
    def test_install_requires_frozen_exe(self):
        info = self.service.check(current="1.3.1")
        self.service.download(Task(id="t4", kind="update", title="x"), info=info)
        with self.assertRaises(UpdateError) as ctx:
            self.service.install()
        self.assertIn("собранного", str(ctx.exception))

    def test_apply_script_replaces_exe_and_restarts(self):
        script = self.service.apply_script(
            target=Path(r"C:\Games\ML\MLLauncher.exe"),
            source=Path(r"C:\Games\ML\update\MLLauncher-1.4.0.exe"),
            args=["--root", r"C:\Games\ML\data"],
            pid=4242,
            version="1.4.0",
        )
        self.assertIn("MLLauncher.exe", script)
        self.assertIn("MLLauncher-1.4.0.exe", script)
        self.assertIn("Get-Process -Id 4242", script)
        self.assertIn("Move-Item", script)
        self.assertIn("Start-Process", script)
        self.assertIn('"--root"', script)
        self.assertIn("1.4.0", script)

    def test_clean_environment_drops_pyinstaller_vars(self):
        import os

        from launcher.updates import clean_environment

        injected = {
            "_PYI_PARENT_PROCESS_LEVEL": "1",
            "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEI123",
            "_PYI_ARCHIVE_FILE": r"C:\App\app.exe",
            "_MEIPASS": r"C:\Temp\_MEI123",
            "_MEIPASS2": "legacy",
            "ML_CLEAN_TEST": "keep",
        }
        saved = {key: os.environ.get(key) for key in injected}
        try:
            os.environ.update(injected)
            env = clean_environment()
            for key in ("_PYI_PARENT_PROCESS_LEVEL", "_PYI_APPLICATION_HOME_DIR",
                        "_PYI_ARCHIVE_FILE", "_MEIPASS", "_MEIPASS2"):
                self.assertNotIn(key, env)
            self.assertEqual(env.get("ML_CLEAN_TEST"), "keep")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_apply_script_handles_empty_arguments(self):
        # Двойной клик: аргументов нет, Start-Process нельзя передавать NULL.
        script = self.service.apply_script(
            target=Path(r"C:\Games\ML\MLLauncher.exe"),
            source=Path(r"C:\Games\ML\update\MLLauncher-1.4.3.exe"),
            args=[],
            pid=1,
            version="1.4.3",
        )
        self.assertIn("function Start-Launcher", script)
        self.assertIn("if ($arguments)", script)
        self.assertIn("Start-Process -FilePath $target -WorkingDirectory $workDir", script)
        self.assertNotIn("-ArgumentList $line", script.split("function Start-Launcher")[0])

    def test_pending_ignores_missing_file(self):
        info = self.service.check(current="1.3.1")
        pending = self.service.download(Task(id="t5", kind="update", title="x"), info=info)
        Path(pending["path"]).unlink()
        self.assertIsNone(self.service.pending())

    # ---------------------------------------------------------------- REST
    def test_server_update_routes(self):
        # Лаунчер «старой» версии должен увидеть релиз 1.4.0.
        self.app.version = "1.3.1"
        self.app_server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(ServerState(self.app))
        )
        threading.Thread(target=self.app_server.serve_forever, daemon=True).start()
        self.addCleanup(self.app_server.server_close)
        self.addCleanup(self.app_server.shutdown)

        status, data = self.json("GET", "/api/update")
        self.assertEqual(status, 200)
        self.assertEqual(data["update"]["repo"], "owner/ml-launcher")
        self.assertFalse(data["update"]["supported"])

        status, data = self.json("POST", "/api/update/check", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["update"]["latest"], "1.4.0")

        status, data = self.json("POST", "/api/update/apply", {})
        self.assertEqual(status, 409)

        status, data = self.json("POST", "/api/update/download", {"version": "1.4.0"})
        self.assertEqual(status, 200)
        task_id = data["task"]["id"]
        deadline = __import__("time").time() + 20
        state = None
        while __import__("time").time() < deadline:
            _, current = self.json("GET", f"/api/tasks/{task_id}")
            state = current["task"]["status"]
            if state not in ("queued", "running"):
                break
            __import__("time").sleep(0.1)
        self.assertEqual(state, "done")


class ConfigMigrationTest(unittest.TestCase):
    def test_old_check_updates_moves_into_updates_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "launcher_config.json"
            path.write_text(json.dumps({"check_updates": False}), encoding="utf-8")
            config = Config(path)
            self.assertFalse(config.get("updates")["auto_check"])
            # Повторная правка не перекрывается старой миграцией.
            config.patch_section("updates", {"auto_check": True})
            self.assertTrue(Config(path).get("updates")["auto_check"])

    def test_public_config_hides_update_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "launcher_config.json"
            config = Config(path)
            config.patch_section("updates", {"token": "super-secret", "repo": "a/b"})
            public = config.public()
            self.assertEqual(public["updates"]["token_set"], True)
            self.assertNotIn("token", public["updates"])


if __name__ == "__main__":
    unittest.main()
