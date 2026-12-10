import sys
import tempfile
import unittest
from pathlib import Path

from launcher.app import App
from launcher.java import (
    JavaService,
    mojang_platform_key,
    platform_params,
    safe_relative_path,
    select_mojang_component,
)


class JavaServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name) / "ROOT")
        self.addCleanup(self.tmp.cleanup)

    def _binary_name(self):
        return "javaw.exe" if sys.platform.startswith("win") else "java"

    def test_platform_params(self):
        ose, arch = platform_params()
        self.assertIn(ose, ("windows", "mac", "linux"))
        self.assertIn(arch, ("x64", "aarch64"))

    def test_mojang_runtime_selection(self):
        components = {
            "jre-legacy": [{"version": {"name": "8u51"}}],
            "java-runtime-beta": [{"version": {"name": "17.0.9"}}],
            "java-runtime-gamma": [{"version": {"name": "17.0.21"}}],
            "java-runtime-delta": [{"version": {"name": "21.0.13"}}],
            "java-runtime-epsilon": [{"version": {"name": "25.0.5"}}],
        }
        self.assertEqual(select_mojang_component(components, 8)[0], "jre-legacy")
        self.assertEqual(select_mojang_component(components, 17)[0], "java-runtime-gamma")
        self.assertEqual(select_mojang_component(components, 21)[0], "java-runtime-delta")
        self.assertEqual(select_mojang_component(components, 25)[0], "java-runtime-epsilon")
        self.assertIsNone(select_mojang_component(components, 11))
        self.assertIn(mojang_platform_key(), {"windows-x64", "mac-os", "mac-os-arm64", "linux"})

    def test_safe_relative_path(self):
        self.assertEqual(str(safe_relative_path("bin/java.exe")), str(Path("bin") / "java.exe"))
        self.assertIsNone(safe_relative_path("../outside"))
        self.assertIsNone(safe_relative_path("/absolute"))
        self.assertIsNone(safe_relative_path("C:/windows/system32"))

    def test_find_executable_nested(self):
        runtime = self.app.paths.runtimes / "java-21"
        binary = runtime / "jdk-21.0.1+12" / "bin" / self._binary_name()
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"bin")
        self.assertEqual(self.app.java.find_executable(runtime), binary)

    def test_installed_runtimes(self):
        runtime = self.app.paths.runtimes / "java-17"
        binary = runtime / "bin" / self._binary_name()
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"bin")
        installed = self.app.java.installed()
        self.assertEqual(installed[0]["name"], "java-17")
        self.assertEqual(installed[0]["path"], self.app.paths.relative(binary))

    def test_manual_java_inside_root(self):
        target = self.app.paths.runtimes / "custom" / "bin" / self._binary_name()
        target.parent.mkdir(parents=True)
        target.write_bytes(b"bin")
        self.app.config.set("java_path", self.app.paths.relative(target))
        self.assertEqual(self.app.java.manual_java(), target)
        # ensure_java не идёт в сеть, если указан свой java
        self.app.http.get_json = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network"))
        self.assertEqual(self.app.java.ensure_java(17), target)

    def test_manual_java_outside_root_ignored(self):
        outside = Path(self.tmp.name) / "java.exe"
        outside.write_bytes(b"bin")
        self.app.config.set("java_path", str(outside))
        self.assertIsNone(self.app.java.manual_java())

    def test_ensure_java_uses_existing_runtime(self):
        runtime = self.app.paths.runtimes / "java-21-21.0.1"
        binary = runtime / "bin" / self._binary_name()
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"bin")
        self.app.http.get_json = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network"))
        self.assertEqual(self.app.java.ensure_java(21), binary)


if __name__ == "__main__":
    unittest.main()
