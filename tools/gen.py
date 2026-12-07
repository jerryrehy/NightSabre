#!/usr/bin/env python3
"""Generates the Watch Face Format XML and PNG previews from one scene description.

The scene is a small tree of Group / Draw / Text / Picture / Choice nodes. One backend writes it as
WFF XML, the other renders it with Pillow (using preview values for the data-driven parts).

Run:  python3 tools/gen.py
Writes src/main/res/raw/watchface.xml, src/main/res/values{,-cs}/strings.xml,
src/main/res/drawable-nodpi/*.png and previews/*.png.
"""
import functools
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "src" / "main" / "res"
PREVIEWS = ROOT / "previews"
AUREBESH = "aurebesh_canon"
SYSTEM = "SYNC_TO_DEVICE"
# Fonts for measuring and previews; Roboto (bundled, any OS) stands in for the watch's system font.
FONT_DIR = ROOT / "tools" / "fonts"
FONT_FILES = {AUREBESH: str(RES / "font" / "aurebesh_canon.otf"), SYSTEM: str(FONT_DIR / "Roboto-Regular.ttf"),
              (SYSTEM, "BOLD"): str(FONT_DIR / "Roboto-Bold.ttf")}


def font(family, size, weight=None):
    return ImageFont.truetype(FONT_FILES.get((family, weight), FONT_FILES[family]), round(size))

W = 450          # WFF canvas, scaled by the system to the real display (466 px on Xiaomi Watch 2)
C = W / 2

# Saber colors: id, label, blade, glow, core. They are a ColorConfiguration "saber"; each option holds the
# colors 0 blade, 1 glow, 2 core, 3 text (glow lightened). In the scene they are written as tokens.
SABERS = [
    ("purple", ("Purple", "Fialová"), "#A64DFF", "#A64DFF", "#FFFFFF"),
    ("blue", ("Blue", "Modrá"), "#2E7BFF", "#2E7BFF", "#FFFFFF"),
    ("turquoise", ("Turquoise", "Tyrkysová"), "#1FE0D0", "#1FE0D0", "#FFFFFF"),
    ("green", ("Green", "Zelená"), "#3DFF4F", "#3DFF4F", "#FFFFFF"),
    ("yellow", ("Yellow", "Žlutá"), "#FFC21A", "#FFC21A", "#FFFFFF"),
    ("orange", ("Orange", "Oranžová"), "#FF6A10", "#FF6A10", "#FFFFFF"),
    ("red", ("Red", "Červená"), "#FF2A2A", "#FF2A2A", "#FFFFFF"),
    ("pink", ("Pink", "Růžová"), "#FF4FC8", "#FF4FC8", "#FFFFFF"),
    ("white", ("White", "Bílá"), "#E6EEFF", "#E6EEFF", "#FFFFFF"),
    ("dark", ("Black & white", "Černobílá"), "#0A0B0D", "#EEF2F8", "#000000"),  # black blade, white halo
]
DEFAULT_SABER = "yellow"

# Color tokens: [CONFIGURATION.saber.N] in the XML, the chosen saber in previews.
BLADE, GLOW, CORE, TXT = "[blade]", "[glow]", "[core]", "[text]"
TOKEN_SLOT = {BLADE: 0, GLOW: 1, CORE: 2, TXT: 3}
TEXT_LIGHTEN = 0.35          # data texts: saber glow mixed with this much white, readable on the dark sky


def lighten(hex_rgb, k=TEXT_LIGHTEN):
    rgb = [int(hex_rgb[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(c + (255 - c) * k):02X}" for c in rgb)

BATTERY_RED, BATTERY_ORANGE = "#FF3030", "#FF8C1A"
YELLOW = "#FFE81F"
TEXT = "#E8ECF2"
NAVY_CENTER = "#0D1E45"
NAVY_EDGE = "#02040C"
SILVER = "#B8BEC6"
SHROUD = "#7A8089"
GRIP = "#2A2E35"
CAP = "#15181D"

# Dial geometry (radii from the center)
RING_SOLID_R, RING_SOLID_W = 224, 2            # 223..225: solid line at the very edge
RING_GLOW = [(222.5, 200), (221.5, 150), (220.5, 105), (219.5, 65), (218.5, 30)]  # 218..223, 1 px steps
TICK_OUT = 225                                  # ticks run to the very edge (the notification ring may cover them)
NUMBER_R, NUMBER_SIZE = 200, 34
SECOND_LEN, SECOND_W, SECOND_HUB = 208, 1.6, 2.2

# Four slots, one per quadrant. Angles in math convention (0° at 3 o'clock, counterclockwise).
SLOT_R = 109                     # base distance from the center (always-on "Bottom only" content)
# The slots sit further out: by half the gap between the precipitation ring (radius 53, width 4.5) at
# SLOT_R and the inner end of the hour tick (length 14).
QUAD_R = SLOT_R + ((225 - 14) - (SLOT_R + 53 + 4.5 / 2)) / 2      # 132.4


def slot_center(math_ang, r):
    a = math.radians(math_ang)
    return round(C + r * math.cos(a), 1), round(C - r * math.sin(a), 1)


# id, label, center, default content
SLOTS = [(sid, label, slot_center(ang, QUAD_R), kind) for sid, label, ang, kind in (
    ("slot_1", ("Top right", "Vpravo nahoře"), 60, "battery"),
    ("slot_2", ("Bottom right", "Vpravo dole"), 330, "date"),
    ("slot_3", ("Bottom left", "Vlevo dole"), 240, "steps"),
    ("slot_4", ("Top left", "Vlevo nahoře"), 150, "weather"))]
AOD_BOTTOM_CENTER = (C, C + SLOT_R)   # always-on "Bottom only" content sits at 6 o'clock
# Always-on: which slots stay visible
AOD_OPTIONS = [("bottom", ("Bottom only (own content)", "Jen dole (vlastní obsah)"), {"aod_bottom"}),
               ("all", ("All", "Všechny"), {s[0] for s in SLOTS}),
               ("none", ("None", "Žádné"), set())]
DEFAULT_AOD = "bottom"
DEFAULT_AOD_BOTTOM = "steps"     # "Bottom only" has its own content choice, independent of the main screen
SLOT_KINDS = [("steps", ("Steps", "Kroky")), ("heart", ("Heart rate", "Tep")), ("weather", ("Weather", "Počasí")),
              ("rain", ("Precipitation", "Srážky")), ("time", ("Digital time", "Digitální čas")),
              ("battery", ("Battery", "Baterie")), ("date", ("Date", "Datum")), ("none", ("None", "Nic"))]
RAIN_R, RAIN_W, RAIN_SEGMENTS = 53, 4.5, 100   # precipitation ring around the weather slot

BATT_W, BATT_H, BATT_SEGMENTS = 72, 26, 10
TEXT_BOX_H = 40
# Day names come localized from the watch ([DAY_OF_WEEK_S], upper-cased); these only size the layout.
DAY_ABBRS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT", "NE", "PO", "ÚT", "ST", "ČT", "PÁ", "SO"]

PREVIEW_ANGLES = {"hour": (10 + 8 / 60) * 30, "minute": (8 + 32 / 60) * 6, "second": 32 * 6}
SAMPLE = dict(day="WED", date="02/12/26", temp="3°", low_high="-2°/5°", rain=40, battery=78,
              charging=False, weather="cloud", notifications=True, steps="6482", heart="72", time="10:08",
              week="49")
CONFIG = {}       # option chosen for each configuration in previews


def reset_config():
    CONFIG.clear()
    CONFIG.update({"saber": DEFAULT_SABER, "aod_slots": DEFAULT_AOD,
                   "aod_bottom": DEFAULT_AOD_BOTTOM})
    CONFIG.update({sid: kind for sid, _, _, kind in SLOTS})


reset_config()


# ---------------------------------------------------------------- scene model

@dataclass
class Group:
    name: str
    children: list
    alpha: int = 255
    ambient: int | None = None          # alpha in always-on mode (None = same as alpha)
    alpha_expr: str | None = None       # data-driven alpha
    preview_alpha: int | None = None    # value of alpha_expr in previews
    angle_expr: str | None = None       # data-driven rotation around the center
    preview_angle: float = 0
    box: tuple | None = None            # x, y, w, h (default: full canvas); children are relative to it,
                                        # rotation and scale pivot on its center
    scale_expr: str | None = None       # data-driven uniform scale
    preview_scale: float = 1.0
    x_expr: str | None = None           # data-driven position of the box (needs box)
    preview_dx: float = 0
    y_expr: str | None = None
    preview_dy: float = 0


@dataclass
class Draw:
    name: str
    shapes: list
    alpha: int = 255
    ambient: int | None = None


@dataclass
class Text:
    name: str
    box: tuple             # x, y, w, h
    align: str             # CENTER | START
    family: str
    size: float
    color: str
    text: str              # format string or static text
    params: list = field(default_factory=list)
    preview: str | None = None
    weight: str | None = None   # Font weight, e.g. BOLD; data texts default to bold (see __post_init__)
    upper: bool = False         # upper-case the text on the watch (preview text is given upper-cased)

    def __post_init__(self):
        if self.weight is None and self.family == SYSTEM:
            self.weight = "BOLD"


@dataclass
class Picture:
    name: str
    box: tuple             # x, y, w, h
    resource: str          # drawable name
    image: object          # Pillow image used for the preview
    ambient: int | None = None
    alpha: int = 255
    tint: str | None = None


@dataclass
class Choice:
    """A ListConfiguration: options is a list of (option id, node); one is shown."""
    config: str
    options: list


def normal_only(name, children):
    return Group(name, children, ambient=0)


def ambient_only(name, children):
    return Group(name, children, alpha=0, ambient=255)


def polar(ang_deg, r, cx=C, cy=C):
    a = math.radians(ang_deg)
    return cx + r * math.sin(a), cy - r * math.cos(a)


def with_alpha_hex(hex_rgb, alpha):
    return f"#{alpha:02X}{hex_rgb[1:]}"


def show_if(name, children, expr, on):
    return Group(name, children, alpha_expr=f"({expr}) ? 255 : 0", preview_alpha=255 if on else 0)


def text(name, cx, cy, size, color, txt, params=None, preview=None, family=SYSTEM, w=120):
    return Text(name, (cx - w / 2, cy - TEXT_BOX_H / 2, w, TEXT_BOX_H), "CENTER", family, size, color, txt,
                params or [], preview)


# Shapes (colors are "#RRGGBB", "#AARRGGBB" or a saber token like "[glow]"):
#   ("rect", x, y, w, h, color)            ("rrect", x, y, w, h, r, color)
#   ("rrect_stroke", x, y, w, h, r, color, width)
#   ("ellipse", cx, cy, r, color)          ("oval", cx, cy, rx, ry, color)
#   ("ring", cx, cy, r, color, width)
#   ("line", x1, y1, x2, y2, color, width, cap)
#   ("arc", cx, cy, r, start, end, color, width)       angles: 0 = 12 o'clock, clockwise
#   ("dash_arc", cx, cy, r, color, width, segments, end_expr, preview_pct)
#        full circle split into segments; with end_expr only the first end_expr % are drawn
#   ("radial_rect", x, y, w, h, cx, cy, r, c0, c1)     ("radial_ellipse", cx, cy, r, c0, c1)


# ---------------------------------------------------------------- baked layers
# Static layers are rendered once into PNGs: a bitmap is far cheaper for the watch than hundreds of
# vector shapes redrawn every second. Saber-colored layers are baked white and tinted on the watch.

DISPLAY_PX = 466                 # Xiaomi Watch 2 resolution; baked images are made at this scale
BAKED = {}                       # resource name -> image, saved by main()


def bake(name, nodes, white=True):
    """Renders nodes into an image cropped to its content. Returns (resource, image, box in canvas units)."""
    res = f"bake_{name}"
    if res in BAKED:
        return BAKED[res]
    saved = dict(PALETTE)
    if white:
        PALETTE.update({k: "#FFFFFF" for k in (BLADE, GLOW, CORE, TXT)})
    layer = Image.new("RGBA", (N, N))
    for node in nodes:
        sub = render_node(node, False)
        if sub is not None:
            layer.alpha_composite(sub)
    PALETTE.clear()
    PALETTE.update(saved)
    x0, y0, x1, y1 = layer.getbbox()
    x0, y0 = max(0, x0 - SS) // SS * SS, max(0, y0 - SS) // SS * SS        # whole canvas pixels
    x1, y1 = min(N, (x1 + 2 * SS) // SS * SS), min(N, (y1 + 2 * SS) // SS * SS)
    crop = layer.crop((x0, y0, x1, y1))
    k = DISPLAY_PX / W
    img = crop.resize((max(1, round(crop.width / SS * k)), max(1, round(crop.height / SS * k))), Image.LANCZOS)
    BAKED[res] = (res, img, (x0 / SS, y0 / SS, (x1 - x0) / SS, (y1 - y0) / SS))
    return BAKED[res]


def baked_picture(name, nodes, white=True, **kw):
    res, img, box = bake(name, nodes, white)
    return Picture(name, box, res, img, tint=GLOW if white else None, **kw)


# ---------------------------------------------------------------- background and dial

def stars():
    rnd = random.Random(42)
    out = []
    for _ in range(150):
        r = math.sqrt(rnd.random()) * 220
        a = rnd.random() * 2 * math.pi
        x, y = C + r * math.cos(a), C + r * math.sin(a)
        p = rnd.random()
        d = rnd.uniform(1.2, 2.0) if p < 0.7 else rnd.uniform(2.0, 2.8) if p < 0.95 else rnd.uniform(3.0, 3.8)
        color = rnd.choice(["#FFFFFF", "#FFFFFF", "#CFE0FF", "#FFF2D0"])
        alpha = rnd.randint(110, 255) if d > 2 else rnd.randint(70, 200)
        out.append(("ellipse", x, y, d / 2, with_alpha_hex(color, alpha)))
    return out


def sky_bg():
    return normal_only("sky", [Draw("sky_bg", [("radial_rect", 0, 0, W, W, C, C, 260, NAVY_CENTER, NAVY_EDGE)])])


# ---------------------------------------------------------------- animated sky
# Time in seconds since midnight, with milliseconds (drives the animations; frozen in always-on).
T_EXPR = "([HOUR_0_23] * 3600 + [MINUTE] * 60 + [SECOND_MILLISECOND])"
PREVIEW_T = 10 * 3600 + 8 * 60 + 32.0

# Fly-through: WARP_LAYERS copies of one star image zoom out of the center, each fading in small and
# fading out large, phase-shifted so the sky is always full. Each pass a layer comes back turned by
# the golden angle, so the pattern does not visibly repeat.
WARP_LAYERS = 4
WARP_PERIOD = 40.0                       # seconds for one layer to fly from the center past the edge
WARP_S0, WARP_GROW = 0.35, 6.0           # scale at the start of a pass, growth factor over the pass
WARP_SPIN = 0.12                         # slow roll of the whole field, degrees per second
WARP_EXTENT = 450                        # star image covers a square of 2 * WARP_EXTENT canvas units
WARP_PX = 1200

# Nebulae: irregular clouds that do not turn; each one slowly swells and shrinks, drifts a little and
# fades in and out on its own clock. Overlapping clouds cross-fade, so the nebula seems to change shape.
# All motion is a sum of sines at unrelated periods (picked from the seed), which reads as random.
# (center, radius, peak alpha, seed)
NEBULA_CLOUDS = [
    ((150, 140), 185, 200, 7),
    ((185, 175), 150, 180, 41),
    ((315, 325), 160, 175, 23),
    ((285, 290), 135, 160, 58),
    ((330, 120), 115, 130, 91),
]
NEBULA_SWELL = 0.14          # scale varies by about +-14 %
NEBULA_DRIFT = 14            # position wanders by about +-14 canvas units


def nebula_motion(seed):
    """Random wave sets (amplitude, period s, phase) for alpha, scale, x and y of one cloud."""
    rnd = random.Random(seed * 7919)
    wave = lambda amp, lo, hi: (amp * rnd.uniform(0.7, 1.0), rnd.uniform(lo, hi), rnd.uniform(0, 2 * math.pi))
    return dict(alpha=[wave(0.6, 25, 60), wave(0.4, 11, 23)],
                scale=[wave(NEBULA_SWELL * 0.65, 30, 55), wave(NEBULA_SWELL * 0.35, 13, 21)],
                x=[wave(NEBULA_DRIFT * 0.7, 40, 80), wave(NEBULA_DRIFT * 0.3, 17, 29)],
                y=[wave(NEBULA_DRIFT * 0.7, 40, 80), wave(NEBULA_DRIFT * 0.3, 17, 29)])


def waves_expr(waves):
    return " + ".join(f"{f(amp)} * sin({T_EXPR} / {f(per)} + {f(ph)})" for amp, per, ph in waves)


def waves_value(waves, t=PREVIEW_T):
    return sum(amp * math.sin(t / per + ph) for amp, per, ph in waves)


def warp_phase(i):
    return f"fract({T_EXPR} / {f(WARP_PERIOD)} + {f(i / WARP_LAYERS)})"


def warp_values(i, t=PREVIEW_T):
    """Python twin of the WFF expressions below, for previews: (scale, alpha, angle)."""
    u = t / WARP_PERIOD + i / WARP_LAYERS
    p = u - math.floor(u)
    alpha = 255 * math.sin(math.pi * p)
    return WARP_S0 * WARP_GROW ** p, round(alpha), math.floor(u) * 137.5 + t * WARP_SPIN


@functools.lru_cache(maxsize=None)
def warp_star_image():
    """Stars on a transparent square; sized for scale 1 (they grow with the zoom)."""
    rnd = random.Random(1977)
    k = WARP_PX / (2 * WARP_EXTENT)       # image px per canvas unit
    ss = 4
    img = Image.new("RGBA", (WARP_PX * ss, WARP_PX * ss), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    for _ in range(520):
        r = math.sqrt(rnd.random()) * WARP_EXTENT * 1.4
        a = rnd.random() * 2 * math.pi
        x, y = WARP_EXTENT + r * math.cos(a), WARP_EXTENT + r * math.sin(a)
        p = rnd.random()
        dia = rnd.uniform(1.1, 1.7) if p < 0.75 else rnd.uniform(1.7, 2.4) if p < 0.96 else rnd.uniform(2.6, 3.2)
        col = rnd.choice([(255, 255, 255), (255, 255, 255), (207, 224, 255), (255, 242, 208)])
        alpha = rnd.randint(150, 255)
        rr = dia / 2 * k * ss
        d.ellipse([x * k * ss - rr, y * k * ss - rr, x * k * ss + rr, y * k * ss + rr], fill=col + (alpha,))
    return img.resize((WARP_PX, WARP_PX), Image.LANCZOS)


def warp_field():
    img = warp_star_image()
    BAKED["warp_stars"] = ("warp_stars", img, None)
    e = WARP_EXTENT
    layers = []
    for i in range(WARP_LAYERS):
        pic = [Picture(f"warp{i}_stars", (0, 0, 2 * e, 2 * e), "warp_stars", img)]
        box = (C - e, C - e, 2 * e, 2 * e)
        ph = warp_phase(i)
        scale, alpha, angle = warp_values(i)
        g = Group(f"warp{i}", pic, box=box,
                  scale_expr=f"{f(WARP_S0)} * pow({f(WARP_GROW)}, {ph})", preview_scale=scale,
                  alpha_expr=f"255 * sin(3.14159 * {ph})", preview_alpha=alpha,
                  angle_expr=f"floor({T_EXPR} / {f(WARP_PERIOD)} + {f(i / WARP_LAYERS)}) * 137.5 + {T_EXPR} * {f(WARP_SPIN)}",
                  preview_angle=angle)
        layers.append(g)
    return Group("warp", layers)


def fbm(px, seed, octaves=5, base=4):
    """Fractal value noise in 0..1."""
    rng = np.random.default_rng(seed)
    out = np.zeros((px, px), np.float32)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        n = base * 2 ** o
        grid = rng.random((n + 1, n + 1)).astype(np.float32)
        layer = np.asarray(Image.fromarray(grid, "F").resize((px, px), Image.BICUBIC), np.float32)
        out += amp * layer
        total += amp
        amp *= 0.55
    out /= total
    return (out - out.min()) / (out.max() - out.min())


@functools.lru_cache(maxsize=None)
def nebula_cloud_image(seed, peak, px=400):
    """White wispy cloud (alpha only), lopsided so its rotation is visible; tinted on the watch."""
    yy, xx = np.mgrid[0:px, 0:px].astype(np.float32)
    u, v = (xx - px / 2 + 0.5) / (px / 2), (yy - px / 2 + 0.5) / (px / 2)
    wx, wy = fbm(px, seed + 1, 3, 2) - 0.5, fbm(px, seed + 2, 3, 2) - 0.5      # domain warp
    rng = np.random.default_rng(seed)
    shape = np.zeros((px, px), np.float32)
    for _ in range(4):                                  # a few off-center lobes
        ang, dist = rng.random() * 2 * np.pi, rng.uniform(0.1, 0.45)
        cx, cy, sx, sy = dist * np.cos(ang), dist * np.sin(ang), rng.uniform(0.25, 0.5), rng.uniform(0.12, 0.3)
        rot = rng.random() * np.pi
        du, dv = u + wx * 0.5 - cx, v + wy * 0.5 - cy
        a = (du * np.cos(rot) + dv * np.sin(rot)) / sx
        b = (-du * np.sin(rot) + dv * np.cos(rot)) / sy
        shape = np.maximum(shape, np.exp(-(a * a + b * b)) * rng.uniform(0.6, 1.0))
    detail = fbm(px, seed + 3)
    glow = 0.3 * np.exp(-(u * u + v * v) / 0.3)          # soft haze under the wisps
    dens = np.maximum(shape * (0.45 + 0.8 * detail ** 1.3), glow)
    edge = np.clip((1 - np.hypot(u, v)) / 0.25, 0, 1)      # fully clear before the square's corners
    a = np.clip(dens * edge, 0, 1) * peak
    img = Image.new("RGBA", (px, px), (255, 255, 255, 0))
    img.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
    return img


def nebula_values(m, t=PREVIEW_T):
    """Python twin of the WFF expressions, for previews: (alpha, scale, dx, dy)."""
    a = 255 * min(max(0.4 + waves_value(m["alpha"], t), 0), 1)
    return round(a), 1 + waves_value(m["scale"], t), waves_value(m["x"], t), waves_value(m["y"], t)


def nebula_clouds():
    groups = []
    for i, ((cx, cy), r, peak, seed) in enumerate(NEBULA_CLOUDS):
        img = nebula_cloud_image(seed, peak)
        m = nebula_motion(seed)
        a, sc, dx, dy = nebula_values(m)
        groups.append(Group(f"nebula{i}", [Picture(f"nebula{i}_img", (0, 0, 2 * r, 2 * r), f"nebula_cloud{i}", img,
                                                   tint=GLOW)],
                            box=(cx - r, cy - r, 2 * r, 2 * r),
                            alpha_expr=f"255 * clamp(0.4 + {waves_expr(m['alpha'])}, 0, 1)", preview_alpha=a,
                            scale_expr=f"1 + {waves_expr(m['scale'])}", preview_scale=sc,
                            x_expr=f"{f(cx - r)} + {waves_expr(m['x'])}", preview_dx=dx,
                            y_expr=f"{f(cy - r)} + {waves_expr(m['y'])}", preview_dy=dy))
        BAKED[f"nebula_cloud{i}"] = (f"nebula_cloud{i}", img, None)
    return Group("nebula", groups)


def animated_sky():
    """Stars flying out of the center and drifting nebula clouds in the saber color."""
    return normal_only("sky_layers", [warp_field(), nebula_clouds()])


def notification_ring():
    parts = [Draw(f"ring_glow{i}", [("ring", C, C, r, GLOW, 1)], alpha=a) for i, (r, a) in enumerate(RING_GLOW)]
    parts.append(Draw("ring_solid", [("ring", C, C, RING_SOLID_R, GLOW, RING_SOLID_W)]))
    return show_if("notification_ring", [baked_picture("notification_ring", parts)], "[UNREAD_NOTIFICATION_COUNT] > 0", SAMPLE["notifications"])


def tick(ang, length, color, width):
    (x1, y1), (x2, y2) = polar(ang, TICK_OUT - length), polar(ang, TICK_OUT)
    return ("line", x1, y1, x2, y2, color, width, "BUTT")


def ticks_normal():
    shapes = []
    for i in range(60):
        if i % 15 == 0:
            continue                       # numbers sit at 12 / 3 / 6 / 9
        shapes.append(tick(i * 6, 14, YELLOW, 2) if i % 5 == 0 else tick(i * 6, 7, YELLOW, 1))
    return Draw("ticks", shapes)


def ticks_ambient():
    shapes = [tick(h * 30, 20, GLOW, 2) if h % 3 == 0 else tick(h * 30, 14, GLOW, 1) for h in range(12)]
    return Draw("ticks_ambient", shapes)


def numbers():
    out = []
    for label, ang in (("12", 0), ("3", 90), ("6", 180), ("9", 270)):
        nx, ny = polar(ang, NUMBER_R)
        out.append(Text(f"number_{label}", (nx - 40, ny - NUMBER_SIZE * 0.65, 80, NUMBER_SIZE * 1.3),
                        "CENTER", AUREBESH, NUMBER_SIZE, GLOW, label))
    return out


# ---------------------------------------------------------------- icons (stroke primitives, 24 px box)

ICON_STROKE = 1.8


def _cloud(dy=0.0):
    return [("arc", -5, 1 + dy, 4, 180, 360),
            ("arc", 0.5, -1.5 + dy, 5.5, -75, 85),
            ("arc", 6, 1.8 + dy, 3.2, 0, 180),
            ("line", -5, 5 + dy, 6, 5 + dy)]


def weather_icons():
    rays = [("line", *polar(a, 7.2, 0, 0), *polar(a, 10, 0, 0)) for a in range(0, 360, 45)]
    return {
        "sun": [("circle", 0, 0, 4.5)] + rays,
        "moon": [("arc", -1, 1, 8, 113, 353), ("arc", 3, -2, 7, 151, 315)],  # crescent: outer + inner arc
        "cloud": _cloud(),
        "fog": [("line", -9, -5, 9, -5), ("line", -7, 0, 9, 0), ("line", -9, 5, 6, 5)],
        "rain": _cloud(-3) + [("line", -4, 5, -5.5, 9), ("line", 0.5, 5, -1, 9), ("line", 5, 5, 3.5, 9)],
        "snow": _cloud(-3) + [("circle", -4, 7.5, 0.8), ("circle", 0.5, 9, 0.8), ("circle", 5, 7.5, 0.8)],
        "storm": _cloud(-3) + [("line", 1.5, 3.5, -1.5, 7.5), ("line", -1.5, 7.5, 2, 7.5), ("line", 2, 7.5, -1, 11)],
        "wind": [("line", -9, -4, 4, -4), ("arc", 4, -6.5, 2.5, 180, 450),
                 ("line", -9, 1, 7, 1), ("line", -9, 6, 2, 6), ("arc", 2, 8.5, 2.5, 360, 90)],
    }


HEART_ICON = [("arc", -3.3, -1.8, 3.4, 230, 450), ("arc", 3.3, -1.8, 3.4, 270, 490),
              ("line", *polar(230, 3.4, -3.3, -1.8), 0, 7), ("line", *polar(130, 3.4, 3.3, -1.8), 0, 7)]
STEPS_ICON = [("oval", -3.6, -1.5, 2.6, 4.2), ("oval", -3.6, 5.2, 2.0, 1.7),
              ("oval", 3.6, -5.5, 2.6, 4.2), ("oval", 3.6, 1.2, 2.0, 1.7)]
BOLT_ICON = [("line", 2.5, -8, -3, 1), ("line", -3, 1, 3, -1), ("line", 3, -1, -2.5, 8)]

WEATHER_RULES = {
    "sun": "([WEATHER.CONDITION] == 1 || [WEATHER.CONDITION] == 8) && [WEATHER.IS_DAY]",
    "moon": "([WEATHER.CONDITION] == 1 || [WEATHER.CONDITION] == 8) && ![WEATHER.IS_DAY]",
    "cloud": "[WEATHER.CONDITION] == 0 || [WEATHER.CONDITION] == 2 || [WEATHER.CONDITION] == 14",
    "fog": "[WEATHER.CONDITION] == 3 || [WEATHER.CONDITION] == 13",
    "rain": "[WEATHER.CONDITION] == 4 || [WEATHER.CONDITION] == 6 || [WEATHER.CONDITION] == 10 || [WEATHER.CONDITION] == 12",
    "snow": "[WEATHER.CONDITION] == 5 || [WEATHER.CONDITION] == 7 || [WEATHER.CONDITION] == 11",
    "storm": "[WEATHER.CONDITION] == 9",
    "wind": "[WEATHER.CONDITION] == 15",
}


def icon_shapes(prims, ox, oy, color, scale=1.0, stroke=ICON_STROKE):
    out = []
    for p in prims:
        if p[0] == "line":
            _, x1, y1, x2, y2 = p
            out.append(("line", ox + x1 * scale, oy + y1 * scale, ox + x2 * scale, oy + y2 * scale, color, stroke, "ROUND"))
        elif p[0] == "arc":
            _, cx, cy, r, a0, a1 = p
            out.append(("arc", ox + cx * scale, oy + cy * scale, r * scale, a0, a1, color, stroke))
        elif p[0] == "circle":
            _, cx, cy, r = p
            out.append(("ring", ox + cx * scale, oy + cy * scale, r * scale, color, stroke))
        elif p[0] == "oval":
            _, cx, cy, rx, ry = p
            out.append(("oval", ox + cx * scale, oy + cy * scale, rx * scale, ry * scale, color))
    return out


# ---------------------------------------------------------------- slot contents
# Each builder gets (prefix, cx, cy, amb). amb=False: normal look (yellow icons, light text);
# amb=True: always-on look, everything in the saber color, no decorations.

def colors(amb):
    """(icon color, text color): icons yellow, every number and letter in the saber color."""
    return (GLOW, GLOW) if amb else (YELLOW, TXT)


def slot_steps(p, cx, cy, amb):
    ic, tc = colors(amb)
    return [Draw(f"{p}_icon", icon_shapes(STEPS_ICON, cx, cy - 17, ic, 1.45, 2.4)),
            text(f"{p}_value", cx, cy + 12, 27, tc, "%d", ["[STEP_COUNT]"], SAMPLE["steps"])]


def slot_heart(p, cx, cy, amb):
    ic, tc = colors(amb)
    return [Draw(f"{p}_icon", icon_shapes(HEART_ICON, cx, cy - 17, ic, 1.45, 2.4)),
            text(f"{p}_value", cx, cy + 12, 27, tc, "%d", ["[HEART_RATE]"], SAMPLE["heart"])]


def slot_time(p, cx, cy, amb):
    return [text(f"{p}_value", cx, cy, 32, GLOW, "%s:%s", ["[HOUR_0_23_Z]", "[MINUTE_Z]"], SAMPLE["time"],
                 family=AUREBESH, w=140)]


DAY_GAP = 9          # space on each side of the bar between the day name and the week number


def text_width(txt, size):
    """Width of bold system text (Roboto stands in for the watch font, close enough for centering)."""
    return font(SYSTEM, size * 4, "BOLD").getlength(txt) / 4


def slot_date(p, cx, cy, amb):
    ic, tc = colors(amb)
    dy = cy - 14
    box = lambda x0, w: (x0, dy - TEXT_BOX_H / 2, w, TEXT_BOX_H)
    # "WED | 49": the bar is fixed, placed so that an average day name and a two-digit week sit centered
    dw, nw = sum(text_width(d, 25) for d in DAY_ABBRS) / len(DAY_ABBRS), text_width("88", 23)
    sep = cx - (dw + 2 * DAY_GAP + nw) / 2 + dw + DAY_GAP
    parts = [Text(f"{p}_day", box(sep - DAY_GAP - 90, 90), "END", SYSTEM, 25, ic, "%s", ["[DAY_OF_WEEK_S]"],
                  SAMPLE["day"], upper=True),
             Draw(f"{p}_bar", [("line", sep, dy - 10, sep, dy + 10, ic, 2.2, "BUTT")]),
             Text(f"{p}_week", box(sep + DAY_GAP, 50), "START", SYSTEM, 23, ic, "%d", ["[WEEK_IN_YEAR]"],
                  SAMPLE["week"])]
    parts.append(text(f"{p}_date", cx, cy + 15, 23, tc, "%s/%s/%s", ["[DAY_Z]", "[MONTH_Z]", "[YEAR_S]"],
                      SAMPLE["date"], w=140))
    return parts


def slot_battery(p, cx, cy, amb):
    """10 segments of 10 %. 1-2 lit segments are red, 3-4 orange, 5 and more use the saber color.
    While charging a bolt crosses the battery."""
    ic, _ = colors(amb)
    x0, y0 = cx - BATT_W / 2, cy - BATT_H / 2
    parts = [Draw(f"{p}_body", [("rrect_stroke", x0, y0, BATT_W, BATT_H, 4, ic, 2.2),
                                ("rrect", x0 + BATT_W + 2, cy - 5, 4, 10, 1.5, ic)])]
    inset = 4.5
    pitch = (BATT_W - 2 * inset) / BATT_SEGMENTS
    pct = SAMPLE["battery"]
    xs, thick = x0 + inset + 0.7, BATT_H - 2 * inset
    lit_end = f"{f(xs)} + ceil([BATTERY_PERCENT] / 10) * {f(pitch)}"
    lit_preview = xs + math.ceil(pct / 10) * pitch

    def segs(name, col, end_expr, **kw):
        return Draw(name, [("dash_line", xs, cy, xs + BATT_SEGMENTS * pitch, col, thick, pitch - 1.4, 1.4,
                            end_expr, lit_preview)], **kw)

    if not amb:
        parts.append(segs(f"{p}_dim", GLOW, None, alpha=50))   # unlit segments
        tiers = [("red", BATTERY_RED, "[BATTERY_PERCENT] <= 20", pct <= 20),
                 ("orange", BATTERY_ORANGE, "[BATTERY_PERCENT] > 20 && [BATTERY_PERCENT] <= 40", 20 < pct <= 40),
                 ("saber", GLOW, "[BATTERY_PERCENT] > 40", pct > 40)]
        parts += [show_if(f"{p}_{t}", [segs(f"{p}_{t}_d", col, lit_end)], expr, on) for t, col, expr, on in tiers]
    else:
        parts.append(segs(f"{p}_lit", GLOW, lit_end))
    bolt = (icon_shapes(BOLT_ICON, cx, cy, NAVY_EDGE, 2.4, 7.5)
            + icon_shapes(BOLT_ICON, cx, cy, YELLOW if not amb else GLOW, 2.4, 3.6))
    parts.append(show_if(f"{p}_bolt", [Draw(f"{p}_bolt_draw", bolt)],
                         "[BATTERY_CHARGING_STATUS]", SAMPLE["charging"]))
    return parts


def slot_weather(p, cx, cy, amb):
    """Icon + current temperature on one line, today's low/high below (date-sized)."""
    ic, tc = colors(amb)
    icons = weather_icons()
    ix, iy = cx - 23, cy - 13
    ok = [show_if(f"{p}_{name}", [Draw(f"{p}_{name}_draw", icon_shapes(icons[name], ix, iy, ic, 1.5, 2.6))],
                  rule, name == SAMPLE["weather"])
          for name, rule in WEATHER_RULES.items()]
    tbox = (cx - 3, iy - TEXT_BOX_H / 2, 70, TEXT_BOX_H)
    ok.append(Text(f"{p}_temp", tbox, "START", SYSTEM, 29, ic, "%d°", ["[WEATHER.TEMPERATURE]"], SAMPLE["temp"]))
    ok.append(text(f"{p}_lowhigh", cx, cy + 16, 23, tc, "%d°/%d°",
                   ["[WEATHER.DAYS.0.TEMPERATURE_LOW]", "[WEATHER.DAYS.0.TEMPERATURE_HIGH]"], SAMPLE["low_high"], w=140))
    return [show_if(f"{p}_ok", ok, "[WEATHER.IS_AVAILABLE]", True),
            show_if(f"{p}_missing", [Text(f"{p}_none", tbox, "START", SYSTEM, 29, ic, "--°")],
                    "![WEATHER.IS_AVAILABLE]", False)]


RAIN_SIZE, RAIN_DIGIT_W, RAIN_PCT_W = 31, 19.0, 26.0


def slot_rain(p, cx, cy, amb):
    """Chance of rain: a large drop and percentage inside a ring of 100 segments (no ring in always-on)."""
    ic, tc = colors(amb)
    parts = [Draw(f"{p}_drop", drop_shapes(cx, cy - 17, ic, 3.0))]
    pct = SAMPLE["rain"]
    for digits, expr in ((1, "[WEATHER.CHANCE_OF_PRECIPITATION] < 10"),
                         (2, "[WEATHER.CHANCE_OF_PRECIPITATION] >= 10 && [WEATHER.CHANCE_OF_PRECIPITATION] < 100"),
                         (3, "[WEATHER.CHANCE_OF_PRECIPITATION] >= 100")):
        w = digits * RAIN_DIGIT_W
        nx = cx - (w + RAIN_PCT_W) / 2
        ty = cy + 17
        parts.append(show_if(f"{p}_v{digits}", [
            Text(f"{p}_v{digits}_value", (nx, ty - TEXT_BOX_H / 2, w + 10, TEXT_BOX_H), "START", SYSTEM, RAIN_SIZE,
                 tc, "%d", ["[WEATHER.CHANCE_OF_PRECIPITATION]"], str(pct)),
            Text(f"{p}_v{digits}_pct", (nx + w, ty - TEXT_BOX_H / 2, 30, TEXT_BOX_H), "START", SYSTEM, RAIN_SIZE,
                 tc, "%")],
            expr, len(str(pct)) == digits))
    if not amb:
        parts.insert(0, Draw(f"{p}_ring_dim", [("dash_arc", cx, cy, RAIN_R, GLOW, RAIN_W, RAIN_SEGMENTS, None, 100)],
                             alpha=55))
        parts.insert(1, Draw(f"{p}_ring", [("dash_arc", cx, cy, RAIN_R, GLOW, RAIN_W, RAIN_SEGMENTS,
                                            "[WEATHER.CHANCE_OF_PRECIPITATION]", SAMPLE["rain"])]))
    return [show_if(f"{p}_ok", parts, "[WEATHER.IS_AVAILABLE]", True),
            show_if(f"{p}_missing", [text(f"{p}_none", cx, cy, RAIN_SIZE, tc, "--%")], "![WEATHER.IS_AVAILABLE]", False)]


def drop_shapes(x, y, color, k=1.15):
    """Water drop: round bottom tapering to a point on top (a fan of thin lines fills the taper)."""
    r = 2.7 * k
    cy = y + 1.6 * k
    tip = (x, y - 4.8 * k)
    fan = [("line", *tip, *polar(a, r * 0.9, x, cy), color, 1.0 * k, "ROUND") for a in range(-75, 76, 15)]
    return [("ellipse", x, cy, r, color)] + fan


SLOT_BUILDERS = {"steps": slot_steps, "heart": slot_heart, "weather": slot_weather, "rain": slot_rain, "time": slot_time,
                 "battery": slot_battery, "date": slot_date}


def slot_content(sid, kind, cx, cy, amb=False):
    p = f"{sid[5:]}_{kind}{'_a' if amb else ''}"
    if kind == "none":
        return Group(p, [])
    return Group(p, SLOT_BUILDERS[kind](p, cx, cy, amb))


def slot_choice(sid, center, amb=False):
    choice = Choice(sid, [(kind, slot_content(sid, kind, *center, amb)) for kind, _ in SLOT_KINDS])
    return choice if amb else normal_only(f"{sid}_normal", [choice])


def aod_slots():
    """Always-on: which slots stay. "bottom" has its own content choice (aod_bottom); "all" mirrors the
    main screen's four slots in their always-on look."""
    bottom = Choice("aod_bottom", [(kind, slot_content("slot_aodb", kind, *AOD_BOTTOM_CENTER, True))
                                   for kind, _ in SLOT_KINDS])
    options = []
    for oid, _, shown in AOD_OPTIONS:
        if oid == "bottom":
            content = [bottom]
        else:
            content = [slot_choice(sid, c, True) for sid, _, c, _ in SLOTS if sid in shown]
        options.append((oid, Group(f"aod_{oid}", content)))
    return Choice("aod_slots", options)


# ---------------------------------------------------------------- hands

# Saber hands point to 12 o'clock. hilt=(r_start, r_end, width), blade=(r_start, r_end)
SABER_HANDS = [
    dict(name="hour", expr="([HOUR_0_11] + [MINUTE] / 60) * 30", hilt=(9, 41, 11), blade=(41, 128),
         glow=[(23, 45, 5), (13, 110, 2)], solid=8, core=3.4, amb_w=4),
    dict(name="minute", expr="([MINUTE] + [SECOND] / 60) * 6", hilt=(9, 41, 10), blade=(41, 190),
         glow=[(20, 45, 5), (12, 110, 2)], solid=6.8, core=2.9, amb_w=3),
]


def blade_rect(h, w, ext, color):
    b0, b1 = h["blade"]
    top = C - b1 - ext
    return ("rrect", C - w / 2, top, w, C - b0 + 2 - top, w / 2, color)


def saber_hand(h):
    n = h["name"]
    glow = [Draw(f"{n}_glow{i}", [blade_rect(h, w, ext, GLOW)], alpha=a) for i, (w, a, ext) in enumerate(h["glow"])]
    normal = [baked_picture(f"{n}_glow", glow)]
    b0, b1 = h["blade"]
    cw = h["core"]
    body = [blade_rect(h, h["solid"], 0, BLADE), ("rrect", C - cw / 2, C - b1 + 1, cw, b1 - b0 - 1, cw / 2, CORE)]
    r0, r1, w = h["hilt"]
    x = C - w / 2
    hilt = [("rrect", x, C - r1, w, r1 - r0, 1, SILVER),
            ("rrect", x - 0.5, C - r1, w + 1, 4, 1, SHROUD),
            ("rrect", x, C - r0 - 2.5, w, 2.5, 1, SHROUD)]
    hilt += [("rect", x, C - (r0 + 6 + k * 5.5) - 2.4, w, 2.4, GRIP) for k in range(3)]
    normal.append(Draw(f"{n}_body", body + hilt))
    aw = h["amb_w"]                      # always-on: a thin line in the saber color, no hilt
    ambient = [Draw(f"{n}_amb_line", [("line", C, C - 7, C, C - b1, GLOW, aw, "ROUND")])]
    return Group(n, [normal_only(f"{n}_normal", normal), ambient_only(f"{n}_ambient", ambient)],
                 angle_expr=h["expr"], preview_angle=PREVIEW_ANGLES[n])


def cap():
    return Group("cap", [
        normal_only("cap_normal", [Draw("cap_n", [("ellipse", C, C, 9, CAP), ("ring", C, C, 8, SILVER, 2)])]),
        ambient_only("cap_ambient", [Draw("cap_a", [("ring", C, C, 5.5, GLOW, 1.8)])]),
    ])


def second_hand():
    return Group("second", [Draw("second_draw", [
        ("line", C, C, C, C - SECOND_LEN, YELLOW, SECOND_W, "BUTT"),
        ("ellipse", C, C, SECOND_HUB, YELLOW)])],
        ambient=0, angle_expr="[SECOND] * 6", preview_angle=PREVIEW_ANGLES["second"])


def far_stars():
    """A few faint distant stars that stay put while the near ones fly by."""
    return [s[:4] + (with_alpha_hex("#" + s[4][3:], int(s[4][1:3], 16) * 2 // 5),) for s in stars()[:60]]


def background():
    """Sky and faint distant stars: one static image."""
    return baked_picture("background", [sky_bg(), Group("stars_g", [Draw("stars", far_stars())])],
                         white=False, ambient=0)


def dial_ticks():
    return baked_picture("ticks", [ticks_normal()], white=False, ambient=0)


def scene():
    return [
        background(),
        animated_sky(),
        dial_ticks(),
        normal_only("numbers", [baked_picture("numbers", numbers())]),
        ambient_only("dial_ambient", [ticks_ambient()]),
        notification_ring(),
        *[slot_choice(sid, c) for sid, _, c, _ in SLOTS],
        ambient_only("aod", [aod_slots()]),
        *[saber_hand(h) for h in SABER_HANDS],
        cap(),
        second_hand(),
    ]


# ---------------------------------------------------------------- colors

MODE = {"xml": True}
PALETTE = {}   # token -> "#RRGGBB" for the saber rendered in previews


def set_palette(saber):
    PALETTE.update({BLADE: saber[2], GLOW: saber[3], CORE: saber[4], TXT: lighten(saber[3])})


def resolve(c):
    """Preview: turns a color or token into #AARRGGBB."""
    if c.startswith("["):
        c = PALETTE[c]
    return c if len(c) == 9 else "#FF" + c[1:]


def color_attr(c):
    if c.startswith("["):
        return f"[CONFIGURATION.saber.{TOKEN_SLOT[c]}]"
    return c if len(c) == 9 else "#FF" + c[1:]


def saber_colors(saber):
    _, _, blade, glow, core = saber
    return " ".join("#FF" + c[1:] for c in (blade, glow, core, lighten(glow)))


# ---------------------------------------------------------------- WFF XML backend

def f(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def xml_shape(s):
    k = s[0]
    if k == "rect":
        _, x, y, w, h, col = s
        return f'<Rectangle x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}"><Fill color="{color_attr(col)}"/></Rectangle>'
    if k == "rrect":
        _, x, y, w, h, r, col = s
        return (f'<RoundRectangle x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" cornerRadiusX="{f(r)}" '
                f'cornerRadiusY="{f(r)}"><Fill color="{color_attr(col)}"/></RoundRectangle>')
    if k == "rrect_stroke":
        _, x, y, w, h, r, col, sw = s
        return (f'<RoundRectangle x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" cornerRadiusX="{f(r)}" '
                f'cornerRadiusY="{f(r)}"><Stroke color="{color_attr(col)}" thickness="{f(sw)}"/></RoundRectangle>')
    if k == "ellipse":
        _, cx, cy, r, col = s
        return (f'<Ellipse x="{f(cx - r)}" y="{f(cy - r)}" width="{f(2 * r)}" height="{f(2 * r)}">'
                f'<Fill color="{color_attr(col)}"/></Ellipse>')
    if k == "oval":
        _, cx, cy, rx, ry, col = s
        return (f'<Ellipse x="{f(cx - rx)}" y="{f(cy - ry)}" width="{f(2 * rx)}" height="{f(2 * ry)}">'
                f'<Fill color="{color_attr(col)}"/></Ellipse>')
    if k == "ring":
        _, cx, cy, r, col, sw = s
        return (f'<Ellipse x="{f(cx - r)}" y="{f(cy - r)}" width="{f(2 * r)}" height="{f(2 * r)}">'
                f'<Stroke color="{color_attr(col)}" thickness="{f(sw)}"/></Ellipse>')
    if k == "line":
        _, x1, y1, x2, y2, col, sw, cap_ = s
        return (f'<Line startX="{f(x1)}" startY="{f(y1)}" endX="{f(x2)}" endY="{f(y2)}">'
                f'<Stroke color="{color_attr(col)}" thickness="{f(sw)}" cap="{cap_}"/></Line>')
    if k == "arc":
        _, cx, cy, r, a0, a1, col, sw = s
        return (f'<Arc centerX="{f(cx)}" centerY="{f(cy)}" width="{f(2 * r)}" height="{f(2 * r)}" '
                f'startAngle="{f(a0)}" endAngle="{f(a1)}"><Stroke color="{color_attr(col)}" thickness="{f(sw)}" cap="ROUND"/></Arc>')
    if k == "dash_arc":
        _, cx, cy, r, col, sw, n, end_expr, _pct = s
        pitch = 2 * math.pi * r / n
        dash = f"{f(pitch * 0.62)} {f(pitch * 0.38)}"
        end = "0" if end_expr else "360"
        tr = f'<Transform target="endAngle" value="{escape(end_expr)} * 3.6"/>' if end_expr else ""
        return (f'<Arc centerX="{f(cx)}" centerY="{f(cy)}" width="{f(2 * r)}" height="{f(2 * r)}" '
                f'startAngle="0" endAngle="{end}">{tr}<Stroke color="{color_attr(col)}" thickness="{f(sw)}" '
                f'cap="BUTT" dashIntervals="{dash}"/></Arc>')
    if k == "dash_line":
        _, x1, y, x2, col, sw, dash, gap, end_expr, _prev = s
        tr = f'<Transform target="endX" value="{escape(end_expr)}"/>' if end_expr else ""
        return (f'<Line startX="{f(x1)}" startY="{f(y)}" endX="{f(x1 if end_expr else x2)}" endY="{f(y)}">{tr}'
                f'<Stroke color="{color_attr(col)}" thickness="{f(sw)}" cap="BUTT" dashIntervals="{f(dash)} {f(gap)}"/></Line>')
    if k == "radial_rect":
        _, x, y, w, h, cx, cy, r, c0, c1 = s
        return (f'<Rectangle x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}"><Fill color="{color_attr(c1)}">'
                f'<RadialGradient centerX="{f(cx)}" centerY="{f(cy)}" radius="{f(r)}" '
                f'colors="{color_attr(c0)} {color_attr(c1)}" positions="0 1"/></Fill></Rectangle>')
    raise ValueError(k)


def collapsible(node):
    """A group that only hides/shows one plain part: its transform can go on the part itself."""
    if not (isinstance(node, Group) and node.alpha_expr and len(node.children) == 1):
        return False
    if node.angle_expr or node.alpha != 255 or node.ambient is not None:
        return False
    ch = node.children[0]
    return isinstance(ch, Text) or (isinstance(ch, Draw) and ch.alpha == 255 and ch.ambient is None)


def xml_node(node, out, depth, extra=""):
    """extra: a Transform line carried over from a collapsed parent group."""
    ind = "  " * depth
    full = f'x="0" y="0" width="{W}" height="{W}"'
    if collapsible(node):
        xml_node(node.children[0], out, depth, f'<Transform target="alpha" value="{escape(node.alpha_expr)}"/>')
        return
    if isinstance(node, Group):
        alpha = f' alpha="{node.alpha}"' if node.alpha != 255 else ""
        pivot = ' pivotX="0.5" pivotY="0.5"' if node.angle_expr or node.scale_expr else ""
        bounds = full
        if node.box:
            bx, by, bw, bh = node.box
            bounds = f'x="{f(bx)}" y="{f(by)}" width="{f(bw)}" height="{f(bh)}"'
        out.append(f'{ind}<Group name="{node.name}" {bounds}{pivot}{alpha}>')
        if node.angle_expr:
            out.append(f'{ind}  <Transform target="angle" value="{escape(node.angle_expr)}"/>')
        if node.scale_expr:
            for axis in ("scaleX", "scaleY"):
                out.append(f'{ind}  <Transform target="{axis}" value="{escape(node.scale_expr)}"/>')
        for axis, expr in (("x", node.x_expr), ("y", node.y_expr)):
            if expr:
                out.append(f'{ind}  <Transform target="{axis}" value="{escape(expr)}"/>')
        if node.alpha_expr:
            out.append(f'{ind}  <Transform target="alpha" value="{escape(node.alpha_expr)}"/>')
        if node.ambient is not None and node.ambient != node.alpha:
            out.append(f'{ind}  <Variant mode="AMBIENT" target="alpha" value="{node.ambient}"/>')
        for ch in node.children:
            xml_node(ch, out, depth + 1)
        out.append(f'{ind}</Group>')
    elif isinstance(node, Draw):
        alpha = f' alpha="{node.alpha}"' if node.alpha != 255 else ""
        out.append(f'{ind}<PartDraw name="{node.name}" {full}{alpha}>')
        if extra:
            out.append(f'{ind}  {extra}')
        if node.ambient is not None and node.ambient != node.alpha:
            out.append(f'{ind}  <Variant mode="AMBIENT" target="alpha" value="{node.ambient}"/>')
        for s in node.shapes:
            out.append(f'{ind}  {xml_shape(s)}')
        out.append(f'{ind}</PartDraw>')
    elif isinstance(node, Picture):
        x, y, w, h = node.box
        alpha = f' alpha="{node.alpha}"' if node.alpha != 255 else ""
        tint = f' tintColor="{color_attr(node.tint)}"' if node.tint else ""
        out.append(f'{ind}<PartImage name="{node.name}" x="{round(x)}" y="{round(y)}" width="{round(w)}" '
                   f'height="{round(h)}"{alpha}{tint}>')
        if node.ambient is not None and node.ambient != node.alpha:
            out.append(f'{ind}  <Variant mode="AMBIENT" target="alpha" value="{node.ambient}"/>')
        out.append(f'{ind}  <Image resource="{node.resource}"/>')
        out.append(f'{ind}</PartImage>')
    elif isinstance(node, Choice):
        out.append(f'{ind}<ListConfiguration id="{node.config}">')
        for oid, ch in node.options:
            out.append(f'{ind}  <ListOption id="{oid}">')
            xml_node(ch, out, depth + 2)
            out.append(f'{ind}  </ListOption>')
        out.append(f'{ind}</ListConfiguration>')
    elif isinstance(node, Text):
        x, y, w, h = node.box
        weight = f' weight="{node.weight}"' if node.weight else ""
        font = f'<Font family="{node.family}" size="{f(node.size)}" color="{color_attr(node.color)}"{weight}>'
        if node.params:
            body = (f'<Template>{escape(node.text)}'
                    + "".join(f'<Parameter expression="{escape(p)}"/>' for p in node.params) + "</Template>")
        else:
            body = escape(node.text)
        if node.upper:
            body = f"<Upper>{body}</Upper>"
        out.append(f'{ind}<PartText name="{node.name}" x="{round(x)}" y="{round(y)}" width="{round(w)}" height="{round(h)}">')
        if extra:
            out.append(f'{ind}  {extra}')
        out.append(f'{ind}  <Text align="{node.align}">{font}{body}</Font></Text>')
        out.append(f'{ind}</PartText>')


def build_xml():
    out = ['<?xml version="1.0" encoding="utf-8"?>',
           f'<WatchFace width="{W}" height="{W}">',
           '  <Metadata key="CLOCK_TYPE" value="ANALOG"/>',
           '  <Metadata key="PREVIEW_TIME" value="10:08:32"/>',
           '  <UserConfigurations>',
           f'    <ColorConfiguration id="saber" displayName="@string/saber_label" defaultValue="{DEFAULT_SABER}">']
    for saber in SABERS:
        out.append(f'      <ColorOption id="{saber[0]}" displayName="@string/saber_{saber[0]}" icon="icon_saber_{saber[0]}" '
                   f'colors="{saber_colors(saber)}"/>')
    out.append('    </ColorConfiguration>')
    out.append(f'    <ListConfiguration id="aod_slots" displayName="@string/aod_label" defaultValue="{DEFAULT_AOD}">')
    for oid, _, _ in AOD_OPTIONS:
        out.append(f'      <ListOption id="{oid}" displayName="@string/aod_{oid}" icon="icon_aod_{oid}"/>')
    out.append('    </ListConfiguration>')
    out.append(f'    <ListConfiguration id="aod_bottom" displayName="@string/aod_bottom_label" '
               f'defaultValue="{DEFAULT_AOD_BOTTOM}">')
    for kind, _ in SLOT_KINDS:
        out.append(f'      <ListOption id="{kind}" displayName="@string/kind_{kind}" icon="icon_kind_{kind}"/>')
    out.append('    </ListConfiguration>')
    for sid, _, _, default in SLOTS:
        out.append(f'    <ListConfiguration id="{sid}" displayName="@string/{sid}_label" defaultValue="{default}">')
        for kind, _ in SLOT_KINDS:
            out.append(f'      <ListOption id="{kind}" displayName="@string/kind_{kind}" icon="icon_kind_{kind}"/>')
        out.append('    </ListConfiguration>')
    out += ['  </UserConfigurations>', '  <Scene backgroundColor="#FF000000">']
    MODE["xml"] = True
    for node in scene():
        xml_node(node, out, 2)
    out += ['  </Scene>', '</WatchFace>']
    return "\n".join(out) + "\n"


# Labels are (English, Czech): English is the default (res/values), Czech is picked by the watch language.
LANGS = {"values": 0, "values-cs": 1}
UI_STRINGS = {"saber_label": ("Saber color", "Barva meče"), "aod_label": ("Always-On data", "Always-On údaje"),
              "aod_bottom_label": ("Always-On bottom", "Always-On dole")}


def build_strings(lang):
    names = dict(UI_STRINGS)
    names.update({f"saber_{sid}": label for sid, label, *_ in SABERS})
    names.update({f"{sid}_label": label for sid, label, _, _ in SLOTS})
    names.update({f"kind_{kind}": label for kind, label in SLOT_KINDS})
    names.update({f"aod_{oid}": label for oid, label, _ in AOD_OPTIONS})
    items = ['<?xml version="1.0" encoding="utf-8"?>', "<resources>"]
    if lang == 0:
        items.append('  <string name="app_name" translatable="false">NightSabre</string>')
    items += [f'  <string name="{name}">{escape(label[lang])}</string>' for name, label in names.items()]
    items.append("</resources>")
    return "\n".join(items) + "\n"


# ---------------------------------------------------------------- Pillow preview backend

SS = 4  # supersampling
N = W * SS


def rgba(c):
    c = resolve(c)
    return tuple(int(c[i:i + 2], 16) for i in (3, 5, 7)) + (int(c[1:3], 16),)


def radial(cx, cy, radius, c0, c1, box=None):
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float32)
    t = np.clip(np.hypot(xx - cx, yy - cy) / radius, 0, 1)[..., None]
    col = np.array(c0, np.float32) * (1 - t) + np.array(c1, np.float32) * t
    img = Image.fromarray(col.astype(np.uint8), "RGBA")
    if box:
        mask = Image.new("L", (N, N))
        ImageDraw.Draw(mask).ellipse(box, fill=255)
        img.putalpha(Image.fromarray((np.asarray(img.getchannel("A"), np.float32)
                                      * np.asarray(mask, np.float32) / 255).astype(np.uint8)))
    return img


def round_dot(d, x, y, w, fill):
    d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=fill)


def draw_shape(layer, s):
    d = ImageDraw.Draw(layer)
    k = s[0]
    S = SS
    if k == "rect":
        _, x, y, w, h, col = s
        d.rectangle([x * S, y * S, (x + w) * S, (y + h) * S], fill=rgba(col))
    elif k == "rrect":
        _, x, y, w, h, r, col = s
        d.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], radius=r * S, fill=rgba(col))
    elif k == "rrect_stroke":
        _, x, y, w, h, r, col, sw = s
        e = sw / 2
        d.rounded_rectangle([(x - e) * S, (y - e) * S, (x + w + e) * S, (y + h + e) * S], radius=(r + e) * S,
                            outline=rgba(col), width=round(sw * S))
    elif k == "ellipse":
        _, cx, cy, r, col = s
        d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], fill=rgba(col))
    elif k == "oval":
        _, cx, cy, rx, ry, col = s
        d.ellipse([(cx - rx) * S, (cy - ry) * S, (cx + rx) * S, (cy + ry) * S], fill=rgba(col))
    elif k == "ring":
        _, cx, cy, r, col, sw = s
        e = r + sw / 2
        d.ellipse([(cx - e) * S, (cy - e) * S, (cx + e) * S, (cy + e) * S], outline=rgba(col),
                  width=max(1, round(sw * S)))
    elif k == "line":
        _, x1, y1, x2, y2, col, sw, cap_ = s
        fill = rgba(col)
        w = max(1, round(sw * S))
        d.line([x1 * S, y1 * S, x2 * S, y2 * S], fill=fill, width=w)
        if cap_ == "ROUND":
            round_dot(d, x1 * S, y1 * S, w, fill)
            round_dot(d, x2 * S, y2 * S, w, fill)
    elif k == "arc":
        _, cx, cy, r, a0, a1, col, sw = s
        fill = rgba(col)
        w = max(1, round(sw * S))
        e = r + sw / 2
        d.arc([(cx - e) * S, (cy - e) * S, (cx + e) * S, (cy + e) * S], a0 - 90, a1 - 90, fill=fill, width=w)
        for a in (a0, a1):
            px, py = polar(a, r, cx, cy)
            round_dot(d, px * S, py * S, w, fill)
    elif k == "dash_arc":
        _, cx, cy, r, col, sw, n, _expr, pct = s
        fill = rgba(col)
        e = r + sw / 2
        step = 360 / n
        for i in range(round(n * pct / 100)):
            a0 = i * step
            d.arc([(cx - e) * S, (cy - e) * S, (cx + e) * S, (cy + e) * S], a0 - 90, a0 + step * 0.62 - 90,
                  fill=fill, width=round(sw * S))
    elif k == "dash_line":
        _, x1, y, x2, col, sw, dash, gap, end_expr, prev = s
        end = prev if end_expr else x2
        x = x1
        while x < end - 0.01:
            d.rectangle([x * S, (y - sw / 2) * S, min(x + dash, end) * S, (y + sw / 2) * S], fill=rgba(col))
            x += dash + gap
    elif k == "radial_rect":
        _, x, y, w, h, cx, cy, r, c0, c1 = s
        layer.alpha_composite(radial(cx * S, cy * S, r * S, rgba(c0), rgba(c1)))
    else:
        raise ValueError(k)


def scale_alpha(img, alpha):
    if alpha < 255:
        a = img.getchannel("A").point(lambda v: v * alpha // 255)
        img.putalpha(a)
    return img


def node_alpha(node, ambient):
    if isinstance(node, (Text, Choice)):
        return 255
    a = node.alpha
    if getattr(node, "preview_alpha", None) is not None:
        a = node.preview_alpha
    if ambient and node.ambient is not None:
        a = node.ambient
    return a


def tinted(img, color):
    r, g, b, _ = rgba(color)
    out = Image.new("RGBA", img.size, (r, g, b, 0))
    out.putalpha(img.getchannel("A"))
    return out


def render_node(node, ambient):
    """Returns an RGBA layer or None when invisible."""
    alpha = node_alpha(node, ambient)
    if alpha == 0:
        return None
    if isinstance(node, Choice):
        chosen = dict(node.options)[CONFIG[node.config]]
        return render_node(chosen, ambient)
    layer = Image.new("RGBA", (N, N))
    if isinstance(node, Group) and node.box:
        # Children are pictures placed relative to the box; scale and rotate around its center.
        bx, by, bw, bh = node.box
        sub = Image.new("RGBA", (round(bw * SS), round(bh * SS)))
        for ch in node.children:
            x, y, w, h = ch.box
            im = ch.image.resize((round(w * SS), round(h * SS)), Image.LANCZOS)
            if ch.tint:
                im = tinted(im, ch.tint)
            sub.alpha_composite(scale_alpha(im, ch.alpha), (round(x * SS), round(y * SS)))
        if node.scale_expr:
            sub = sub.resize((max(1, round(sub.width * node.preview_scale)),
                              max(1, round(sub.height * node.preview_scale))), Image.LANCZOS)
        if node.angle_expr:
            sub = sub.rotate(-node.preview_angle, resample=Image.BICUBIC)
        cx, cy = (bx + bw / 2 + node.preview_dx) * SS, (by + bh / 2 + node.preview_dy) * SS
        layer.paste(sub, (round(cx - sub.width / 2), round(cy - sub.height / 2)), sub)
    elif isinstance(node, Group):
        for ch in node.children:
            sub = render_node(ch, ambient)
            if sub is not None:
                layer.alpha_composite(sub)
        if node.angle_expr:
            layer = layer.rotate(-node.preview_angle, resample=Image.BICUBIC, center=(C * SS, C * SS))
    elif isinstance(node, Draw):
        for s in node.shapes:
            draw_shape(layer, s)
    elif isinstance(node, Picture):
        x, y, w, h = node.box
        im = node.image.resize((round(w * SS), round(h * SS)), Image.LANCZOS)
        if node.tint:
            im = tinted(im, node.tint)
        layer.alpha_composite(im, (round(x * SS), round(y * SS)))
    elif isinstance(node, Text):
        x, y, w, h = node.box
        fnt = font(node.family, node.size * SS, node.weight)
        txt = node.preview if node.preview is not None else node.text
        d = ImageDraw.Draw(layer)
        if node.align == "CENTER":
            d.text(((x + w / 2) * SS, (y + h / 2) * SS), txt, font=fnt, fill=rgba(node.color), anchor="mm")
        elif node.align == "END":
            d.text(((x + w) * SS, (y + h / 2) * SS), txt, font=fnt, fill=rgba(node.color), anchor="rm")
        else:
            d.text((x * SS, (y + h / 2) * SS), txt, font=fnt, fill=rgba(node.color), anchor="lm")
    return scale_alpha(layer, alpha)


def saber_by_id(sid):
    return next(sb for sb in SABERS if sb[0] == sid)


def circle_crop(img):
    w = img.width
    mask = Image.new("L", (w * 4, w * 4))
    ImageDraw.Draw(mask).ellipse([0, 0, w * 4 - 1, w * 4 - 1], fill=255)
    out = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask.resize((w, w), Image.LANCZOS))
    return out


def render(ambient=False, nodes=None):
    MODE["xml"] = False
    set_palette(saber_by_id(CONFIG["saber"]))
    img = Image.new("RGBA", (N, N), (0, 0, 0, 255))
    for node in nodes if nodes is not None else scene():
        layer = render_node(node, ambient)
        if layer is not None:
            img.alpha_composite(layer)
    return circle_crop(img.resize((W, W), Image.LANCZOS))


# ---------------------------------------------------------------- editor icons

ICON = 96


def disc(size, ring=None, k=4):
    s = size * k
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse([0, 0, s - 1, s - 1], fill=(8, 14, 34, 255),
                                outline=ring, width=3 * k if ring else 0)
    return img


def finish_icon(img, size=ICON):
    return circle_crop(img).resize((size, size), Image.LANCZOS)


def saber_icon(saber):
    """A saber blade on a dark disc."""
    k = 4
    img = disc(ICON, rgba_hex(saber[3]), k)
    s = ICON * k
    layer = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(layer)
    a, b = (s * 0.27, s * 0.73), (s * 0.73, s * 0.27)
    glow, blade, core = rgba_hex(saber[3]), rgba_hex(saber[2]), rgba_hex(saber[4])
    d.line([a, b], fill=glow[:3] + (90,), width=round(s * 0.16))
    d.line([a, b], fill=blade, width=round(s * 0.08))
    d.line([a, b], fill=core, width=round(s * 0.03))
    d.line([(s * 0.2, s * 0.8), a], fill=rgba_hex(SILVER), width=round(s * 0.08))
    img.alpha_composite(layer)
    return finish_icon(img)


def none_icon():
    k = 4
    s = ICON * k
    img = disc(ICON, rgba_hex(SHROUD), k)
    ImageDraw.Draw(img).line([(s * 0.3, s * 0.7), (s * 0.7, s * 0.3)], fill=rgba_hex(SHROUD), width=4 * k)
    return finish_icon(img)


def kind_icon(kind):
    """Slot option icon: the slot content rendered on a dark disc."""
    if kind == "none":
        return none_icon()
    cx = cy = C
    layer = render(nodes=[slot_content("slot_icon", kind, cx, cy)])
    r = 58
    crop = layer.crop((round(cx - r), round(cy - r), round(cx + r), round(cy + r))).resize((ICON * 4, ICON * 4), Image.LANCZOS)
    img = disc(ICON, rgba_hex(SHROUD))
    img.alpha_composite(crop)
    return finish_icon(img)


def aod_icon(shown):
    """Always-on option icon: a black dial with the slots that stay visible lit."""
    k = 4
    s = ICON * k
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, s - 1, s - 1], fill=(0, 0, 0, 255), outline=rgba_hex(SHROUD), width=3 * k)
    for sid, (x, y) in [(sid, c) for sid, _, c, _ in SLOTS] + [("aod_bottom", AOD_BOTTOM_CENTER)]:
        px, py, r = x / W * s, y / W * s, s * 0.09
        on = sid in shown
        d.ellipse([px - r, py - r, px + r, py + r], fill=rgba_hex(TEXT) if on else None,
                  outline=rgba_hex(TEXT if on else SHROUD), width=2 * k)
    d.line([(s / 2, s / 2), (s / 2, s * 0.3)], fill=rgba_hex(SHROUD), width=2 * k)
    d.line([(s / 2, s / 2), (s * 0.68, s / 2)], fill=rgba_hex(SHROUD), width=2 * k)
    return finish_icon(img)


def rgba_hex(hex_rgb):
    return tuple(int(hex_rgb[i:i + 2], 16) for i in (1, 3, 5)) + (255,)


def contact_sheet(images, labels, cols=4):
    pad, lab = 24, 34
    rows = math.ceil(len(images) / cols)
    sheet = Image.new("RGBA", (cols * (W + pad) + pad, rows * (W + pad + lab) + pad), (24, 26, 30, 255))
    d = ImageDraw.Draw(sheet)
    label_font = font(SYSTEM, 22)
    for i, (im, label) in enumerate(zip(images, labels)):
        x = pad + (i % cols) * (W + pad)
        y = pad + (i // cols) * (W + pad + lab)
        sheet.alpha_composite(im, (x, y))
        d.text((x + W / 2, y + W + 18), label, fill=(230, 230, 230, 255), anchor="mm", font=label_font)
    return sheet


def main():
    (RES / "raw" / "watchface.xml").write_text(build_xml(), encoding="utf-8")
    for folder, lang in LANGS.items():
        (RES / folder).mkdir(exist_ok=True)
        (RES / folder / "strings.xml").write_text(build_strings(lang), encoding="utf-8")
    PREVIEWS.mkdir(exist_ok=True)
    for old in PREVIEWS.glob("preview_*.png"):
        old.unlink()
    drawables = RES / "drawable-nodpi"
    for old in drawables.glob("*.png"):     # everything here is generated
        old.unlink()

    for res, img, _ in BAKED.values():
        img.save(drawables / f"{res}.png", optimize=True)
    for saber in SABERS:
        saber_icon(saber).save(drawables / f"icon_saber_{saber[0]}.png")
    for kind, _ in SLOT_KINDS:
        kind_icon(kind).save(drawables / f"icon_kind_{kind}.png")
    for oid, _, shown in AOD_OPTIONS:
        aod_icon(shown).save(drawables / f"icon_aod_{oid}.png")

    imgs, labels = [], []
    for saber in SABERS:
        reset_config()
        CONFIG.update(saber=saber[0])
        im = render()
        im.save(PREVIEWS / f"preview_{saber[0]}.png")
        imgs.append(im)
        labels.append(saber[1][0])

    reset_config()
    SAMPLE["notifications"] = False
    render().save(drawables / "preview.png")
    SAMPLE["notifications"] = True

    # other slot contents, low battery while charging
    CONFIG.update(slot_1="time", slot_2="heart", slot_3="rain", slot_4="battery", saber="blue")
    SAMPLE.update(battery=35, charging=True)
    im = render()
    im.save(PREVIEWS / "preview_slots.png")
    imgs.append(im)
    labels.append("Time, heart rate, precipitation, charging")
    SAMPLE.update(battery=78, charging=False)

    for sid, aod in ((DEFAULT_SABER, "bottom"), ("dark", "all")):
        reset_config()
        CONFIG.update(saber=sid, aod_slots=aod, aod_bottom="time")
        amb = render(ambient=True)
        amb.save(PREVIEWS / f"preview_ambient_{sid}.png")
        imgs.append(amb)
        labels.append(f"Always-On, {dict((o, l[0]) for o, l, _ in AOD_OPTIONS)[aod].lower()} ({saber_by_id(sid)[1][0]})")
    reset_config()

    icons = [Image.open(drawables / f"icon_kind_{k}.png") for k, _ in SLOT_KINDS]
    icons += [Image.open(drawables / f"icon_saber_{s[0]}.png") for s in SABERS]
    icons += [Image.open(drawables / f"icon_aod_{o}.png") for o, _, _ in AOD_OPTIONS]
    per_row, cell = 8, 54
    for start in range(0, len(icons), per_row * 8):
        strip = Image.new("RGBA", (W, W), (24, 26, 30, 255))
        for i, ic in enumerate(icons[start:start + per_row * 8]):
            strip.alpha_composite(ic.resize((cell - 4, cell - 4), Image.LANCZOS),
                                  (9 + (i % per_row) * cell, 9 + (i // per_row) * cell))
        imgs.append(strip)
        labels.append("Editor icons")
    contact_sheet(imgs, labels, cols=4).save(PREVIEWS / "overview.png")
    print("ok")


if __name__ == "__main__":
    main()
