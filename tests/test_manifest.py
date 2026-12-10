import sys
import tempfile
import unittest
from pathlib import Path

from launcher.app import App
from launcher.minecraft import (
    BOOTSTRAP_MAIN,
    LIBRARIES_URL,
    maven_path,
    os_name,
    rules_allow,
)


def meta_parent():
    return {
        "id": "1.20.1",
        "type": "release",
        "mainClass": "net.minecraft.client.main.Main",
        "javaVersion": {"majorVersion": 17},
        "downloads": {
            "client": {
                "url": "https://piston.example/client.jar",
                "sha1": "a" * 40,
                "size": 1234,
            }
        },
        "assetIndex": {
            "id": "5",
            "url": "https://piston.example/assets/5.json",
            "sha1": "b" * 40,
        },
        "arguments": {
            "game": ["--username", "${auth_player_name}"],
            "jvm": ["-Djava.library.path=${natives_directory}"],
        },
        "libraries": [
            {
                "name": "org.example:lib:1.0",
                "downloads": {
                    "artifact": {
                        "path": "org/example/lib/1.0/lib-1.0.jar",
                        "url": "https://libs.example/lib-1.0.jar",
                        "sha1": "c" * 40,
                        "size": 10,
                    }
                },
            },
            {
                "name": "org.example:linux-only:1.0",
                "rules": [{"action": "allow", "os": {"name": "plan9"}}],
                "downloads": {
                    "artifact": {
                        "path": "org/example/linux/1.0/linux.jar",
                        "url": "https://libs.example/linux.jar",
                    }
                },
            },
        ],
    }


def meta_loader():
    return {
        "id": "fabric-loader-0.15-1.20.1",
        "inheritsFrom": "1.20.1",
        "mainClass": "net.fabricmc.loader.impl.launch.knot.KnotClient",
        "libraries": [
            {
                "name": "org.example:lib:1.1",
                "url": "https://maven.fabricmc.net/",
                "downloads": {
                    "artifact": {
                        "path": "org/example/lib/1.1/lib-1.1.jar",
                        "url": "https://maven.fabricmc.net/org/example/lib/1.1/lib-1.1.jar",
                    }
                },
            },
            {
                "name": "org.fabricmc:intermediary:1.20.1",
                "downloads": {
                    "artifact": {
                        "path": "org/fabricmc/intermediary/1.20.1/intermediary.jar",
                        "url": "https://maven.fabricmc.net/intermediary.jar",
                    }
                },
            },
        ],
        "arguments": {"game": [], "jvm": []},
    }


class RulesTest(unittest.TestCase):
    def test_empty_rules_allow(self):
        self.assertTrue(rules_allow(None))
        self.assertTrue(rules_allow([]))

    def test_os_rule(self):
        other = "linux" if os_name() == "windows" else "windows"
        self.assertTrue(rules_allow([{"action": "allow", "os": {"name": os_name()}}]))
        self.assertFalse(rules_allow([{"action": "allow", "os": {"name": other}}]))
        self.assertFalse(rules_allow([{"action": "disallow", "os": {"name": os_name()}}]))

    def test_last_matching_rule_wins(self):
        rules = [
            {"action": "allow"},
            {"action": "disallow", "os": {"name": os_name()}},
        ]
        self.assertFalse(rules_allow(rules))

    def test_features(self):
        rules = [{"action": "allow", "features": {"has_custom_resolution": True}}]
        self.assertTrue(rules_allow(rules, {"has_custom_resolution": True}))
        self.assertFalse(rules_allow(rules, {}))

    def test_maven_path(self):
        self.assertEqual(
            maven_path("org.lwjgl:lwjgl:3.3.2"),
            "org/lwjgl/lwjgl/3.3.2/lwjgl-3.3.2.jar",
        )
        self.assertEqual(
            maven_path("org.lwjgl:lwjgl:3.3.2:natives-windows"),
            "org/lwjgl/lwjgl/3.3.2/lwjgl-3.3.2-natives-windows.jar",
        )
        self.assertEqual(
            maven_path("net.minecraftforge:forge:1.20.1-47.2.0:universal@jar"),
            "net/minecraftforge/forge/1.20.1-47.2.0/forge-1.20.1-47.2.0-universal.jar",
        )


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        metas = {"1.20.1": meta_parent(), "fabric-loader-0.15-1.20.1": meta_loader()}
        self.app.minecraft.version_meta = lambda vid: metas[vid]

    def test_loader_inheritance_and_deduplication(self):
        resolved = self.app.minecraft.resolve("fabric-loader-0.15-1.20.1")
        self.assertEqual(resolved.main_class, "net.fabricmc.loader.impl.launch.knot.KnotClient")
        self.assertEqual(resolved.java_major, 17)
        self.assertEqual(resolved.inherits_from, "1.20.1")
        names = {lib.name for lib in resolved.libraries}
        self.assertIn("org.example:lib:1.1", names)
        self.assertNotIn("org.example:lib:1.0", names)
        self.assertNotIn("org.example:linux-only:1.0", names)
        lib11 = next(lib for lib in resolved.libraries if lib.name == "org.example:lib:1.1")
        self.assertTrue(str(lib11.path).endswith("lib-1.1.jar"))
        self.assertTrue(lib11.url.startswith("https://maven.fabricmc.net/"))

    def test_client_jar_uses_parent_version_dir(self):
        resolved = self.app.minecraft.resolve("fabric-loader-0.15-1.20.1")
        self.assertEqual(
            resolved.client_jar,
            self.app.paths.versions / "1.20.1" / "client.jar",
        )

    def test_arguments_are_merged(self):
        resolved = self.app.minecraft.resolve("fabric-loader-0.15-1.20.1")
        self.assertIn("--username", resolved.arguments["game"])
        self.assertIn("-Djava.library.path=${natives_directory}", resolved.arguments["jvm"])

    def test_vanilla_arguments_are_not_duplicated(self):
        resolved = self.app.minecraft.resolve("1.20.1")
        source = meta_parent()["arguments"]
        self.assertEqual(resolved.arguments["game"], source["game"])
        self.assertEqual(resolved.arguments["jvm"], source["jvm"])
        self.assertEqual(resolved.arguments["game"].count("--username"), 1)

    def test_natives_only_library_is_not_added_to_classpath(self):
        meta = meta_parent()
        meta["libraries"] = [
            {
                "name": "net.java.jinput:jinput-platform:2.0.5",
                "natives": {"windows": "natives-windows"},
                "downloads": {
                    "classifiers": {
                        "natives-windows": {
                            "path": "net/java/jinput/jinput-platform/2.0.5/"
                                    "jinput-platform-2.0.5-natives-windows.jar",
                            "url": "https://libs.example/jinput-natives.jar",
                        }
                    }
                },
            },
            {"name": "com.example:plain:2.0"},
        ]
        self.app.minecraft.version_meta = lambda vid: meta
        resolved = self.app.minecraft.resolve("1.20.1")
        names = {lib.name for lib in resolved.libraries}
        self.assertNotIn("net.java.jinput:jinput-platform:2.0.5", names)
        self.assertIn("com.example:plain:2.0", names)
        native = next(
            lib for lib in resolved.libraries
            if lib.name == "net.java.jinput:jinput-platform:2.0.5:natives-windows"
        )
        self.assertTrue(native.is_native)
        self.assertTrue(str(native.path).endswith("jinput-platform-2.0.5-natives-windows.jar"))

    def test_maven_fallback_url(self):
        meta = meta_parent()
        meta["libraries"] = [{"name": "com.example:plain:2.0"}]
        self.app.minecraft.version_meta = lambda vid: meta
        resolved = self.app.minecraft.resolve("1.20.1")
        self.assertEqual(
            resolved.libraries[0].url,
            f"{LIBRARIES_URL}/com/example/plain/2.0/plain-2.0.jar",
        )

    def test_asset_index_and_natives_paths(self):
        resolved = self.app.minecraft.resolve("1.20.1")
        self.assertEqual(resolved.asset_index_id, "5")
        self.assertEqual(resolved.natives_dir, self.app.paths.versions / "1.20.1" / "natives")
        self.assertTrue(str(resolved.client_jar).startswith(str(self.root)))

    def test_installed_detection(self):
        self.assertEqual(self.app.minecraft.installed(), [])
        directory = self.app.paths.versions / "1.20.1"
        directory.mkdir(parents=True)
        (directory / "1.20.1.json").write_text('{"id": "1.20.1", "type": "release"}', "utf-8")
        installed = self.app.minecraft.installed()
        self.assertEqual(installed[0]["id"], "1.20.1")


class PatchedClientTest(unittest.TestCase):
    """Forge/NeoForge 1.17+ нельзя запускать с vanilla client.jar на classpath."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)

    def _touch(self, relative: str):
        target = self.app.paths.libraries.joinpath(*relative.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"jar")
        return target

    def test_forge_patched_client_detected(self):
        full = "1.20.1-47.4.29"
        target = self._touch(
            f"net/minecraftforge/forge/{full}/forge-{full}-client.jar"
        )
        found = self.app.minecraft.patched_client_jar(
            "1.20.1-forge-47.4.29", {"mainClass": BOOTSTRAP_MAIN}
        )
        self.assertEqual(found, target)

    def test_neoforge_has_no_launch_jar(self):
        version = "21.1.268"
        self._touch(
            f"net/neoforged/neoforge/{version}/neoforge-{version}-client.jar"
        )
        # клиентский jar NeoForge дублирует модуль neoforge — не используем его
        self.assertIsNone(
            self.app.minecraft.patched_client_jar(
                f"neoforge-{version}", {"mainClass": BOOTSTRAP_MAIN}
            )
        )

    def test_vanilla_has_no_patched_client(self):
        self.assertIsNone(
            self.app.minecraft.patched_client_jar("1.20.1", {"mainClass": "net.minecraft.client.main.Main"})
        )


if __name__ == "__main__":
    unittest.main()
