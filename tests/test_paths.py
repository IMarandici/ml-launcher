import tempfile
import unittest
from pathlib import Path

from launcher.app import App
from launcher.paths import PathEscapeError, Paths, _plain_path, validate_id


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = Paths(self.root / "ROOT")
        self.paths.prepare()
        self.addCleanup(self.tmp.cleanup)

    def test_prepare_creates_isolated_tree(self):
        for directory in (
            self.paths.runtimes, self.paths.assets, self.paths.libraries,
            self.paths.versions, self.paths.profiles, self.paths.exports,
            self.paths.temp, self.paths.logs,
        ):
            self.assertTrue(directory.is_dir(), directory)
            self.assertEqual(directory.parent, self.paths.root)

    def test_inside_paths_allowed(self):
        target = self.paths.ensure(self.paths.profiles / "abc" / "mods")
        self.assertEqual(target, (self.root / "ROOT" / "profiles" / "abc" / "mods").resolve())

    def test_relative_path_is_resolved_against_root(self):
        target = self.paths.ensure("profiles/abc/mods")
        self.assertTrue(str(target).startswith(str(self.paths.root)))

    def test_parent_traversal_rejected(self):
        with self.assertRaises(PathEscapeError):
            self.paths.ensure("../outside.txt")
        with self.assertRaises(PathEscapeError):
            self.paths.ensure(self.root / "outside.txt")

    def test_absolute_outside_rejected(self):
        outside = Path.home() / "ml-outside-test.txt"
        with self.assertRaises(PathEscapeError):
            self.paths.ensure(outside)

    def test_join_rejects_separators_and_dots(self):
        for bad in ("..", ".", "a/b", "a\\b", "C:\\Windows", ""):
            with self.assertRaises(PathEscapeError):
                self.paths.join(self.paths.profiles, bad)

    def test_ids_validated(self):
        self.assertEqual(validate_id("my-profile_1.0"), "my-profile_1.0")
        for bad in ("../x", "a/b", "x\\y", "", "na me", "x" * 65):
            with self.assertRaises(ValueError):
                validate_id(bad)

    def test_profile_and_version_dirs(self):
        self.assertEqual(self.paths.profile_dir("p1"), self.paths.profiles / "p1")
        self.assertEqual(self.paths.version_dir("1.20.1"), self.paths.versions / "1.20.1")
        with self.assertRaises(ValueError):
            self.paths.profile_dir("../../evil")
        with self.assertRaises(ValueError):
            self.paths.version_dir("1.20.1/../../evil")

    def test_export_filename_sanitized(self):
        target = self.paths.export_file("../../etc/passwd")
        self.assertEqual(target.parent, self.paths.exports)
        self.assertTrue(target.name.endswith(".zip"))

    def test_export_filename_keeps_mrpack_extension(self):
        target = self.paths.export_file("../../ms/mypack.mrpack")
        self.assertEqual(target.parent, self.paths.exports)
        self.assertEqual(target.name, "mypack.mrpack")

    def test_relative_is_inside_root(self):
        target = self.paths.profiles / "p" / "launcher-profile.json"
        self.assertEqual(self.paths.relative(target), "profiles/p/launcher-profile.json")

    def test_extended_length_prefix_is_normalized(self):
        # На Windows resolve() у длинных путей может вернуть \\?\C:\... —
        # такой путь обязан считаться находящимся внутри ROOT_DIR.
        plain = self.paths.temp / "file.txt"
        prefixed = Path("\\\\?\\" + str(plain))
        self.assertEqual(_plain_path(prefixed), plain)
        target = self.paths.ensure(prefixed)
        self.assertEqual(target, plain)
        self.assertEqual(self.paths.relative(prefixed), "temp/file.txt")

    def test_unc_extended_prefix_is_normalized(self):
        unc = Path("\\\\?\\UNC\\server\\share\\file.txt")
        self.assertEqual(str(_plain_path(unc)), "\\\\server\\share\\file.txt")


class AppIsolationTest(unittest.TestCase):
    def test_app_writes_only_to_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            app = App(root)
            app.config.set("language", "en")
            app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
            files = [p for p in root.rglob("*") if p.is_file()]
            self.assertTrue(any(p.name == "launcher_config.json" for p in files))
            self.assertTrue(any(p.name == "launcher-profile.json" for p in files))
            for file in files:
                file.resolve().relative_to(root.resolve())


if __name__ == "__main__":
    unittest.main()
