import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from launcher.app import App
from launcher.launch import LaunchError, join_arguments, split_args
from launcher.minecraft import BOOTSTRAP_MAIN, Library, ResolvedVersion


class FakeProcess:
    pid = 4242

    def wait(self):
        return 0

    def poll(self):
        return 0

    def terminate(self):
        return None


class LaunchBuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)

        self.profile = self.app.profiles.create({
            "name": "Pack", "mc_version": "1.20.1",
            "memory": {"inherit": False, "xms": "1G", "xmx": "2G", "jvm_args": "-XX:+UseG1GC"},
            "window": {"inherit": False, "width": 1280, "height": 720},
        })

        # фиктивные файлы версии
        version_dir = self.app.paths.versions / "1.20.1"
        version_dir.mkdir(parents=True)
        self.client = version_dir / "client.jar"
        self.client.write_bytes(b"client")
        self.lib = self.app.paths.libraries / "org" / "lwjgl" / "lwjgl.jar"
        self.lib.parent.mkdir(parents=True)
        self.lib.write_bytes(b"lib")
        self.natives = version_dir / "natives"
        self.natives.mkdir()
        self.java = self.app.paths.runtimes / "java-17" / "bin" / "java.exe"
        self.java.parent.mkdir(parents=True)
        self.java.write_bytes(b"java")

        self.resolved = ResolvedVersion(
            id="1.20.1",
            kind="release",
            main_class="net.minecraft.client.main.Main",
            libraries=[Library(name="org.lwjgl:lwjgl", path=self.lib)],
            arguments={
                "game": [
                    "--username", "${auth_player_name}",
                    "--gameDir", "${game_directory}",
                    "--width", "${resolution_width}",
                    "--height", "${resolution_height}",
                ],
                "jvm": [
                    "-Djava.library.path=${natives_directory}",
                    "-cp", "${classpath}",
                ],
            },
            asset_index_id="5",
            client_jar=self.client,
            java_major=17,
            natives_dir=self.natives,
        )
        self.app.minecraft.resolve = lambda vid, features=None: self.resolved
        self.app.java.ensure_java = lambda major, task=None: self.java
        self.account = self.app.accounts.add_offline("Steve")

    def test_running_ignores_finished_processes(self):
        class AliveProcess(FakeProcess):
            pid = 101

            def poll(self):
                return None

        class DeadProcess(FakeProcess):
            pid = 202

            def poll(self):
                return 0

        alive = AliveProcess()
        self.app.launch._processes = {"p1": alive, "p2": DeadProcess()}
        self.assertEqual(self.app.launch.running(), {"p1": 101})
        self.assertTrue(self.app.launch.stop("p1"))
        self.assertFalse(self.app.launch.stop("p2"))

    def test_build_full_command(self):
        command, info = self.app.launch.build(self.profile, self.account)
        self.assertEqual(command[0], str(self.java))
        self.assertIn("-Xms1G", command)
        self.assertIn("-Xmx2G", command)
        self.assertIn("-XX:+UseG1GC", command)
        self.assertIn(f"-Djava.library.path={self.natives}", command)
        self.assertIn("--username", command)
        self.assertEqual(command[command.index("--username") + 1], "Steve")
        self.assertEqual(command[command.index("--gameDir") + 1], str(self.app.paths.profile_dir(self.profile["id"])))
        self.assertEqual(command[command.index("--width") + 1], "1280")
        self.assertEqual(command[command.index("--height") + 1], "720")
        self.assertIn("net.minecraft.client.main.Main", command)
        self.assertFalse(any("${" in arg for arg in command), "остались неподставленные переменные")
        self.assertEqual(info["classpath_count"], 2)
        self.assertTrue(info["game_dir"].startswith(str(self.root)))

    def test_bootstrap_classpath_uses_patched_client(self):
        self.resolved.main_class = BOOTSTRAP_MAIN
        self.resolved.launch_jar = None
        classpath = self.app.launch._classpath(self.resolved)
        self.assertNotIn(str(self.client), classpath.split(os.pathsep))

        patched = self.app.paths.libraries / "net" / "minecraftforge" / "forge" / "x" / "forge-x-client.jar"
        patched.parent.mkdir(parents=True)
        patched.write_bytes(b"jar")
        self.resolved.launch_jar = patched
        classpath = self.app.launch._classpath(self.resolved)
        entries = classpath.split(os.pathsep)
        self.assertIn(str(patched), entries)
        self.assertNotIn(str(self.client), entries)

    def test_clientid_and_xuid_placeholders(self):
        self.resolved.arguments["game"] += [
            "--clientId", "${clientid}", "--xuid", "${auth_xuid}",
        ]
        account = dict(self.account, client_id="cid-1", xuid="2535400000000000")
        command, _ = self.app.launch.build(self.profile, account)
        self.assertEqual(command[command.index("--clientId") + 1], "cid-1")
        self.assertEqual(command[command.index("--xuid") + 1], "2535400000000000")
        self.assertFalse(any("${" in arg for arg in command))

    def test_memory_inherits_global(self):
        profile = self.app.profiles.get(self.profile["id"])
        profile["memory"] = {"inherit": True, "xms": "", "xmx": "", "jvm_args": ""}
        self.app.config.update({"memory": {"xms": "3G", "xmx": "6G"}})
        command, _ = self.app.launch.build(profile, self.account)
        self.assertIn("-Xms3G", command)
        self.assertIn("-Xmx6G", command)

    def test_legacy_minecraft_arguments(self):
        resolved = self.resolved
        resolved.arguments = {}
        resolved.minecraft_arguments = "--username ${auth_player_name} --gameDir ${game_directory}"
        command, _ = self.app.launch.build(self.profile, self.account)
        self.assertIn("--username", command)
        self.assertEqual(command[command.index("--username") + 1], "Steve")
        self.assertEqual(command[command.index("--gameDir") + 1], str(self.app.paths.profile_dir(self.profile["id"])))
        self.assertIn(f"-Djava.library.path={self.natives}", command)
        self.assertIn("-cp", command)

    def test_server_join_arguments_by_version(self):
        self.assertEqual(
            join_arguments("1.20.1", "play.example.org:25565"),
            ["--quickPlayMultiplayer", "play.example.org:25565"],
        )
        self.assertEqual(
            join_arguments("1.12.2", "play.example.org"),
            ["--server", "play.example.org", "--port", "25565"],
        )
        self.assertEqual(join_arguments("1.20.1", ""), [])

    def test_build_with_server_uses_quick_play(self):
        command, info = self.app.launch.build(
            self.profile, self.account, server="127.0.0.1:25565"
        )
        self.assertIn("--quickPlayMultiplayer", command)
        self.assertEqual(
            command[command.index("--quickPlayMultiplayer") + 1],
            "127.0.0.1:25565",
        )
        self.assertEqual(info["server"], "127.0.0.1:25565")

    def test_missing_files_raise(self):
        self.lib.unlink()
        with self.assertRaises(LaunchError):
            self.app.launch.build(self.profile, self.account)

    def test_launch_spawns_process_and_writes_log(self):
        self.app.profiles.is_ready = lambda profile: True
        with mock.patch("launcher.launch.subprocess.Popen", return_value=FakeProcess()) as popen:
            info = self.app.launch.launch(self.profile["id"])
        self.assertTrue(popen.called)
        self.assertEqual(info["pid"], 4242)
        log_path = self.root / info["log"]
        # ждём, пока фоновый поток закроет файл лога (иначе Windows не даст
        # удалить временную папку)
        import time

        for _ in range(100):
            if self.profile["id"] not in self.app.launch._processes:
                break
            time.sleep(0.02)
        time.sleep(0.05)
        self.assertTrue(log_path.is_file())
        self.assertEqual(log_path.parent, self.app.paths.profile_dir(self.profile["id"]) / "logs")

    def test_launch_requires_ready_profile(self):
        with self.assertRaises(LaunchError):
            self.app.launch.launch(self.profile["id"])

    def test_split_args(self):
        self.assertEqual(split_args('-XX:+UseG1GC -Xmx4G "two words"'),
                         ["-XX:+UseG1GC", "-Xmx4G", "two words"])

    def test_sanitize_command_hides_token(self):
        from launcher.launch import sanitize_command

        text = sanitize_command(["--accessToken", "supersecret", "--version", "1.20.1"])
        self.assertNotIn("supersecret", text)
        self.assertIn("***", text)


if __name__ == "__main__":
    unittest.main()
