"""Genera l'icona originale: quadrato arrotondato blu-viola con nodo centrale e quattro collegamenti."""
import struct
import sys
import zlib
from pathlib import Path

N = 256


def inside_round(x, y, r=56):
    cx, cy = min(max(x, r), N - r), min(max(y, r), N - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def pixel(x, y):
    if not inside_round(x, y):
        return (0, 0, 0, 0)
    dx, dy = abs(x - 128), abs(y - 128)
    node = dx * dx + dy * dy <= 34 ** 2 or (dx - 66) ** 2 + (dy - 66) ** 2 <= 20 ** 2
    link = abs(dx - dy) <= 8 and dx <= 66
    ring = 44 ** 2 <= dx * dx + dy * dy <= 52 ** 2
    if node or link or ring:
        return (255, 255, 255, 255)
    t = (x + y) / (2 * N)
    return (int(40 + 90 * t), int(120 - 55 * t), int(255 - 35 * t), 255)


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def png(size, background=None):
    scale = N / size

    def px(x, y):
        value = pixel((x + .5) * scale, (y + .5) * scale)
        return background if background and not value[3] else value

    raw = b"".join(b"\0" + bytes(v for x in range(size) for v in px(x, y)) for y in range(size))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


if sys.argv[1].endswith(".png"):
    size = int(sys.argv[2])
    Path(sys.argv[1]).write_bytes(png(size, (15, 20, 32, 255)))
else:
    data = png(N)
    with open(sys.argv[1], "wb") as f:
        f.write(struct.pack("<HHHBBBBHHII", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(data), 22) + data)
