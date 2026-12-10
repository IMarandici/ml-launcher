"""Генерация иконки приложения (PNG + ICO).

Иконка — зелёный скруглённый квадрат с тёмной буквой «M», та же геометрия,
что у favicon в интерфейсе. Требует Pillow (только для разработки):

    python scripts/make_icon.py

Результат: launcher/static/icon.png (512×512) и launcher/static/icon.ico
(16–256 px для exe, панели задач и окна).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "launcher" / "static"
MASTER = 2048  # рисуем крупно и уменьшаем — так края остаются гладкими
OUT_SIZE = 512
MARGIN = 0.028
RADIUS = 14 / 64

# Точки буквы «M» в системе координат viewBox 0 0 64 64 (как в favicon).
M_PATH = [
    (18, 44), (18, 20), (25, 20), (32, 32), (39, 20), (46, 20),
    (46, 44), (39, 44), (39, 31), (32, 42), (25, 31), (25, 44),
]

GREEN_TOP = (58, 224, 168)
GREEN_BOTTOM = (13, 148, 108)
INK = (4, 35, 26)


def _gradient(size: int) -> Image.Image:
    """Вертикальный градиент зелёного."""
    grad = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        grad.putpixel((0, y), tuple(
            round(GREEN_TOP[i] + (GREEN_BOTTOM[i] - GREEN_TOP[i]) * t) for i in range(3)
        ))
    return grad.resize((size, size))


def build_master() -> Image.Image:
    size = MASTER
    margin = round(size * MARGIN)
    radius = round(size * RADIUS)
    box = (margin, margin, size - margin, size - margin)

    # Маска скруглённого квадрата.
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)

    icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    icon.paste(_gradient(size).convert("RGBA"), (0, 0), mask)
    draw = ImageDraw.Draw(icon)

    # Лёгкий блик сверху и тонкая внутренняя рамка.
    draw.rounded_rectangle(box, radius=radius, outline=(255, 255, 255, 60), width=max(2, size // 340))

    # Буква «M»: масштабируем точки из viewBox 64 на весь квадрат.
    inner = box[2] - box[0]
    scale = inner / 64
    points = [(box[0] + x * scale, box[1] + y * scale) for x, y in M_PATH]
    draw.polygon(points, fill=INK + (255,))
    return icon


def main() -> None:
    master = build_master()
    png = master.resize((OUT_SIZE, OUT_SIZE), Image.LANCZOS)
    png_path = STATIC / "icon.png"
    png.save(png_path, "PNG", optimize=True)

    # ICO собираем из отдельных уменьшенных копий: маленькие размеры
    # выглядят чётче, если уменьшать с запасом.
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    frames = [master.resize(size, Image.LANCZOS) for size in sizes]
    ico_path = STATIC / "icon.ico"
    frames[-1].save(ico_path, "ICO", sizes=sizes, append_images=frames[:-1])

    print(f"icon.png: {png_path} ({png_path.stat().st_size} bytes)")
    print(f"icon.ico: {ico_path} ({ico_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
