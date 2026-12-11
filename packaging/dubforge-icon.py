#!/usr/bin/env python3
"""Render DubForge Studio's temporary neutral app icon.

This is a placeholder, not finished brand artwork: a rounded tile with a play glyph
and two subtitle bars. It is generated from this script with the standard library
only, so the repository carries no third-party or ArtCraft artwork for the app
identity. Replace it once DubForge has an icon of its own, then re-run:

    python packaging/dubforge-icon.py

Writes assets/app-icon/dubforge-placeholder.png (256 px, the window/taskbar icon)
and assets/app-icon/dubforge-placeholder.ico (16-256 px, the Windows VERSIONINFO
icon embedded by apps/filmcraft/build.rs).
"""

import pathlib
import struct
import zlib

TOP = (0x3B, 0x4C, 0xB8)
BOTTOM = (0x1B, 0x20, 0x50)
INK = (0xFF, 0xFF, 0xFF)

OUT = pathlib.Path(__file__).resolve().parent.parent / "assets" / "app-icon"
SIZES = [16, 24, 32, 48, 64, 128, 256]


def inside_rounded(x, y, x0, y0, x1, y1, radius):
    if x < x0 or x > x1 or y < y0 or y > y1:
        return False
    cx = min(max(x, x0 + radius), x1 - radius)
    cy = min(max(y, y0 + radius), y1 - radius)
    dx, dy = x - cx, y - cy
    return dx * dx + dy * dy <= radius * radius


def inside_triangle(x, y, a, b, c):
    def cross(p, q):
        return (x - q[0]) * (p[1] - q[1]) - (p[0] - q[0]) * (y - q[1])

    d1, d2, d3 = cross(a, b), cross(b, c), cross(c, a)
    negative = d1 < 0 or d2 < 0 or d3 < 0
    positive = d1 > 0 or d2 > 0 or d3 > 0
    return not (negative and positive)


def sample(u, v):
    """Premultiplied RGBA at the normalized point (u, v), before averaging."""
    if not inside_rounded(u, v, 0.0, 0.0, 1.0, 1.0, 0.22):
        return (0.0, 0.0, 0.0, 0.0)
    shade = min(max(v, 0.0), 1.0)
    color = tuple(round(TOP[i] + (BOTTOM[i] - TOP[i]) * shade) for i in range(3))
    ink = inside_triangle(u, v, (0.38, 0.27), (0.38, 0.63), (0.66, 0.45))
    ink = ink or inside_rounded(u, v, 0.27, 0.70, 0.73, 0.755, 0.028)
    ink = ink or inside_rounded(u, v, 0.375, 0.795, 0.625, 0.85, 0.028)
    if ink:
        color = INK
    return (color[0] / 255.0, color[1] / 255.0, color[2] / 255.0, 1.0)


def render(size, supersample=4):
    rows = []
    step = 1.0 / (size * supersample)
    for y in range(size):
        row = bytearray()
        for x in range(size):
            r = g = b = a = 0.0
            for sy in range(supersample):
                v = (y * supersample + sy + 0.5) * step
                for sx in range(supersample):
                    u = (x * supersample + sx + 0.5) * step
                    sr, sg, sb, sa = sample(u, v)
                    r += sr * sa
                    g += sg * sa
                    b += sb * sa
                    a += sa
            n = float(supersample * supersample)
            alpha = a / n
            if alpha <= 0.0:
                row += b"\x00\x00\x00\x00"
            else:
                row += bytes(
                    (
                        round(r / a * 255.0),
                        round(g / a * 255.0),
                        round(b / a * 255.0),
                        round(alpha * 255.0),
                    )
                )
        rows.append(bytes(row))
    return rows


def png(size, rows):
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    raw = b"".join(b"\x00" + row for row in rows)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def ico(images):
    count = len(images)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = b""
    body = b""
    for size, data in images:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        body += data
    return header + entries + body


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    images = []
    for size in SIZES:
        data = png(size, render(size))
        images.append((size, data))
        if size == 256:
            (OUT / "dubforge-placeholder.png").write_bytes(data)
    (OUT / "dubforge-placeholder.ico").write_bytes(ico(images))
    print(f"wrote {OUT / 'dubforge-placeholder.png'} and {OUT / 'dubforge-placeholder.ico'}")


if __name__ == "__main__":
    main()
