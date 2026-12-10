"""Проверка лаунчера на реальных публичных API.

Без флагов — только чтение манифестов (быстро).
--full — реальная установка Fabric 1.20.1 + портативной Java 17.
--forge — дополнительно реальная установка Forge 1.20.1.

Запуск: python scripts/live_check.py [--full] [--forge] [--root PATH]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from launcher.app import App  # noqa: E402


class PrintTask:
    def __init__(self, title=""):
        self.title = title
        self.percent = 0
        self.stage = ""
        self.detail = ""
        self.last = -1

    def progress(self, percent=None, *, stage=None, detail=None):
        if percent is not None:
            self.percent = percent
        if stage is not None:
            self.stage = stage
        if detail is not None:
            self.detail = detail
        step = int(self.percent // 10)
        if step != self.last:
            self.last = step
            print(f"    {self.percent:5.1f}%  {self.stage:<24} {self.detail[:70]}")

    def log(self, message):
        print(f"    · {message}")

    def check_cancelled(self):
        return None


def ok(name, value=""):
    print(f"[ OK ] {name}{(': ' + str(value)) if value else ''}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--forge", action="store_true")
    parser.add_argument("--mc", default="1.20.1")
    parser.add_argument("--fabric", default="")
    args = parser.parse_args()

    root = Path(args.root) if args.root else Path(tempfile.mkdtemp(prefix="ml-live-"))
    print(f"ROOT_DIR: {root}")
    app = App(root)
    started = time.time()
    ok("источник загрузок", f"{app.http.source_mode()}, зеркало {app.http.mirror_base()}")
    sources = app.http.test_sources(timeout=8)
    for label, key in (("официальный сервер", "official"), ("зеркало", "mirror")):
        item = sources[key]
        ok(label, f"{item['ms']} мс" if item.get("ok") else str(item.get("error"))[:80])

    manifest = app.minecraft.manifest()
    ok("манифест Mojang", f"{len(manifest['versions'])} версий")
    releases = app.minecraft.list_versions()
    ok("список релизов", f"{len(releases)} шт., последний {releases[0]['id']}")

    resolved = app.minecraft.resolve(args.mc)
    ok("resolve vanilla", f"{resolved.main_class}, библиотек: {len(resolved.libraries)}")
    ok("клиент", resolved.client_jar)
    ok("assetIndex", resolved.asset_index_id)

    fabric_versions = app.loaders.fabric_versions(args.mc)
    ok("Fabric meta", f"{len(fabric_versions)} версий, последняя {fabric_versions[0]['version']}")
    fabric_version = args.fabric or next(
        (v["version"] for v in fabric_versions if v.get("stable")),
        fabric_versions[0]["version"],
    )

    forge = app.loaders.forge_versions(args.mc)
    ok("Forge maven", f"{len(forge)} версий, последняя {forge[0]['version'] if forge else '—'}")

    neoforge = app.loaders.neoforge_versions("1.21.1")
    ok("NeoForge maven", f"{len(neoforge)} версий для 1.21.1, последняя {neoforge[0]['version'] if neoforge else '—'}")

    assets = app.http.get_json(
        "https://api.adoptium.net/v3/assets/latest/17/hotspot?os=windows&architecture=x64&image_type=jdk"
    )
    ok("Adoptium Java 17", assets[0]["binary"]["package"]["name"])

    if args.full:
        print("\n=== Установка Fabric + версия + Java ===")
        task = PrintTask()
        version_id = app.loaders.install_fabric(args.mc, fabric_version, task)
        ok("профиль Fabric", version_id)
        summary = app.minecraft.ensure_version(version_id, task)
        ok("версия установлена", f"{summary['id']}, библиотек {len(summary['libraries'])}")
        java = app.java.ensure_java(summary["java_major"], task)
        ok("Java", java)
        proc = subprocess.run([str(java), "-version"], capture_output=True, text=True)
        ok("java -version", (proc.stderr or proc.stdout).splitlines()[0])

        profile = app.profiles.create({
            "name": "Live Fabric",
            "mc_version": args.mc,
            "loader": "fabric",
            "loader_version": fabric_version,
        })
        profile["version_id"] = version_id
        app.profiles.save(profile)
        ok("is_ready", app.profiles.is_ready(profile))
        account = app.accounts.add_offline("DevPlayer")
        command, info = app.launch.build(profile, account)
        ok("команда запуска", f"{len(command)} аргументов, classpath {info['classpath_count']} файлов")

    if args.forge:
        print("\n=== Установка Forge ===")
        forge_version = forge[0]["version"] if forge else ""
        task = PrintTask()
        forge_id = app.loaders.install_forge(args.mc, forge_version, task)
        ok("профиль Forge", forge_id)
        summary = app.minecraft.ensure_version(forge_id, task)
        ok("версия Forge", f"{summary['id']}, mainClass {summary['main_class']}")

    print(f"\nГотово за {time.time() - started:.1f} с. ROOT_DIR: {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
