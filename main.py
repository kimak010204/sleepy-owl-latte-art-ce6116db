#!/usr/bin/env python3
"""Sleepy owl barista pouring a crooked latte heart. Stdlib only.

Renders at 2x (2048x2048) with a tiny scanline rasterizer, box-downscales
to 1024x1024 for anti-aliased edges, and writes a PNG with zlib+struct.
Deterministic: no randomness, no clock, no external assets.
"""
import math
import os
import struct
import zlib

SS = 2                 # supersample factor
OUT = 1024
W = OUT * SS
H = OUT * SS
buf = bytearray(W * H * 3)


def C(hexs):
    return (int(hexs[1:3], 16), int(hexs[3:5], 16), int(hexs[5:7], 16))


# ---- palette -------------------------------------------------------------
INK = C("#472a18")       # warm dark-brown outline
CREAM = C("#fdf3dd")
FACE = C("#fbe8c8")
BROWN = C("#96603a")     # owl body
BROWN_D = C("#7a4a2b")
BROWN_L = C("#b07a4a")
TEAL = C("#3f8a80")      # apron
TEAL_D = C("#2f6d64")
TEAL_L = C("#5aa79b")
TERRA = C("#c65f3d")     # mug
TERRA_D = C("#a34a2e")
TERRA_L = C("#dd7f57")
COFFEE = C("#5a341e")
FOAM = C("#fff8ec")
PINK = C("#f2a18e")
CORAL = C("#e8735a")
STEEL = C("#b9c8cc")
STEEL_D = C("#8fa5ab")
STEEL_L = C("#dde8ea")
WOOD = C("#a9713f")
WOOD_L = C("#c68d52")
WOOD_D = C("#8a5a30")


# ---- rasterizer (coordinates are in 1024-space, scaled by SS) ------------
def _span(y, x0, x1, col, alpha=255):
    if y < 0 or y >= H:
        return
    x0 = max(0, x0)
    x1 = min(W - 1, x1)
    if x1 < x0:
        return
    i = (y * W + x0) * 3
    n = x1 - x0 + 1
    if alpha >= 255:
        buf[i:i + n * 3] = bytes(col) * n
    else:
        a = alpha / 255.0
        ia = 1.0 - a
        r, g, b = col
        for k in range(i, i + n * 3, 3):
            buf[k] = int(buf[k] * ia + r * a)
            buf[k + 1] = int(buf[k + 1] * ia + g * a)
            buf[k + 2] = int(buf[k + 2] * ia + b * a)


def rect(x, y, w, h, col, alpha=255):
    x0, y0 = int(x * SS), int(y * SS)
    x1, y1 = int((x + w) * SS) - 1, int((y + h) * SS) - 1
    for yy in range(y0, y1 + 1):
        _span(yy, x0, x1, col, alpha)


def ellipse(cx, cy, rx, ry, col, alpha=255, rot=0.0):
    if rot:
        pts = []
        cr, sr = math.cos(rot), math.sin(rot)
        for i in range(72):
            t = 2 * math.pi * i / 72
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        poly(pts, col, alpha)
        return
    y0, y1 = int((cy - ry) * SS), int((cy + ry) * SS)
    for yy in range(y0, y1 + 1):
        fy = (yy / SS - cy) / ry
        if abs(fy) > 1:
            continue
        dx = rx * math.sqrt(1 - fy * fy)
        _span(yy, int((cx - dx) * SS), int((cx + dx) * SS), col, alpha)


def poly(pts, col, alpha=255):
    p = [(x * SS, y * SS) for x, y in pts]
    ys = [q[1] for q in p]
    y0, y1 = max(0, int(min(ys))), min(H - 1, int(max(ys)))
    n = len(p)
    for yy in range(y0, y1 + 1):
        yc = yy + 0.5
        xs = []
        for i in range(n):
            x1, y1e = p[i]
            x2, y2e = p[(i + 1) % n]
            if (y1e <= yc < y2e) or (y2e <= yc < y1e):
                xs.append(x1 + (yc - y1e) * (x2 - x1) / (y2e - y1e))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _span(yy, int(xs[i]), int(xs[i + 1]), col, alpha)


def disc(cx, cy, r, col, alpha=255):
    ellipse(cx, cy, r, r, col, alpha)


def line(pts, width, col, alpha=255, closed=False):
    """Thick polyline: dense discs along each segment (round caps/joins)."""
    seq = list(pts) + ([pts[0]] if closed else [])
    r = width / 2.0
    for (x1, y1), (x2, y2) in zip(seq, seq[1:]):
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(dist / max(1.0, r * 0.55)))
        for i in range(steps + 1):
            t = i / steps
            disc(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, r, col, alpha)


def arc(cx, cy, rx, ry, a0, a1, width, col, alpha=255):
    pts = []
    steps = max(8, int(abs(a1 - a0) * max(rx, ry) / 6))
    for i in range(steps + 1):
        t = a0 + (a1 - a0) * i / steps
        pts.append((cx + rx * math.cos(t), cy + ry * math.sin(t)))
    line(pts, width, col, alpha)


def bezier(p0, p1, p2, p3, width, col, alpha=255):
    pts = []
    for i in range(41):
        t = i / 40
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    line(pts, width, col, alpha)


def rrect(x, y, w, h, r, col, alpha=255):
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                       (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(9):
            t = math.radians(a0 + 90 * i / 8)
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    poly(pts, col, alpha)


def heart(cx, cy, w, h, col, alpha=255, tilt=0.0, crooked=0.0):
    """Parametric heart; crooked>0 inflates the left lobe, shrinks the right."""
    pts = []
    for i in range(90):
        t = 2 * math.pi * i / 90
        x = 16 * math.sin(t) ** 3
        y = (13 * math.cos(t) - 5 * math.cos(2 * t)
             - 2 * math.cos(3 * t) - math.cos(4 * t))
        if crooked:
            if x < 0:
                x *= 1.0 + 0.45 * crooked
                y = y * (1.0 + 0.18 * crooked) + 2.2 * crooked
            else:
                x *= 1.0 - 0.48 * crooked
                y = y * (1.0 - 0.30 * crooked) - 1.6 * crooked
        px = x / 17.0 * (w / 2)
        py = -y / 17.0 * (h / 2)
        cr, sr = math.cos(tilt), math.sin(tilt)
        pts.append((cx + px * cr - py * sr, cy + px * sr + py * cr))
    poly(pts, col, alpha)


def sparkle(cx, cy, r, col, alpha=255):
    pts = []
    for i in range(8):
        t = math.pi / 2 + i * math.pi / 4
        rr = r if i % 2 == 0 else r * 0.32
        pts.append((cx + rr * math.cos(t), cy - rr * math.sin(t)))
    poly(pts, col, alpha)


# ---- scene ---------------------------------------------------------------
def draw():
    # wall: warm vertical gradient
    top, bot = C("#fbeed2"), C("#f3d3a4")
    for yy in range(int(720 * SS)):
        t = yy / (720 * SS)
        col = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        _span(yy, 0, W - 1, col)
    rect(0, 720, 1024, 304, C("#eec894"))

    # window (upper left) with morning sky
    rrect(58, 62, 330, 372, 46, INK)
    rrect(72, 76, 302, 344, 36, C("#bfe0d8"))
    rect(72, 250, 302, 170, C("#f7d9a0"))                    # dawn band
    disc(300, 168, 52, C("#ffd76e"))                          # sun
    disc(300, 168, 74, C("#ffe9a8"), alpha=90)
    poly([(72, 420), (72, 368), (140, 332), (214, 362), (288, 330),
          (374, 366), (374, 420)], C("#9dc2ab"))             # soft rolling hills
    rect(214, 76, 14, 344, INK)                               # muntins
    rect(72, 238, 302, 14, INK)
    poly([(90, 434), (374, 434), (760, 760), (300, 760)], C("#fff2c8"), alpha=46)  # light spill

    # shelf with two cups (upper right, quiet)
    rect(648, 252, 318, 16, WOOD_D)
    rect(648, 252, 318, 6, WOOD_L)
    for cx, col in ((700, TEAL), (788, TERRA)):
        arc(cx + 36, 225, 15, 17, -1.25, 1.25, 9, col)        # handle, attached
        rrect(cx - 34, 198, 68, 54, 10, col)
        rect(cx - 34, 198, 68, 10, CREAM)
    rrect(884, 176, 52, 76, 8, C("#d9a05b"))                  # jar
    rect(884, 176, 52, 14, WOOD_D)
    ellipse(910, 220, 15, 20, COFFEE, alpha=160)

    # hanging lamp
    line([(880, 0), (880, 84)], 7, INK)
    for r, a in ((104, 26), (84, 34), (62, 44)):              # soft layered glow
        disc(880, 150, r, C("#ffe9a8"), alpha=a)
    poly([(828, 148), (932, 148), (902, 84), (858, 84)], TEAL_D)
    poly([(828, 148), (932, 148), (922, 128), (838, 128)], TEAL)
    disc(880, 156, 20, C("#fff3c4"))

    # counter: surface then front
    poly([(0, 706), (1024, 668), (1024, 812), (0, 862)], WOOD_L)
    poly([(0, 862), (1024, 812), (1024, 1024), (0, 1024)], WOOD)
    line([(0, 862), (1024, 812)], 8, WOOD_D)
    for x in (140, 330, 520, 710, 900):                       # plank seams
        line([(x, 850 - x * 0.049), (x - 26, 1024)], 5, WOOD_D, alpha=130)
    line([(0, 748), (1024, 712)], 4, WOOD, alpha=110)        # surface grain
    line([(0, 800), (1024, 764)], 4, WOOD, alpha=90)

    # soft shadows on the counter
    ellipse(368, 812, 205, 34, C("#7c4c22"), alpha=110)
    ellipse(742, 934, 238, 36, C("#7c4c22"), alpha=120)
    # saucer under the big mug
    ellipse(742, 922, 228, 38, INK)
    ellipse(742, 916, 228, 38, CREAM)
    ellipse(742, 914, 178, 27, C("#ecd9b8"))

    # stool the tiny owl stands on (tiptoe)
    line([(292, 756), (262, 838)], 17, WOOD_D)
    line([(444, 756), (474, 838)], 17, WOOD_D)
    line([(278, 812), (458, 812)], 11, WOOD_D)
    ellipse(368, 748, 138, 30, INK)
    ellipse(368, 740, 138, 30, TEAL_D)
    ellipse(368, 734, 122, 24, TEAL)

    # ============================ OWL ============================
    ox, oy = 368, 512                       # body centre
    # tail feathers peeking left
    for dx, dy, rot in ((-168, 128, 0.7), (-182, 82, 0.45), (-178, 168, 0.95)):
        ellipse(ox + dx, oy + dy, 74, 30, BROWN_D, rot=rot)
    # ear tufts
    poly([(ox - 150, oy - 128), (ox - 196, oy - 238), (ox - 72, oy - 178)], INK)
    poly([(ox - 142, oy - 134), (ox - 182, oy - 222), (ox - 80, oy - 172)], BROWN)
    poly([(ox + 150, oy - 128), (ox + 200, oy - 232), (ox + 74, oy - 180)], INK)
    poly([(ox + 142, oy - 134), (ox + 186, oy - 216), (ox + 82, oy - 174)], BROWN)
    # ruffled crown feathers sticking up at odd angles
    for x1, y1, x2, y2, x3, y3 in (
            (ox - 52, oy - 196, ox - 78, oy - 252, ox - 18, oy - 206),
            (ox + 6, oy - 208, ox - 4, oy - 264, ox + 44, oy - 202),
            (ox + 62, oy - 192, ox + 98, oy - 242, ox + 94, oy - 182)):
        poly([(x1, y1), (x2, y2), (x3, y3)], BROWN_D)
    # body
    ellipse(ox, oy, 196, 222, INK)
    ellipse(ox, oy, 186, 212, BROWN)
    ellipse(ox - 108, oy + 60, 66, 130, BROWN_L, alpha=120, rot=0.25)
    # scalloped feather rows on the flanks
    for row, yy in enumerate((oy + 30, oy + 82, oy + 134)):
        for xx in (ox - 158, ox + 158):
            arc(xx, yy, 30, 20, 0.15 * math.pi, 0.85 * math.pi, 6, BROWN_D, alpha=150)
    # face
    ellipse(ox, oy - 72, 150, 128, FACE)
    ellipse(ox - 66, oy - 84, 62, 58, C("#f6d9ae"))
    ellipse(ox + 66, oy - 84, 62, 58, C("#f6d9ae"))
    # cheeks
    ellipse(ox - 116, oy - 22, 34, 22, PINK, alpha=190)
    ellipse(ox + 120, oy - 22, 34, 22, PINK, alpha=190)

    # left eye: heavy drooping lid, half-shut, pupil peeking under it
    ex, ey = ox - 66, oy - 84
    ellipse(ex, ey, 41, 45, INK)
    ellipse(ex, ey, 37, 41, C("#ffffff"))
    disc(ex + 9, ey + 18, 16, INK)                            # sleepy pupil, low
    disc(ex + 15, ey + 11, 5, C("#ffffff"))
    # eyelid: a soft tan cap covering the top half, clipped by the eye shape
    lid = [(ex + 40 * math.cos(math.radians(a)), ey + 44 * math.sin(math.radians(a)))
           for a in range(180, 361, 10)]
    lid += [(ex + 34, ey + 2), (ex + 10, ey + 12), (ex - 16, ey + 8), (ex - 36, ey - 2)]
    poly(lid, C("#d99e63"))
    bezier((ex - 37, ey - 4), (ex - 14, ey + 14), (ex + 14, ey + 16),
           (ex + 37, ey - 2), 8, INK)                         # heavy lash line
    for dx, dy in ((-26, 8), (0, 15), (26, 8)):               # three droopy lashes
        line([(ex + dx, ey + dy), (ex + dx - 3, ey + dy + 15)], 6, INK)
    arc(ex - 4, ey - 64, 40, 22, 1.15 * math.pi, 1.8 * math.pi, 8, BROWN_D)  # brow

    # right eye: wide awake, locked on the pour
    ex2, ey2 = ox + 68, oy - 86
    ellipse(ex2, ey2, 42, 48, INK)
    ellipse(ex2, ey2, 38, 44, C("#ffffff"))
    disc(ex2 + 13, ey2 + 12, 20, INK)                         # looking down-right
    disc(ex2 + 20, ey2 + 4, 7, C("#ffffff"))
    disc(ex2 + 6, ey2 + 22, 4, C("#ffffff"))
    arc(ex2 + 2, ey2 - 66, 42, 22, 1.1 * math.pi, 1.85 * math.pi, 8, BROWN_D)

    # beak, slightly open in concentration, tongue-tip poking out
    poly([(ox - 26, oy - 30), (ox + 26, oy - 30), (ox, oy + 8)], INK)
    poly([(ox - 20, oy - 28), (ox + 20, oy - 28), (ox, oy + 2)], C("#f0a13c"))
    ellipse(ox + 22, oy + 12, 15, 10, C("#f28ba0"), rot=0.5)  # tongue tip
    poly([(ox - 14, oy + 2), (ox + 14, oy + 2), (ox, oy + 20)], C("#d97f2a"))

    # sleepy Z's drifting up from the droopy side of the head
    for zx, zy, s, a in ((492, 252, 26, 220), (538, 182, 38, 170)):
        line([(zx, zy), (zx + s, zy), (zx, zy + s), (zx + s, zy + s)], 9, TEAL_D, alpha=a)

    # apron: short straps over the shoulders, bib, pocket, emblem, bow
    line([(ox - 118, oy + 26), (ox - 88, oy + 62)], 18, TEAL_D)
    line([(ox + 118, oy + 26), (ox + 88, oy + 62)], 18, TEAL_D)
    apron = [(ox - 104, oy + 58), (ox + 104, oy + 58), (ox + 142, oy + 196),
             (ox + 96, oy + 222), (ox - 96, oy + 222), (ox - 142, oy + 196)]
    poly(apron, TEAL)
    line(apron, 8, INK, closed=True)
    poly([(ox - 104, oy + 58), (ox + 104, oy + 58), (ox + 112, oy + 96),
          (ox - 112, oy + 96)], TEAL_L)
    heart(ox, oy + 122, 54, 50, CREAM)                        # bib emblem
    rrect(ox - 52, oy + 158, 104, 56, 12, TEAL_D)             # pocket
    line([(ox - 52, oy + 172), (ox + 52, oy + 172)], 5, CREAM, alpha=170)
    for dx in range(-40, 41, 16):                             # stitching
        line([(ox + dx, oy + 166), (ox + dx + 8, oy + 166)], 4, CREAM, alpha=200)
    # left wing resting on the apron (kept slim so the bow shows)
    ellipse(ox - 172, oy + 84, 44, 92, INK, rot=0.30)
    ellipse(ox - 172, oy + 84, 37, 85, BROWN_D, rot=0.30)
    for dy in (-34, 2, 38):
        arc(ox - 172, oy + 84 + dy, 25, 15, 0.2 * math.pi, 0.8 * math.pi, 6, INK, alpha=140)

    # bow tied at the waist, below the wing tip
    bx, by = ox - 138, oy + 178
    poly([(bx, by), (bx - 62, by - 30), (bx - 54, by + 34)], CORAL)
    poly([(bx, by), (bx - 10, by + 64), (bx + 30, by + 42)], CORAL)
    line([(bx, by), (bx - 62, by - 30), (bx - 54, by + 34)], 5, INK, alpha=110)
    disc(bx, by, 15, C("#cf563d"))

    # feet on tiptoe on the stool
    for fx in (ox - 66, ox + 66):
        for toe in (-20, 0, 20):
            line([(fx, oy + 212), (fx + toe, oy + 238)], 13, C("#f0a13c"))
            line([(fx, oy + 212), (fx + toe, oy + 238)], 5, C("#d97f2a"))

    # right wing: a tapered, curved arm reaching to grip the pitcher handle
    wing = [(ox + 118, oy + 30), (ox + 186, oy - 16), (ox + 240, oy - 24),
            (ox + 258, oy + 2), (ox + 226, oy + 34), (ox + 196, oy + 78),
            (ox + 140, oy + 116), (ox + 112, oy + 82)]
    poly(wing, BROWN_D)
    line(wing, 8, INK, closed=True)
    for i in range(3):                                        # feather grooves
        bezier((ox + 140 + i * 6, oy + 62 + i * 18), (ox + 192, oy + 26 + i * 20),
               (ox + 226, oy + 6 + i * 16), (ox + 248, oy + 2 + i * 12), 5, INK, alpha=130)
    disc(ox + 252, oy - 8, 17, BROWN_D)                       # wingtip "hand" on handle

    # ========================= PITCHER =========================
    # handle (wing grips it)
    arc(596, 512, 34, 46, 0.55 * math.pi, 1.5 * math.pi, 17, INK)
    arc(596, 512, 34, 46, 0.55 * math.pi, 1.5 * math.pi, 10, STEEL_D)
    # tilted steel jug, spout high on the right
    jug = [(592, 452), (664, 424), (700, 438), (682, 548), (650, 574),
           (606, 566), (588, 520)]
    poly(jug, STEEL)
    poly([(592, 452), (630, 438), (624, 570), (606, 566), (588, 520)], STEEL_L)
    poly([(656, 428), (700, 438), (682, 548), (652, 572)], STEEL_D, alpha=150)
    line(jug, 8, INK, closed=True)
    ellipse(646, 438, 56, 17, INK, rot=-0.22)                 # rim
    ellipse(646, 438, 50, 13, FOAM, rot=-0.22)                # steamed milk
    poly([(686, 430), (716, 452), (688, 466)], STEEL_D)      # spout lip
    line([(686, 430), (716, 452), (688, 466)], 6, INK)
    # wingtip feathers wrapped over the handle, so the grip reads
    ellipse(578, 500, 20, 30, INK, rot=0.35)
    ellipse(578, 500, 15, 25, BROWN_D, rot=0.35)
    arc(578, 500, 10, 16, 0.2 * math.pi, 0.8 * math.pi, 5, INK, alpha=140)
    # steam curls off the pitcher
    bezier((622, 408), (600, 372), (640, 344), (620, 306), 10, C("#ffffff"), alpha=170)
    bezier((664, 400), (646, 368), (682, 342), (666, 308), 8, C("#ffffff"), alpha=130)

    # =========================== MUG ===========================
    mx, my = 742, 688                       # rim centre
    # handle behind the body
    arc(mx + 196, my + 108, 62, 78, -1.25, 1.25, 40, INK)
    arc(mx + 196, my + 108, 62, 78, -1.25, 1.25, 30, TERRA_D)
    arc(mx + 196, my + 108, 62, 78, -1.25, 1.25, 16, TERRA)
    # body with gently curved sides
    body = []
    for i in range(17):
        t = i / 16
        body.append((mx - 196 + 34 * t * t, my + 226 * t))
    for i in range(16, -1, -1):
        t = i / 16
        body.append((mx + 196 - 34 * t * t, my + 226 * t))
    poly(body, TERRA)
    poly([(mx - 196, my), (mx - 120, my), (mx - 128, my + 226), (mx - 162, my + 226)],
         TERRA_L, alpha=150)
    poly([(mx + 140, my), (mx + 196, my), (mx + 162, my + 226), (mx + 118, my + 226)],
         TERRA_D, alpha=130)
    line(body, 9, INK, closed=True)
    ellipse(mx, my + 226, 162, 26, TERRA_D)                   # base
    ellipse(mx, my + 220, 162, 24, TERRA)
    # little cream stripe + dot pattern on the mug
    arc(mx, my + 150, 176, 30, 0.12 * math.pi, 0.88 * math.pi, 10, CREAM, alpha=200)
    for dx in (-110, -55, 0, 55, 110):
        disc(mx + dx, my + 182 - abs(dx) * 0.06, 9, CREAM, alpha=200)

    # rim + coffee surface (clear top-down tilt so the art reads big)
    ellipse(mx, my, 202, 80, INK)
    ellipse(mx, my, 196, 75, C("#e8b48c"))
    ellipse(mx, my, 182, 67, COFFEE)
    ellipse(mx, my, 166, 59, C("#6f4426"))
    arc(mx, my, 174, 63, 0, 2 * math.pi, 6, C("#a9743f"), alpha=170)   # crema ring

    # THE crooked heart: one lobe huge, one tiny, tilted, off-centre.
    # A tan shadow copy underneath keeps the foam edge crisp on the coffee.
    heart(mx - 14, my + 3, 224, 138, C("#caa06a"), tilt=-0.18, crooked=0.8)
    heart(mx - 18, my - 3, 224, 138, FOAM, tilt=-0.18, crooked=0.8)
    disc(mx + 112, my + 30, 10, FOAM)                         # escaped drip blob
    line([(mx + 92, my + 20), (mx + 124, my + 34)], 7, FOAM)  # short drip trail
    disc(mx - 136, my - 30, 8, FOAM, alpha=220)               # stray foam dots
    disc(mx + 58, my - 40, 6, FOAM, alpha=200)
    sparkle(mx - 168, my - 66, 22, C("#ffe9a8"))
    sparkle(mx + 150, my - 84, 16, C("#ffe9a8"))

    # milk stream: pitcher spout -> heart, clear diagonal
    bezier((712, 456), (736, 540), (734, 606), (726, 664), 13, INK, alpha=60)
    bezier((712, 456), (736, 540), (734, 606), (726, 664), 9, FOAM)
    bezier((708, 460), (730, 540), (729, 604), (722, 660), 3, C("#ffffff"))
    disc(748, 560, 6, FOAM)                                   # stray droplets
    disc(716, 596, 5, FOAM)
    ellipse(726, 668, 20, 7, FOAM)                            # splash where it lands

    # steam off the mug (right side only, clear of pitcher and stream)
    bezier((884, 600), (862, 556), (898, 526), (880, 484), 9, C("#ffffff"), alpha=120)

    # two sugar cubes waiting on the counter
    for sx, sy in ((508, 896), (548, 912)):
        poly([(sx, sy), (sx + 34, sy - 8), (sx + 42, sy + 20), (sx + 8, sy + 28)], INK)
        poly([(sx + 3, sy + 2), (sx + 33, sy - 5), (sx + 39, sy + 18), (sx + 9, sy + 25)], CREAM)

    # scattered coffee beans on the counter
    for bx2, by2, rot in ((150, 806, 0.5), (196, 828, -0.4), (492, 862, 0.9),
                          (120, 852, 1.2), (448, 838, 0.2)):
        ellipse(bx2, by2, 20, 14, COFFEE, rot=rot)
        line([(bx2 - 14 * math.cos(rot), by2 - 14 * math.sin(rot)),
              (bx2 + 14 * math.cos(rot), by2 + 14 * math.sin(rot))], 4, C("#3c2110"))


# ---- output --------------------------------------------------------------
def downscale():
    out = bytearray(OUT * OUT * 3)
    for y in range(OUT):
        r0 = (2 * y) * W * 3
        r1 = (2 * y + 1) * W * 3
        o = y * OUT * 3
        for x in range(OUT):
            i = x * 6
            j = o + x * 3
            out[j] = (buf[r0 + i] + buf[r0 + i + 3] + buf[r1 + i] + buf[r1 + i + 3]) >> 2
            out[j + 1] = (buf[r0 + i + 1] + buf[r0 + i + 4] + buf[r1 + i + 1] + buf[r1 + i + 4]) >> 2
            out[j + 2] = (buf[r0 + i + 2] + buf[r0 + i + 5] + buf[r1 + i + 2] + buf[r1 + i + 5]) >> 2
    return bytes(out)


def png_bytes(rgb):
    raw = bytearray()
    stride = OUT * 3
    for y in range(OUT):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", OUT, OUT, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    draw()
    data = png_bytes(downscale())
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "entry.png"), "wb") as f:
        f.write(data)


if __name__ == "__main__":
    main()
