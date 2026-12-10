"""Шаблон вшитых настроек обновлений.

При релизе ``scripts/release.ps1`` создаёт на основе этого файла
``launcher/_build_secrets.py`` с реальным репозиторием и токеном.
Файл с секретами в git не попадает (см. .gitignore).
"""

REPO = "IMarandici/ml-launcher"
TOKEN = ""
