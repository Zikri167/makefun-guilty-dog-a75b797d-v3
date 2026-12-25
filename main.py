#!/usr/bin/env python3
"""Procedural flat-vector cartoon: a sauce-covered dog blames the cat,
and the cat points back while holding photographic evidence.

Everything is drawn from scratch with a small scanline rasterizer
(polygons, ellipses, thick strokes) at 2x supersampling, then box
downsampled and written out with a hand-rolled PNG encoder.
Pure standard library, deterministic, offline.
"""

import math
import os
import struct
import zlib

SS = 2                      # supersampling factor
W = H = 1024
SW, SH = W * SS, H * SS

# ---------------------------------------------------------------- palette
INK      = (0x3A, 0x22, 0x14)   # warm dark-brown outline
TEAL_D   = (0x12, 0x3B, 0x36)
TEAL     = (0x1C, 0x54, 0x4B)
TEAL_L   = (0x2B, 0x6E, 0x5F)
CREAM    = (0xFB, 0xF0, 0xD8)
PAPER    = (0xFF, 0xFB, 0xF0)
RED      = (0xC0, 0x27, 0x2D)   # santa / sauce
RED_D    = (0x7E, 0x1B, 0x20)
RED_L    = (0xE0, 0x45, 0x3A)
DOG      = (0xC4, 0x84, 0x45)
DOG_D    = (0x8A, 0x55, 0x28)
DOG_L    = (0xE3, 0xB0, 0x74)
MUZZLE   = (0xF6, 0xE3, 0xC2)
CAT      = (0x8D, 0x97, 0xA3)
CAT_D    = (0x5C, 0x66, 0x72)
CAT_L    = (0xC3, 0xCB, 0xD4)
PINK     = (0xE8, 0x8A, 0x9B)
GREEN    = (0x2E, 0x7D, 0x46)
GREEN_D  = (0x1E, 0x5C, 0x33)
GOLD     = (0xF2, 0xB8, 0x33)
BONE     = (0xF3, 0xE9, 0xD2)
BLUE     = (0x9F, 0xD8, 0xEC)
BLACK    = (0x22, 0x1A, 0x16)
WHITE    = (0xFF, 0xFF, 0xFF)

buf = bytearray(SW * SH * 3)


# ---------------------------------------------------------------- raster core
def _span(y, x0, x1, col, alpha=255):
    """Fill one horizontal run on supersampled row y."""
    if y < 0 or y >= SH:
        return
    x0 = max(0, x0)
    x1 = min(SW - 1, x1)
    if x1 < x0:
        return
    base = (y * SW + x0) * 3
    n = x1 - x0 + 1
    if alpha >= 255:
        buf[base:base + n * 3] = bytes(col) * n
    else:
        a = alpha / 255.0
        ia = 1.0 - a
        r, g, b = col
        for i in range(base, base + n * 3, 3):
            buf[i]     = int(buf[i] * ia + r * a)
            buf[i + 1] = int(buf[i + 1] * ia + g * a)
            buf[i + 2] = int(buf[i + 2] * ia + b * a)


def fill_rect(x0, y0, x1, y1, col, alpha=255):
    for y in range(int(y0 * SS), int(y1 * SS)):
        _span(y, int(x0 * SS), int(x1 * SS) - 1, col, alpha)


def fill_ellipse(cx, cy, rx, ry, col, alpha=255):
    y0 = int((cy - ry) * SS)
    y1 = int((cy + ry) * SS)
    for y in range(y0, y1 + 1):
        fy = (y + 0.5) / SS
        t = (fy - cy) / ry
        if abs(t) >= 1.0:
            continue
        dx = rx * math.sqrt(1.0 - t * t)
        _span(y, int((cx - dx) * SS), int((cx + dx) * SS), col, alpha)


def ellipse_pts(cx, cy, rx, ry, rot=0.0, n=56, a0=0.0, a1=2 * math.pi):
    ca, sa = math.cos(rot), math.sin(rot)
    pts = []
    for i in range(n + 1):
        a = a0 + (a1 - a0) * i / n
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        pts.append((cx + ex * ca - ey * sa, cy + ex * sa + ey * ca))
    return pts


def fill_poly(pts, col, alpha=255):
    """Scanline even-odd polygon fill."""
    ys = [p[1] for p in pts]
    y0 = int(min(ys) * SS)
    y1 = int(max(ys) * SS)
    edges = [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    for y in range(y0, y1 + 1):
        fy = (y + 0.5) / SS
        xs = []
        for (ax, ay), (bx, by) in edges:
            if (ay <= fy < by) or (by <= fy < ay):
                xs.append(ax + (fy - ay) * (bx - ax) / (by - ay))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _span(y, int(xs[i] * SS), int(xs[i + 1] * SS), col, alpha)


def stroke_line(p, q, width, col, alpha=255):
    """Thick segment with round caps."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln * width / 2, dx / ln * width / 2
    fill_poly([(p[0] + nx, p[1] + ny), (q[0] + nx, q[1] + ny),
               (q[0] - nx, q[1] - ny), (p[0] - nx, p[1] - ny)], col, alpha)
    fill_ellipse(p[0], p[1], width / 2, width / 2, col, alpha)
    fill_ellipse(q[0], q[1], width / 2, width / 2, col, alpha)


def stroke_path(pts, width, col, alpha=255, close=False):
    seq = list(pts) + ([pts[0]] if close else [])
    for i in range(len(seq) - 1):
        stroke_line(seq[i], seq[i + 1], width, col, alpha)


def arc_pts(cx, cy, rx, ry, a0, a1, n=28):
    return [(cx + rx * math.cos(a0 + (a1 - a0) * i / n),
             cy + ry * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


def blob_pts(cx, cy, rx, ry, wobble, seed=0.0, n=36):
    """Organic splat outline: radius modulated by a few sine harmonics."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        m = 1.0 + wobble * (0.55 * math.sin(3 * a + seed)
                            + 0.35 * math.sin(5 * a + seed * 2.1)
                            + 0.25 * math.sin(8 * a + seed * 0.7))
        pts.append((cx + rx * m * math.cos(a), cy + ry * m * math.sin(a)))
    return pts


def outlined_ellipse(cx, cy, rx, ry, col, ow=4.5, rot=0.0):
    if rot:
        fill_poly(ellipse_pts(cx, cy, rx + ow, ry + ow, rot), INK)
        fill_poly(ellipse_pts(cx, cy, rx, ry, rot), col)
    else:
        fill_ellipse(cx, cy, rx + ow, ry + ow, INK)
        fill_ellipse(cx, cy, rx, ry, col)


def outlined_poly(pts, col, ow=4.5):
    fill_poly(pts, col)
    stroke_path(pts, ow, INK, close=True)


def splat(cx, cy, rx, ry, seed=0.0, col=RED):
    fill_poly(blob_pts(cx, cy, rx + 3, ry + 3, 0.30, seed), RED_D)
    fill_poly(blob_pts(cx, cy, rx, ry, 0.30, seed), col)


# ---------------------------------------------------------------- stroke font
# Each glyph: list of polylines in a unit box (x right, y down).
GLYPHS = {
    'H': [[(0, 0), (0, 1)], [(1, 0), (1, 1)], [(0, 0.5), (1, 0.5)]],
    'E': [[(1, 0), (0, 0), (0, 1), (1, 1)], [(0, 0.5), (0.8, 0.5)]],
    "'": [[(0.5, 0), (0.35, 0.28)]],
    'S': [[(0.95, 0.18), (0.7, 0.02), (0.3, 0.02), (0.05, 0.2),
           (0.08, 0.42), (0.35, 0.52), (0.7, 0.58), (0.95, 0.72),
           (0.9, 0.92), (0.6, 1.0), (0.25, 1.0), (0.02, 0.85)]],
    'L': [[(0, 0), (0, 1), (1, 1)]],
    'Y': [[(0, 0), (0.5, 0.45), (1, 0)], [(0.5, 0.45), (0.5, 1)]],
    'I': [[(0.5, 0), (0.5, 1)], [(0.1, 0), (0.9, 0)], [(0.1, 1), (0.9, 1)]],
    'N': [[(0, 1), (0, 0), (1, 1), (1, 0)]],
    'G': [[(0.98, 0.22), (0.72, 0.03), (0.32, 0.03), (0.05, 0.28),
           (0.05, 0.75), (0.3, 0.98), (0.72, 0.98), (0.98, 0.8),
           (0.98, 0.55), (0.55, 0.55)]],
    'R': [[(0, 1), (0, 0), (0.72, 0), (0.95, 0.16), (0.9, 0.4),
           (0.65, 0.52), (0, 0.52)], [(0.55, 0.52), (0.98, 1)]],
    'C': [[(0.95, 0.2), (0.65, 0.02), (0.3, 0.05), (0.05, 0.3),
           (0.05, 0.72), (0.3, 0.97), (0.68, 0.98), (0.95, 0.82)]],
    '.': [[(0.5, 0.94), (0.5, 0.98)]],
    ' ': [],
}
GLYPH_W = {"'": 0.42, 'I': 0.62, '.': 0.42, ' ': 0.55}


def draw_text(text, cx, cy, height, col, weight=None):
    weight = weight or height * 0.20
    adv = []
    for ch in text:
        adv.append(GLYPH_W.get(ch, 0.78) * height + height * 0.22)
    total = sum(adv) - height * 0.22
    x = cx - total / 2
    y = cy - height / 2
    for ch, a in zip(text, adv):
        gw = GLYPH_W.get(ch, 0.78) * height
        for line in GLYPHS[ch]:
            pts = [(x + px * gw, y + py * height) for px, py in line]
            if len(pts) == 1:
                pts = pts * 2
            stroke_path(pts, weight, col)
        x += a


# ---------------------------------------------------------------- scene pieces
def background():
    fill_rect(0, 0, W, H, TEAL_D)
    # lighter halo behind the cast
    fill_ellipse(500, 430, 500, 400, TEAL)
    fill_ellipse(500, 430, 420, 335, TEAL_L)
    # faint stars / sparkle dots on the wall
    for i, (x, y) in enumerate([(70, 150), (210, 90), (640, 80), (760, 150),
                                (950, 430), (60, 470), (560, 140), (330, 70)]):
        fill_ellipse(x, y, 4, 4, GOLD, alpha=140)


def string_lights():
    bulb_cols = [RED_L, GOLD, (0x7E, 0xD8, 0x8A), (0x7E, 0xB8, 0xE8), PINK]
    for row, (y_top, sag) in enumerate([(18, 74), (86, 60)]):
        pts = []
        for i in range(41):
            t = i / 40
            x = -20 + t * (W + 40)
            y = y_top + sag * 4 * t * (1 - t)
            pts.append((x, y))
        stroke_path(pts, 3.5, (0x0C, 0x2A, 0x26))
        for i in range(1, 14):
            t = i / 14
            x = -20 + t * (W + 40)
            y = y_top + sag * 4 * t * (1 - t)
            col = bulb_cols[(i + row * 2) % len(bulb_cols)]
            fill_ellipse(x, y + 14, 17, 17, col, alpha=70)      # glow
            stroke_line((x, y), (x, y + 7), 4, INK)
            outlined_ellipse(x, y + 16, 9, 11, col, ow=2.5)
            fill_ellipse(x - 3, y + 12, 3, 4, WHITE, alpha=200)


def christmas_tree():
    cx = 92
    fill_rect(cx - 14, 585, cx + 14, 640, (0x6B, 0x42, 0x22))
    for (half, y_top, y_bot) in [(105, 430, 600), (88, 340, 510), (66, 255, 425)]:
        outlined_poly([(cx - half, y_bot), (cx, y_top), (cx + half, y_bot)],
                      GREEN, ow=4)
    for (x, y, c) in [(60, 540, RED_L), (120, 565, GOLD), (88, 470, GOLD),
                      (52, 465, (0x7E, 0xB8, 0xE8)), (128, 455, RED_L),
                      (92, 385, RED_L), (66, 375, GOLD), (118, 360, PINK)]:
        outlined_ellipse(x, y, 10, 10, c, ow=2.5)
    # star
    star = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        r = 26 if i % 2 == 0 else 11
        star.append((cx + r * math.cos(a), 238 + r * math.sin(a)))
    outlined_poly(star, GOLD, ow=3)


def wreath():
    cx, cy = 918, 238
    fill_ellipse(cx, cy, 62, 62, GREEN_D)
    fill_ellipse(cx, cy, 62, 62, GREEN)  # base ring, hole next
    fill_ellipse(cx, cy, 36, 36, TEAL)
    stroke_path(ellipse_pts(cx, cy, 62, 62), 4, INK, close=True)
    stroke_path(ellipse_pts(cx, cy, 36, 36), 4, INK, close=True)
    for i in range(9):
        a = i * 2 * math.pi / 9 + 0.4
        x, y = cx + 49 * math.cos(a), cy + 49 * math.sin(a)
        outlined_ellipse(x, y, 8, 8, RED_L if i % 2 else GOLD, ow=2)
    # bow
    outlined_poly([(cx, cy + 58), (cx - 30, cy + 40), (cx - 28, cy + 76)], RED, ow=3)
    outlined_poly([(cx, cy + 58), (cx + 30, cy + 40), (cx + 28, cy + 76)], RED, ow=3)
    outlined_ellipse(cx, cy + 58, 10, 10, RED_D, ow=3)


def cctv_marks():
    # corner brackets + REC, kept tiny and out of the way
    for (x, y, sx, sy) in [(26, 118, 1, 1), (998, 118, -1, 1)]:
        stroke_path([(x + 44 * sx, y), (x, y), (x, y + 44 * sy)], 5,
                    CREAM, alpha=170)
    fill_ellipse(52, 150, 8, 8, RED_L)
    draw_text("REC", 108, 150, 26, CREAM, weight=5.5)


def santa_hat(cx, cy, scale, tilt):
    """Tilted santa hat: red flop, white brim, pompom. tilt in radians."""
    ca, sa = math.cos(tilt), math.sin(tilt)

    def tr(x, y):
        return (cx + (x * ca - y * sa) * scale, cy + (x * sa + y * ca) * scale)

    # floppy cone leaning to one side
    cone = [tr(-95, 0), tr(-70, -78), tr(-5, -118), tr(62, -96),
            tr(95, -6), tr(40, 14), tr(-40, 14)]
    outlined_poly(cone, RED, ow=4.5 * scale + 1)
    # shading fold
    stroke_path([tr(-30, -95), tr(-12, -40), tr(-18, 4)], 7 * scale, RED_D)
    # brim
    brim = [tr(x, y) for x, y in ellipse_pts(0, 8, 108, 27, n=40)]
    outlined_poly(brim, PAPER, ow=4 * scale + 1)
    # pompom drooping off the tip side
    px, py = tr(88, -88)
    outlined_ellipse(px, py + 26 * scale, 27 * scale, 27 * scale, PAPER, ow=4)


def drumstick(cx, cy, rot, scale=1.0, meat=(0x9C, 0x4A, 0x24)):
    """A turkey leg: glossy meat blob plus a bone with knobs."""
    ca, sa = math.cos(rot), math.sin(rot)

    def tr(x, y):
        return (cx + (x * ca - y * sa) * scale, cy + (x * sa + y * ca) * scale)

    # bone first (sticks out of the narrow end, +x local)
    bx, by = tr(52, 0)
    ex, ey = tr(112, 0)
    stroke_line((bx, by), (ex, ey), 17 * scale, INK)
    stroke_line((bx, by), (ex, ey), 11 * scale, BONE)
    for s in (-1, 1):
        kx, ky = tr(118, 13 * s)
        outlined_ellipse(kx, ky, 14 * scale, 14 * scale, BONE, ow=3.5)
    # meat
    meat_pts = [tr(x, y) for x, y in ellipse_pts(-8, 0, 66, 50, n=44)]
    outlined_poly(meat_pts, meat, ow=4.5)
    hx, hy = tr(-34, -20)
    fill_ellipse(hx, hy, 24 * scale, 13 * scale, (0xC4, 0x74, 0x40), alpha=190)
    # sauce gloss on the meat
    sx, sy = tr(6, 22)
    fill_poly(blob_pts(sx, sy, 34 * scale, 18 * scale, 0.3, 1.7), RED)


def paw(cx, cy, rot, scale, col, finger=True):
    """Paw with one accusing finger pointing along rot direction."""
    ca, sa = math.cos(rot), math.sin(rot)

    def tr(x, y):
        return (cx + (x * ca - y * sa) * scale, cy + (x * sa + y * ca) * scale)

    if finger:
        fx, fy = tr(52, 0)
        stroke_line((cx, cy), (fx, fy), 30 * scale, INK)
        stroke_line((cx, cy), (fx, fy), 21 * scale, col)
    pad = [tr(x, y) for x, y in ellipse_pts(0, 0, 34, 30, n=40)]
    outlined_poly(pad, col, ow=4.5)
    # curled toes
    for s in (-1, 0, 1):
        tx, ty = tr(16, 22 * s)
        stroke_path(arc_pts(tx, ty, 12 * scale, 10 * scale,
                            -1.2, 1.2, n=12), 4, INK)
    if finger:
        fx, fy = tr(52, 0)
        stroke_line((cx, cy), (fx, fy), 21 * scale, col)
        # finger outline sides
        for s in (-1, 1):
            ax, ay = tr(14, 11 * s)
            bx, by = tr(50, 10 * s)
            stroke_line((ax, ay), (bx, by), 4, INK)


def dog():
    # ---- hidden drumstick behind his left side (drawn first, still visible)
    drumstick(142, 606, rot=2.72, scale=0.9)
    # left arm reaching back to grip it
    stroke_line((252, 618), (176, 640), 62, INK)
    stroke_line((252, 618), (176, 640), 50, DOG)
    outlined_ellipse(172, 642, 34, 30, DOG_L, ow=4.5)   # gripping paw
    splat(158, 628, 20, 14, seed=3.1)                    # sauce on that paw
    splat(188, 658, 12, 9, seed=0.4)

    # ---- ears (behind head): left flopped down, right kicked out
    left_ear = ellipse_pts(196, 408, 52, 118, rot=0.28)
    outlined_poly(left_ear, DOG_D, ow=5)
    right_ear = ellipse_pts(528, 372, 50, 104, rot=-0.85)
    outlined_poly(right_ear, DOG_D, ow=5)

    # ---- body: festive sweater torso
    outlined_ellipse(362, 690, 196, 185, (0x8E, 0x2F, 0x35), ow=5)
    # sweater stripe + cream chest
    fill_poly(ellipse_pts(362, 690, 196, 185, n=48, a0=0.35, a1=math.pi - 0.35)
              + ellipse_pts(362, 712, 196, 185, n=48, a0=math.pi - 0.35, a1=0.35)[::-1],
              GREEN_D)
    outlined_ellipse(362, 706, 104, 118, MUZZLE, ow=4)
    splat(322, 668, 30, 20, seed=6.2)
    splat(402, 700, 16, 12, seed=1.9)
    # gripping paw over the body edge, sauce and all
    outlined_ellipse(176, 644, 33, 29, DOG_L, ow=4.5)
    splat(162, 630, 19, 13, seed=3.1)
    splat(192, 660, 11, 8, seed=0.4)

    # ---- head
    outlined_ellipse(362, 388, 182, 168, DOG, ow=5)
    # forehead patch
    fill_ellipse(300, 292, 74, 52, DOG_L, alpha=150)

    # muzzle
    outlined_ellipse(362, 482, 118, 80, MUZZLE, ow=4.5)

    # ---- cranberry sauce beard: the loudest accent in the picture
    splat(272, 512, 44, 34, seed=1.2)          # left cheek splodge
    splat(452, 508, 40, 32, seed=4.0)          # right cheek splodge
    splat(362, 548, 92, 40, seed=2.2)          # chin beard mass
    for (x, ln, wd) in [(296, 40, 15), (334, 78, 12), (372, 52, 16),
                        (408, 88, 11), (440, 38, 13)]:
        fill_poly(blob_pts(x, 540 + ln / 2, wd + 3, ln / 2 + 4, 0.16, x), RED_D)
        fill_poly(blob_pts(x, 540 + ln / 2, wd, ln / 2, 0.16, x), RED)
        fill_ellipse(x - 4, 548 + ln, 4, 7, RED_L)
    for (x, y, r) in [(238, 462, 11), (492, 452, 13), (508, 500, 8),
                      (222, 512, 8), (300, 432, 7), (436, 424, 6)]:
        splat(x, y, r, r * 0.85, seed=x * 0.01)

    # nose + guilty little mouth (drawn over sauce)
    outlined_ellipse(362, 452, 40, 27, (0x4A, 0x2A, 0x1E), ow=4)
    fill_ellipse(348, 442, 13, 8, (0x8A, 0x63, 0x52))
    stroke_line((362, 478), (362, 494), 6, INK)
    # tight wobbly guilty mouth
    stroke_path([(324, 500), (343, 495), (362, 501), (381, 495), (400, 500)],
                7, INK)

    # ---- wide fake-innocent eyes, pupils sliding toward the cat
    for ex in (284, 440):
        outlined_ellipse(ex, 352, 44, 54, WHITE, ow=4.5)
        fill_ellipse(ex + 20, 344, 17, 20, BLACK)       # pupil -> cat
        fill_ellipse(ex + 26, 336, 6, 7, WHITE)
    # raised worried brows
    stroke_path(arc_pts(284, 292, 46, 30, math.pi * 1.12, math.pi * 1.88), 9, INK)
    stroke_path(arc_pts(440, 292, 46, 30, math.pi * 1.12, math.pi * 1.88), 9, INK)

    # sweat drop
    drop = [(148 + 23 * math.sin(a) * (0.55 + 0.45 * math.cos(a)),
             304 - 44 * math.cos(a)) for a in
            [i * 2 * math.pi / 28 for i in range(28)]]
    outlined_poly(drop, BLUE, ow=3.5)
    fill_ellipse(142, 320, 6, 10, WHITE, alpha=200)

    # ---- askew santa hat
    santa_hat(330, 238, 1.06, tilt=-0.30)

    # ---- accusing arm stretched toward the cat
    stroke_line((498, 614), (560, 522), 66, INK)
    stroke_line((498, 614), (560, 522), 54, DOG)
    paw(568, 516, rot=-0.08, scale=1.08, col=DOG_L)


def polaroid(cx, cy, rot):
    """Evidence photo: mini dog head with a drumstick in its mouth."""
    ca, sa = math.cos(rot), math.sin(rot)

    def tr(x, y):
        return (cx + x * ca - y * sa, cy + x * sa + y * ca)

    frame = [tr(-72, -88), tr(72, -88), tr(72, 88), tr(-72, 88)]
    outlined_poly(frame, PAPER, ow=5)
    inner = [tr(-58, -74), tr(58, -74), tr(58, 46), tr(-58, 46)]
    fill_poly(inner, TEAL)
    stroke_path(inner, 4, INK, close=True)
    # mini dog inside the photo
    hx, hy = tr(-8, -18)
    ear = [tr(x, y) for x, y in ellipse_pts(-44, -26, 15, 30, rot=0.3, n=24)]
    outlined_poly(ear, DOG_D, ow=3)
    outlined_ellipse(hx, hy, 40, 36, DOG, ow=3.5)
    mx, my = tr(2, 2)
    outlined_ellipse(mx, my, 24, 16, MUZZLE, ow=3)
    splat(mx + 4, my + 10, 18, 9, seed=2.0)
    ex, ey = tr(-14, -30)
    fill_ellipse(ex, ey, 6, 8, BLACK)
    # drumstick clamped in the mouth, bone out
    drumstick(*tr(26, 14), rot=rot - 0.85, scale=0.4)
    # flash glint
    gx, gy = tr(40, -58)
    fill_ellipse(gx, gy, 7, 7, WHITE, alpha=220)


def cat():
    cx = 806
    # tail curling up the right side, striped
    tail = [(880, 726), (944, 730), (972, 692), (966, 640)]
    stroke_path(tail, 44, INK)
    stroke_path(tail, 34, CAT)
    for (x, y) in [(938, 728), (968, 688)]:
        stroke_line((x - 8, y - 15), (x + 8, y + 15), 11, CAT_D)
    outlined_ellipse(964, 632, 21, 21, CAT_L, ow=4)

    # body sitting upright on the table
    outlined_ellipse(cx, 618, 108, 128, CAT, ow=5)
    outlined_ellipse(cx, 648, 62, 82, CAT_L, ow=3.5)     # pale belly, spotless
    for (x, y) in [(736, 560), (876, 560), (728, 630), (884, 630)]:
        stroke_line((x - 14, y), (x + 14, y + 10), 10, CAT_D)
    # haunches + front paws on the table
    outlined_ellipse(724, 716, 46, 30, CAT, ow=4.5)
    outlined_ellipse(888, 716, 46, 30, CAT, ow=4.5)
    outlined_ellipse(770, 740, 30, 18, CAT_L, ow=4)
    outlined_ellipse(842, 740, 30, 18, CAT_L, ow=4)

    # ears
    for s in (-1, 1):
        ear = [(cx + 88 * s, 392), (cx + 104 * s, 288), (cx + 28 * s, 340)]
        outlined_poly(ear, CAT, ow=5)
        inner = [(cx + 76 * s, 372), (cx + 88 * s, 314), (cx + 42 * s, 344)]
        fill_poly(inner, PINK)

    # head
    outlined_ellipse(cx, 430, 108, 94, CAT, ow=5)
    # forehead stripes
    for dx in (-34, 0, 34):
        stroke_line((cx + dx, 348), (cx + dx, 380), 10, CAT_D)

    # deadpan half-lidded eyes glaring left at the dog
    for ex in (cx - 44, cx + 44):
        outlined_ellipse(ex, 434, 27, 24, WHITE, ow=4)
        fill_ellipse(ex - 11, 440, 9, 12, BLACK)          # pupil -> dog
        fill_ellipse(ex - 14, 434, 3.5, 4.5, WHITE)
        # heavy lid covering the top half
        lid = ellipse_pts(ex, 434, 28, 25, n=32, a0=math.pi, a1=2 * math.pi)
        fill_poly(lid + [(ex + 28, 434), (ex - 28, 434)], CAT)
        stroke_line((ex - 28, 434), (ex + 28, 434), 6, INK)
    # flat annoyed brows slanting down toward the middle
    stroke_line((cx - 76, 398), (cx - 18, 412), 10, INK)
    stroke_line((cx + 76, 398), (cx + 18, 412), 10, INK)

    # nose, flat mouth, whiskers
    outlined_poly([(cx - 11, 468), (cx + 11, 468), (cx, 482)], PINK, ow=3)
    stroke_line((cx - 26, 502), (cx + 26, 502), 6, INK)
    for s in (-1, 1):
        for dy in (-14, 0, 14):
            stroke_line((cx + 34 * s, 478 + dy // 2),
                        (cx + 118 * s, 472 + dy * 2), 4, CREAM)

    # mini santa hat, tilted the other way
    santa_hat(cx + 26, 344, 0.52, tilt=0.34)

    # red bow tie
    outlined_poly([(cx, 540), (cx - 44, 518), (cx - 44, 562)], RED, ow=4)
    outlined_poly([(cx, 540), (cx + 44, 518), (cx + 44, 562)], RED, ow=4)
    outlined_ellipse(cx, 540, 13, 13, RED_D, ow=3.5)

    # evidence photo held up on the right
    polaroid(922, 622, rot=0.10)
    stroke_line((880, 600), (862, 640), 40, INK)
    stroke_line((880, 600), (862, 640), 30, CAT)
    outlined_ellipse(858, 646, 24, 22, CAT_L, ow=4)      # paw gripping photo

    # accusing paw pointing straight back at the dog
    stroke_line((730, 578), (706, 524), 46, INK)
    stroke_line((730, 578), (706, 524), 36, CAT)
    paw(700, 518, rot=math.pi + 0.05, scale=0.95, col=CAT_L)


def table():
    # tabletop with a slight perspective
    top = [(30, 706), (994, 706), (1024, 912), (0, 912)]
    outlined_poly(top, CREAM, ow=5)
    # red runner down the middle
    runner = [(448, 706), (580, 706), (622, 912), (404, 912)]
    fill_poly(runner, (0xA8, 0x24, 0x2C))
    stroke_path([(448, 706), (404, 912)], 4, RED_D)
    stroke_path([(580, 706), (622, 912)], 4, RED_D)
    # gold trim lines on the runner
    stroke_path([(470, 706), (430, 912)], 5, GOLD)
    stroke_path([(558, 706), (596, 912)], 5, GOLD)


def turkey_skeleton():
    cx, cy = 512, 798
    # sauce puddle on the plate first
    splat(cx, cy + 26, 128, 30, seed=1.1)
    # plate
    outlined_ellipse(cx, cy, 182, 58, PAPER, ow=5)
    fill_ellipse(cx, cy - 4, 148, 42, (0xE9, 0xDF, 0xC8))
    splat(cx - 30, cy + 12, 92, 24, seed=2.9)
    # faint shadow inside the rib cage, bones do the talking
    fill_ellipse(cx, cy - 26, 98, 56, (0x8A, 0x3B, 0x2A), alpha=110)
    # rib cage: offset arcs reaching down to the plate
    for (ox, rx, ry) in [(-30, 100, 98), (-12, 86, 90), (6, 70, 80),
                         (22, 54, 68), (36, 38, 54)]:
        pts = arc_pts(cx + ox, cy + 8, rx, ry, math.pi * 0.99, math.pi * 2.01)
        stroke_path(pts, 15, INK)
        stroke_path(pts, 9, BONE)
    # spine segments along the top of the cage
    for (dx, dy) in [(-84, -52), (-48, -78), (-8, -90), (34, -86), (72, -66)]:
        outlined_ellipse(cx + dx, cy + dy, 12, 12, BONE, ow=3.5)
    # neck bone poking up at the back
    stroke_line((cx - 100, cy - 34), (cx - 136, cy - 88), 15, INK)
    stroke_line((cx - 100, cy - 34), (cx - 136, cy - 88), 9, BONE)
    outlined_ellipse(cx - 140, cy - 94, 12, 12, BONE, ow=3.5)
    # picked-clean drumstick bones jutting out both sides
    for s_ in (-1, 1):
        bx, by = cx + 104 * s_, cy - 4
        ex, ey = cx + 164 * s_, cy - 40
        stroke_line((bx, by), (ex, ey), 16, INK)
        stroke_line((bx, by), (ex, ey), 10, BONE)
        for t in (-1, 1):
            outlined_ellipse(ex + 6 * s_, ey + 12 * t, 13, 13, BONE, ow=3.5)
    # a last shred of meat + sauce drip
    splat(cx + 52, cy - 34, 26, 16, seed=0.8)


def gravy_boat():
    # tipped-over gravy boat left of the plate, sauce spilling out
    splat(196, 852, 74, 24, seed=3.3)
    body = ellipse_pts(198, 798, 68, 38, rot=0.5)
    outlined_poly(body, (0xD9, 0xE4, 0xE8), ow=4.5)
    rim = ellipse_pts(156, 766, 42, 19, rot=0.5)
    outlined_poly(rim, PAPER, ow=4)
    fill_poly(ellipse_pts(156, 766, 30, 12, rot=0.5), RED)
    # handle
    stroke_path(arc_pts(260, 824, 28, 22, -1.2, 1.6), 12, INK)
    stroke_path(arc_pts(260, 824, 28, 22, -1.2, 1.6), 6, (0xD9, 0xE4, 0xE8))
    # pouring stream
    stroke_path([(148, 780), (140, 808), (148, 836)], 15, RED)
    splat(152, 844, 32, 14, seed=5.5)


def paw_print(cx, cy, rot, scale=1.0):
    ca, sa = math.cos(rot), math.sin(rot)

    def tr(x, y):
        return (cx + (x * ca - y * sa) * scale, cy + (x * sa + y * ca) * scale)

    pad = [tr(x, y) for x, y in ellipse_pts(0, 8, 14, 12, n=28)]
    fill_poly(pad, RED)
    for dx, dy in [(-19, -9), (0, -18), (19, -9)]:
        tx, ty = tr(dx, dy)
        fill_ellipse(tx, ty, 7.5 * scale, 9.5 * scale, RED)


def tabletop_details():
    # sauce paw prints marching from the plate straight to the dog;
    # the cat's side of the cloth stays spotless
    paw_print(398, 858, rot=-0.85, scale=1.3)
    paw_print(334, 824, rot=-0.95, scale=1.25)
    paw_print(278, 862, rot=-0.8, scale=1.2)
    # scattered peas and cranberries, kept sparse
    for (x, y) in [(706, 856), (742, 812), (120, 884), (668, 884)]:
        outlined_ellipse(x, y, 11, 11, GREEN, ow=3)
        fill_ellipse(x - 3, y - 3, 4, 4, (0x9E, 0xD8, 0x8A))
    for (x, y) in [(712, 762), (168, 812), (640, 820)]:
        outlined_ellipse(x, y, 10, 10, RED_L, ow=3)
    # two little candles at the back corners of the table
    for x in ():
        outlined_poly([(x - 15, 706), (x + 15, 706), (x + 15, 648),
                       (x - 15, 648)], PAPER, ow=4)
        fill_rect(x - 15, 648, x + 15, 660, RED)
        fill_ellipse(x, 632, 17, 17, GOLD, alpha=80)
        outlined_ellipse(x, 632, 8, 13, GOLD, ow=3)
        fill_ellipse(x, 636, 4, 7, (0xFF, 0xE9, 0x9E))


def caption_bar():
    fill_rect(0, 912, W, H, RED_D)
    fill_rect(0, 912, W, 920, GOLD)
    draw_text("HE'S LYING.", W // 2, 970, 66, CREAM, weight=14)


def render():
    background()
    string_lights()
    christmas_tree()
    wreath()
    cctv_marks()
    dog()                 # dog sits behind the table
    table()
    turkey_skeleton()
    gravy_boat()
    tabletop_details()
    cat()                 # cat sits on top of the table
    # re-draw the dog's pointing paw over the table edge so the
    # standoff fingers stay crisp (arm itself is already above it)
    paw(568, 516, rot=-0.08, scale=1.08, col=DOG_L)
    caption_bar()


# ---------------------------------------------------------------- PNG output
def downsample():
    out = bytearray(W * H * 3)
    for y in range(H):
        r0 = (2 * y) * SW * 3
        r1 = (2 * y + 1) * SW * 3
        o = y * W * 3
        for x in range(W):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            j = o + 3 * x
            out[j]     = (buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3]) >> 2
            out[j + 1] = (buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1] + buf[i1 + 4]) >> 2
            out[j + 2] = (buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2] + buf[i1 + 5]) >> 2
    return out


def write_png(path, pixels):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)                       # filter: none
        raw += pixels[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main():
    render()
    pixels = downsample()
    if os.path.isdir("/output"):
        path = "/output/entry.png"
    else:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "entry.png")
    size = write_png(path, pixels)
    print(f"wrote {path} ({size} bytes)")


if __name__ == "__main__":
    main()
