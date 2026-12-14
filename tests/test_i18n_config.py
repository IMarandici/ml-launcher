import json
import tempfile
import unittest
from pathlib import Path

from launcher.config import Config, DEFAULT_CONFIG
from launcher.i18n import I18n
from launcher.net import DEFAULT_MIRROR
from launcher.util import read_json


class I18nTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.extra = Path(self.tmp.name) / "locales"
        self.extra.mkdir()
        self.i18n = I18n(self.extra, default="ru")
        self.addCleanup(self.tmp.cleanup)

    def test_default_language_is_russian(self):
        self.assertEqual(self.i18n.resolve(None), "ru")
        self.assertEqual(self.i18n.resolve("en"), "en")
        self.assertEqual(self.i18n.t("profiles.launch"), "Играть")
        self.assertEqual(self.i18n.t("profiles.launch", lang="en"), "Play")

    def test_unknown_language_falls_back_to_russian(self):
        self.assertEqual(self.i18n.resolve("de"), "ru")
        self.assertEqual(self.i18n.t("profiles.launch", lang="de"), "Играть")

    def test_english_is_available_and_first_is_russian(self):
        codes = [item["code"] for item in self.i18n.available_languages()]
        self.assertIn("ru", codes)
        self.assertIn("en", codes)
        self.assertEqual(codes[0], "ru")

    def test_placeholders_are_formatted(self):
        self.assertEqual(
            self.i18n.t("profiles.count", lang="en", count=3), "Profiles: 3"
        )
        self.assertEqual(
            self.i18n.t("profiles.count", lang="ru", count=5), "Профилей: 5"
        )

    def test_missing_key_returns_key(self):
        self.assertEqual(self.i18n.t("no.such.key"), "no.such.key")

    def test_steam_labels_are_translated(self):
        self.assertEqual(self.i18n.t("profiles.steam"), "Играть через Steam")
        self.assertEqual(self.i18n.t("steam.play", lang="en"), "Play via Steam")
        self.assertEqual(self.i18n.t("settings.color_advanced"), "Точная настройка цвета")

    def test_install_notifications_are_kind_specific(self):
        self.assertEqual(
            self.i18n.t("mods.install_started_resourcepack"), "Загрузка ресурспака началась"
        )
        self.assertEqual(
            self.i18n.t("mods.install_started_shader", lang="en"),
            "Shader download started",
        )

    def test_extra_locale_is_extensible(self):
        payload = {
            "_meta": {"code": "fr", "name": "Français", "native": "Français"},
            "profiles.launch": "Jouer",
        }
        (self.extra / "fr.json").write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
        self.i18n.reload()
        self.assertIn("fr", [l["code"] for l in self.i18n.available_languages()])
        self.assertEqual(self.i18n.t("profiles.launch", lang="fr"), "Jouer")
        # остальные ключи берутся из русского фолбэка
        self.assertEqual(self.i18n.t("common.save", lang="fr"), "Сохранить")

    def test_locale_files_have_no_duplicate_keys(self):
        import collections

        for name in ("ru", "en"):
            path = self.i18n.locales / f"{name}.json" if hasattr(self.i18n, "locales") else None
            if path is None or not path.is_file():
                path = Path(__file__).resolve().parent.parent / "launcher" / "locales" / f"{name}.json"
            pairs = json.loads(path.read_text("utf-8"), object_pairs_hook=lambda items: items)
            keys = [key for key, _ in pairs]
            duplicates = [key for key, count in collections.Counter(keys).items() if count > 1]
            self.assertFalse(duplicates, f"{name}.json: повторяющиеся ключи {duplicates}")

    def test_dictionaries_have_same_keys(self):
        ru = set(self.i18n.dictionary("ru"))
        en = set(self.i18n.dictionary("en"))
        missing_en = ru - en
        missing_ru = en - ru
        self.assertFalse(missing_en, f"нет в en: {sorted(missing_en)[:10]}")
        self.assertFalse(missing_ru, f"нет в ru: {sorted(missing_ru)[:10]}")


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_defaults_and_persistence(self):
        config = Config(self.root / "launcher_config.json")
        self.assertEqual(config.get("language"), "ru")
        self.assertEqual(config.get("network", {}).get("download_source"), "official")
        config.set("language", "en")
        again = Config(self.root / "launcher_config.json")
        self.assertEqual(again.get("language"), "en")

    def test_glass_theme_is_off_by_default_and_persists(self):
        config = Config(self.root / "launcher_config.json")
        self.assertFalse(config.get("ui", {}).get("glass"))
        config.patch_section("ui", {"glass": True})
        self.assertTrue(Config(self.root / "launcher_config.json").get("ui", {}).get("glass"))

    def test_legacy_auto_source_is_migrated_once(self):
        path = self.root / "launcher_config.json"
        path.write_text(json.dumps({"network": {"download_source": "auto"}}), "utf-8")
        config = Config(path)
        self.assertEqual(config.get("network", {}).get("download_source"), "official")

        # Явный выбор auto после миграции сохраняется.
        config.patch_section("network", {"download_source": "auto"})
        again = Config(path)
        self.assertEqual(again.get("network", {}).get("download_source"), "auto")

    def test_legacy_default_mirror_is_migrated_once(self):
        path = self.root / "launcher_config.json"
        path.write_text(
            json.dumps({"network": {"mirror": "https://bmclapi2.bangbang93.com"}}),
            "utf-8",
        )
        config = Config(path)
        self.assertEqual(config.get("network", {}).get("mirror"), DEFAULT_MIRROR)

        # Вручную выбранное зеркало не перезаписывается.
        custom = self.root / "custom.json"
        custom.write_text(
            json.dumps({"network": {"mirror": "https://mirror.example/base"}}),
            "utf-8",
        )
        config = Config(custom)
        self.assertEqual(
            config.get("network", {}).get("mirror"), "https://mirror.example/base"
        )

    def test_deep_merge_keeps_defaults(self):
        config = Config(self.root / "launcher_config.json")
        config.update({"memory": {"xmx": "8G"}})
        self.assertEqual(config.get("memory", {}).get("xms"), DEFAULT_CONFIG["memory"]["xms"])
        self.assertEqual(config.get("memory", {}).get("xmx"), "8G")

    def test_public_hides_secrets(self):
        config = Config(self.root / "launcher_config.json")
        config.set("curseforge_api_key", "secret-key")
        config.save_accounts([{
            "id": "a1", "type": "msa", "username": "Steve", "uuid": "u",
            "access_token": "token", "refresh_token": "refresh", "expires_at": 1,
        }])
        public = config.public()
        self.assertNotIn("curseforge_api_key", public)
        self.assertTrue(public["curseforge_api_key_set"])
        self.assertNotIn("access_token", public["accounts"][0])
        self.assertNotIn("refresh_token", public["accounts"][0])

    def test_legacy_microsoft_client_id_is_cleared(self):
        path = self.root / "launcher_config.json"
        path.write_text(
            json.dumps({"microsoft_client_id": "00000000402b5328"}), "utf-8"
        )
        config = Config(path)
        self.assertEqual(config.get("microsoft_client_id"), "")
        self.assertEqual(read_json(path)["microsoft_client_id"], "")

    def test_discord_default_application_id_is_applied_once(self):
        path = self.root / "launcher_config.json"
        path.write_text(
            json.dumps({"discord": {"enabled": True, "client_id": ""}}), "utf-8"
        )
        config = Config(path)
        discord = config.get("discord")
        self.assertEqual(discord["client_id"], DEFAULT_CONFIG["discord"]["client_id"])
        self.assertTrue(discord["default_id_applied"])

        # После миграции пустое поле — осознанный выбор пользователя.
        config.patch_section("discord", {"client_id": ""})
        again = Config(path)
        self.assertEqual(again.get("discord")["client_id"], "")

    def test_custom_discord_application_id_is_kept(self):
        path = self.root / "launcher_config.json"
        path.write_text(
            json.dumps({"discord": {"client_id": "111111111111111111"}}), "utf-8"
        )
        config = Config(path)
        self.assertEqual(config.get("discord")["client_id"], "111111111111111111")

    def test_custom_microsoft_client_id_is_kept(self):
        path = self.root / "launcher_config.json"
        path.write_text(
            json.dumps({"microsoft_client_id": "11111111-2222-3333-4444-555555555555"}),
            "utf-8",
        )
        config = Config(path)
        self.assertEqual(
            config.get("microsoft_client_id"),
            "11111111-2222-3333-4444-555555555555",
        )

    def test_config_file_is_valid_json(self):
        config = Config(self.root / "launcher_config.json")
        config.set("language", "en")
        data = read_json(self.root / "launcher_config.json")
        self.assertEqual(data["language"], "en")


if __name__ == "__main__":
    unittest.main()
