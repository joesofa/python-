# -*- coding: utf-8 -*-
"""
LOVE 四字母 + 爱心 — 数学曲线（纯 Python 输出 SVG，无需 matplotlib）

爱心参数方程:
  x(t) = 16·sin³(t)
  y(t) = 13·cos(t) − 5·cos(2t) − 2·cos(3t) − cos(4t)

隐式心形:
  (x² + y² − 1)³ − x²·y³ = 0
"""
import math
import os


def sample_segment(p0, p1, n=80):
    s = [i / (n - 1) for i in range(n)]
    return [(p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1])) for t in s]


def sample_arc(cx, cy, r, t0, t1, n=160):
    return [(cx + r * math.cos(t), cy + r * math.sin(t))
            for t in [t0 + (t1 - t0) * i / (n - 1) for i in range(n)]]


def letter_L(ox=0, oy=0, h=2.0, w=1.2):
    return sample_segment((ox, oy), (ox, oy + h)) + sample_segment((ox, oy), (ox + w, oy))


def letter_O(ox=0, oy=0, r=0.85):
    return sample_arc(ox + r, oy + r, r, 0, 2 * math.pi)


def letter_V(ox=0, oy=0, h=2.0, w=1.4):
    bl = (ox + w / 2, oy)
    return (sample_segment((ox, oy + h), bl) + sample_segment((ox + w, oy + h), bl))


def letter_E(ox=0, oy=0, h=2.0, w=1.0):
    xm = ox + w * 0.72
    return (
        sample_segment((ox, oy), (ox, oy + h))
        + sample_segment((ox, oy + h), (ox + w, oy + h))
        + sample_segment((ox, oy + h / 2), (xm, oy + h / 2))
        + sample_segment((ox, oy), (ox + w, oy))
    )


def heart_parametric(n=800, scale=0.09):
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / (n - 1)
        x = 16 * (math.sin(t) ** 3)
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((x * scale, y * scale))
    return pts


def heart_implicit_points(n=360, scale=1.0):
    """极坐标采样隐式心形近似轮廓"""
    pts = []
    for i in range(n):
        th = 2 * math.pi * i / n
        # 常用极坐标心形 r = 1 - sin(theta)，再转笛卡尔
        r = 1 - math.sin(th)
        pts.append((r * math.cos(th) * scale, r * math.sin(th) * scale))
    pts.append(pts[0])
    return pts


def to_svg_path(points):
    if not points:
        return ''
    cmds = [f'M {points[0][0]:.4f} {points[0][1]:.4f}']
    for x, y in points[1:]:
        cmds.append(f'L {x:.4f} {y:.4f}')
    return ' '.join(cmds)


def map_points(points, tx, ty, sx, sy, flip_y=True, height=400):
    out = []
    for x, y in points:
        px = tx + x * sx
        py = ty + (-y if flip_y else y) * sy
        out.append((px, py))
    return out


def build_svg(out_path='love_math_curves.svg'):
    w, h = 920, 420
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<defs>',
        '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">',
        '<stop offset="0%" stop-color="#1a1020"/>',
        '<stop offset="100%" stop-color="#2d1830"/>',
        '</linearGradient>',
        '</defs>',
        f'<rect width="{w}" height="{h}" fill="url(#bg)"/>',
        f'<text x="{w/2:.1f}" y="36" text-anchor="middle" fill="#ffe4ec" font-size="22" font-family="Segoe UI, sans-serif" font-weight="bold">LOVE · 数学曲线</text>',
    ]

    spacing = 2.4
    letter_specs = [
        ('L', letter_L(0, 0), '#ff6b9d', 40, 200),
        ('O', letter_O(spacing, 0), '#ff8fab', 40 + spacing * 55, 200),
        ('V', letter_V(spacing * 2 - 0.2, 0), '#ffc2d4', 40 + spacing * 2 * 55 - 10, 200),
        ('E', letter_E(spacing * 3 - 0.1, 0), '#ffb3c6', 40 + spacing * 3 * 55, 200),
    ]
    for name, pts, color, ox, oy in letter_specs:
        mapped = map_points(pts, ox, oy, 42, 42, flip_y=True, height=h)
        parts.append(
            f'<path d="{to_svg_path(mapped)}" fill="none" stroke="{color}" stroke-width="8" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
        )
        cx = sum(p[0] for p in mapped) / len(mapped)
        top = min(p[1] for p in mapped) - 14
        parts.append(
            f'<text x="{cx:.1f}" y="{top:.1f}" text-anchor="middle" fill="{color}" '
            f'font-size="26" font-family="Georgia, serif" font-weight="bold">{name}</text>'
        )

    parts.append(
        f'<text x="48" y="{h - 24}" fill="#c9a0b0" font-size="11" font-family="Consolas, monospace">'
        'L/O/V/E: 直线与圆参数方程 · 右: x=16sin³t, y=13cos(t)−5cos(2t)−2cos(3t)−cos(4t)</text>'
    )

    # 爱心区域
    hx, hy = 620, 230
    heart_pts = map_points(heart_parametric(), hx, hy, 14, 14)
    parts.append(f'<path d="{to_svg_path(heart_pts)}" fill="#ff4d6d" fill-opacity="0.28" stroke="#ff4d6d" stroke-width="4"/>')

    implicit = map_points(heart_implicit_points(), hx, hy, 52, 52)
    parts.append(
        f'<path d="{to_svg_path(implicit)}" fill="none" stroke="#ff8fab" stroke-width="2" '
        f'stroke-dasharray="6 4" opacity="0.9"/>'
    )

    parts.append(f'<text x="720" y="48" text-anchor="middle" fill="#ffd6e0" font-size="16" font-family="Segoe UI, sans-serif">爱心曲线</text>')
    eq_lines = [
        'x = 16·sin³(t)',
        'y = 13cos(t) − 5cos(2t)',
        '    − 2cos(3t) − cos(4t)',
        '',
        '隐式: (x²+y²−1)³−x²y³=0',
    ]
    for i, line in enumerate(eq_lines):
        parts.append(
            f'<text x="620" y="{72 + i * 16}" fill="#ffc2d4" font-size="11" '
            f'font-family="Consolas, monospace">{line}</text>'
        )

    parts.append('</svg>')
    svg = '\n'.join(parts)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(svg)
    print('已保存:', os.path.abspath(out_path))
    return out_path


if __name__ == '__main__':
    build_svg(os.path.join(os.path.dirname(__file__) or '.', 'love_math_curves.svg'))
