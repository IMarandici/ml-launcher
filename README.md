# ML Launcher

Автономный лаунчер Minecraft для Windows: один exe, интерфейс в собственном окне WebView2,
все данные — только в `ROOT_DIR`. Работает через официальные CDN или зеркала (Millida,
BMCLAPI) и HTTP(S)-прокси.

- Версия: **1.4.7** · сборка: **`dist\MLLauncher.exe`**
- Языки: русский (по умолчанию), английский — переключение на лету
- Репозиторий и релизы: <https://github.com/IMarandici/ml-launcher>
- Нужен только WebView2 (в Windows 10/11 уже установлен). Если окно не открылось,
  лаунчер автоматически использует браузер.

## Быстрый запуск

```powershell
.\dist\MLLauncher.exe --root "D:\MLData"
```

| Параметр | Описание |
| --- | --- |
| `--root <папка>` | Корневая папка (по умолчанию `launcher-data` рядом с exe) |
| `--port <номер>` | Порт интерфейса (`0` — свободный) |
| `--browser` / `--no-browser` | Браузер вместо окна / только локальный сервер |
| `--lang ru\|en`, `--version` | Язык при старте, версия |

`ML_ROOT` задаёт `ROOT_DIR`, если `--root` не указан. Интерфейс слушает только
`127.0.0.1`; API защищено проверкой `Origin`/`Host` и CSP.

## Возможности

### Профили и запуск
- Vanilla, Fabric, Forge, NeoForge; версия из манифеста Mojang (релизы и снимки).
- Своя память Xms/Xmx, JVM-аргументы, наследование глобальных настроек.
- Папка профиля — `profiles\<имя>\` (суффиксы `(2)`, `(3)` при совпадении имён;
  старые id-папки мигрируют при запуске).
- Логи установки и игры обновляются в реальном времени.
- Статус игры обновляется сам: закрыли игру — «Остановить» сменится на «Играть».
- Отмена задач обрывает загрузку (`.part` удаляется), параллельные загрузки и установщик
  Forge/NeoForge; повторный клик не создаёт вторую задачу.

### Аккаунты
- Offline (ник 3–16, детерминированный UUID) и Microsoft (device code → Xbox → XSTS → Minecraft).
- Аватар скина в сайдбаре и списке, быстрое переключение; гость `Player` без аккаунта.
- 3D-предпросмотр скина и плаща; текстуры кэшируются в `cache\`.
- Код входа Microsoft копируется одной кнопкой (или кликом по коду).

### Моды и сборки
- Поиск и установка с Modrinth и CurseForge (нужен API-ключ), зависимости ставятся автоматически.
- Иконки проектов в списке установленного (пачечная загрузка, кэш `cache\mod_icons.json`).
- Названия установленных модов и ресурспаков берутся из их метаданных
  (`fabric.mod.json`, `quilt.mod.json`, `mods.toml`, `pack.mcmeta`), а не из имени файла.
- Карточка мода, ресурспака или шейдера открывает подробности: описание с
  форматированием, галерея, версии, загрузчики, лицензия и ссылки; оттуда можно установить.
- **Каталог сборок** на вкладке «Сборки»: поиск модпаков Modrinth и CurseForge и установка
  в один клик; клик по карточке открывает подробности (описание, версии, загрузчики,
  лицензия, галерея, ссылки). Modrinth ставится из `.mrpack`, CurseForge — из `manifest.json`
  (нужен ключ; автор должен разрешать сторонние загрузки).
- Описание сборки рендерится как на Modrinth: Markdown/HTML через локальные `marked`
  и `DOMPurify` (скрипты и iframe вырезаются).
- Картинки сборки открываются внутри лаунчера: лайтбокс со стрелками, счётчиком и Esc;
  картинки-ссылки в описании открывают свою ссылку.
- Встроенные YouTube-плееры из описания показываются и воспроизводятся на месте;
  iframe разрешён только для YouTube (остальные вырезаются).
- У профилей есть иконки: сборка передаёт свою иконку при установке, а в настройках
  профиля можно выбрать готовую иконку или сбросить её.
- Экспорт профиля в `.zip` (опционально `saves`); импорт `.zip`/`.mrpack` файлом.
- Импорт стартует сразу как задача с прогрессом (поиск → загрузка → файлы → установка);
  отмена удаляет недособранный профиль.

### Сеть и зеркала
- Режимы: `official` (по умолчанию), `auto` (сначала зеркала, затем официальный), `mirror`.
- Millida (`https://api.millida.net/v2`, прокси для РФ), BMCLAPI и резервный BMCLAPI2.
- После двух сетевых отказов официальных серверов лаунчер предлагает перейти на зеркало.
- HTTP(S)-прокси из настроек или системный; «Проверить соединение» показывает задержку
  и доступность серверов входа.
- Вход Microsoft не идёт через файловые зеркала; для блокированных адресов используется
  подбор рабочих IP через DoH, при DPI — VPN или прокси.

### Обновления
- Проверка релиза GitHub, скачивание `MLLauncher.exe` с SHA-256 и перезапуск с подменой
  файла (старый — `.old`, при ошибке откат).
- Авто-проверка при запуске, ручная кнопка, заметки релиза; работает и без аргументов
  (двойной клик).
- Токен нужен только для закрытого репозитория: задаётся в настройках или вшивается при сборке.
- Автообновление доступно только у собранного exe.

### Оформление и языки
- Классическая тема по умолчанию; **Liquid Glass** включается в «Настройки → Оформление»
  и применяется сразу. Плавные переключатели, стеклянные панели, меню и модальные окна.
- RU/EN на лету; свой язык — JSON в `ROOT_DIR\locales\` (копия `ru.json` с `_meta.code`).

## Структура ROOT_DIR

```text
D:\MLData\
├─ launcher_config.json   # настройки, аккаунты, токены
├─ runtimes\ assets\ libraries\ versions\
├─ profiles\<имя>\        # gameDir: mods, config, saves, logs
├─ exports\               # экспортированные .zip
├─ cache\                 # аватары, скины, плащи, иконки модов
├─ updates\               # обновления, pending.json, apply.log
├─ locales\ temp\ logs\   # переводы, временные файлы, launcher.log
└─ webview\               # кэш окна WebView2
```

Пути проверяются в `launcher/paths.py`: выход за `ROOT_DIR` (`..`, абсолютные пути,
недопустимые id) запрещён. Лаунчер не пишет в `%APPDATA%` и `%USERPROFILE%\.minecraft`.

## Разработка

Python 3.12+; для сборки — PyInstaller, pywebview и Pillow (иконка).

```powershell
python -m pip install -r requirements.txt
python -m launcher --root D:\MLData
python -m unittest discover -s tests     # 232 теста
python scripts\live_check.py C:\Temp\ml-live
```

### Сборка и релиз

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\release.ps1 `
    -Version 1.4.6 -Notes "Что нового"
```

Сборка — onefile exe с иконкой и version-ресурсом; консоль скрывается (`FreeConsole`).
Релиз: скрипт сверяет `__version__`, собирает exe, печатает SHA-256 и создаёт GitHub
Release `vX.Y.Z`. **Перед публикацией он всегда спрашивает подтверждение** (`-Yes` —
для автоматизации). Токен хранится в `launcher/_build_secrets.py` (в git не попадает);
иконка пересобирается через `python scripts\make_icon.py`.

## REST API

`GET /api/bootstrap|health|running|i18n?lang=` · `GET|POST /api/profiles` ·
`GET|PUT|DELETE /api/profiles/{id}` · `POST /api/profiles/{id}/install|clone|launch|stop|export` ·
`GET|DELETE /api/profiles/{id}/mods` · `POST /api/profiles/{id}/mods/install` ·
`GET /api/profiles/{id}/mods/icons` · `GET /api/mods/search` · `GET /api/versions|loaders|java` ·
`GET|POST /api/network/test` · `/api/network/hint` · `GET /api/accounts` ·
`POST /api/accounts/offline|microsoft` · `POST /api/import`, `/api/import/modrinth` ·
`GET /api/exports`, `/api/export/download` · `GET /api/tasks/{id}`,
`POST /api/tasks/{id}/cancel` · `GET /api/update`, `POST /api/update/check|download|apply|discard`.

Долгие операции возвращают `{ "task": ... }`; прогресс — `GET /api/tasks/{id}`.

## Ограничения

- Нужен интернет для первой установки версии, загрузчика и Java.
- Зеркало может отставать; Millida — сторонний прокси (видит IP и адрес файла,
  токены и вход Microsoft не передаются).
- Токены Microsoft и ключ CurseForge лежат в `launcher_config.json` открыто — не публикуйте файл.
- CurseForge без ключа отвечает `403`; ключ: <https://console.curseforge.com/>.
- Сборки CurseForge ставятся, если автор разрешил сторонние загрузки; иначе CurseForge
  не отдаёт прямой URL файла.
- Forge/NeoForge 1.17+ идут через `BootstrapLauncher`; vanilla `client.jar` не в classpath.
- Вход Microsoft требует профиль Xbox; при блокировке всех адресов нужен VPN или прокси.
- Проверка обновлений ходит на `api.github.com`; без доступа скачайте exe из релиза вручную.

## Проверено вживую

- Установлены и запущены: Vanilla 1.20.1, Fabric 0.16.9, Forge 47.4.29, NeoForge 21.1.268;
  старые Vanilla 1.5.2/1.8.9 (Java 8, natives LWJGL 2).
- Forge/NeoForge с нуля: 0 обращений к официальным Maven/CDN (библиотеки предзагружаются).
- Java 17/21 — официальные runtime Mojang через зеркало.
- Modrinth: поиск/установка, импорт `.mrpack` (SHA1, overrides), экспорт/импорт `.zip`.
- Отмена установки ~0.2 с без `.part`; обновление 1.4.0 → 1.4.1 → 1.4.2 с заменой exe.
- Статус игры, Liquid Glass, копирование кода Microsoft, иконки модов — проверены в интерфейсе.
