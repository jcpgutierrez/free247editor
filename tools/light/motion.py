"""Frame-by-frame motion graphics for the light engine. Pillow only.

Every graphic is an element with a start and an end on the cut timeline. For each video
frame the elements that are on screen draw themselves onto one transparent canvas, and
the canvas goes straight down a pipe into ffmpeg as raw RGBA. Nothing is written to disk
and no track is ever held in memory: at most a few frames exist at any moment.

Frames with no graphic send one shared blank buffer. Frames where every visible element
is holding still re-send the previous frame, so only moving frames are drawn.

Two tiers, from the astrology v2 edit:
  float  small and sharp, near the top: hook, tag, highlight, kinetic, type, and counter,
         progress or icon unless "hero": true
  hero   centred card over a blurred, dimmed background, for emphasis only: card, list,
         end, and any counter, progress or icon with "hero": true
"""
import math
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ------------------------------------------------------------------ easing
def clamp01(v):
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def ramp(t, start, dur):
    return 1.0 if dur <= 0 else clamp01((t - start) / dur)


def e_out(u):
    return 1 - (1 - clamp01(u)) ** 3


def e_in_out(u):
    u = clamp01(u)
    return u * u * (3 - 2 * u)


def e_back(u, s=1.70158):
    """Ease out with overshoot: goes about 10% past 1, then settles."""
    u = clamp01(u) - 1
    return 1 + (s + 1) * u ** 3 + s * u ** 2


# ------------------------------------------------------------------ colour and fonts
def rgb(c, a=255):
    if isinstance(c, (tuple, list)):
        return (c[0], c[1], c[2], int(a))
    h = str(c).lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(a))


def mix(a, b, u):
    """Blend colour a toward colour b by u (0..1)."""
    return tuple(int(a[i] + (b[i] - a[i]) * u) for i in range(3)) + (255,)


DISPLAY_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/Library/Fonts/Arial Black.ttf",
    "C:/Windows/Fonts/ariblk.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
BODY_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
# Wide coverage (peso sign, accents, arrows) for text the first choice cannot draw.
WIDE_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:/Windows/Fonts/seguisb.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


class Fonts:
    def __init__(self, display=None, body=None):
        self.lists = {"display": [p for p in [display] + DISPLAY_FONTS + WIDE_FONTS if p and os.path.exists(p)],
                      "body": [p for p in [body or display] + BODY_FONTS + WIDE_FONTS if p and os.path.exists(p)]}
        self.cache = {}
        self.notdef = {}

    def load(self, path, size):
        key = (path, size)
        if key not in self.cache:
            self.cache[key] = ImageFont.truetype(path, size)
        return self.cache[key]

    def covers(self, path, f, text):
        key = (path, f.size)
        if key not in self.notdef:
            self.notdef[key] = (f.getbbox("\uFFFE"), f.getlength("\uFFFE"))
        nd = self.notdef[key]
        for ch in set(text):
            if ord(ch) < 0x250 or ch.isspace():
                continue
            if (f.getbbox(ch), f.getlength(ch)) == nd:
                return False
        return True

    def get(self, kind, size, text=""):
        size = max(8, int(size))
        lst = self.lists[kind]
        for p in lst:
            f = self.load(p, size)
            if not text or self.covers(p, f, text):
                return f
        if lst:
            return self.load(lst[0], size)
        try:
            return ImageFont.load_default(size)
        except TypeError:  # Pillow < 10.1
            return ImageFont.load_default()


# ------------------------------------------------------------------ sprites
SS = 3  # supersampling for shapes: Pillow draws shapes without anti-aliasing


def shape(w, h, paint, k=SS):
    """Draw at k times the size, then shrink: smooth edges on circles and corners."""
    w, h = max(1, int(w)), max(1, int(h))
    big = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    paint(ImageDraw.Draw(big), k)
    return big.resize((w, h), Image.LANCZOS)


def round_box(w, h, r, fill, outline=None, width=0, k=2):
    return shape(w, h, lambda d, s: d.rounded_rectangle(
        [0, 0, w * s - 1, h * s - 1], radius=r * s, fill=fill, outline=outline, width=int(width * s)), k)


def text_img(text, f, fill, stroke=0, stroke_fill=None, tracking=0):
    asc, desc = f.getmetrics()
    pad = 4 + stroke
    if tracking:
        w = sum(f.getlength(ch) + tracking for ch in text) - tracking
    else:
        w = f.getlength(text)
    im = Image.new("RGBA", (int(math.ceil(w)) + pad * 2, asc + desc + pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if tracking:
        x = pad
        for ch in text:
            d.text((x, pad), ch, font=f, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
            x += f.getlength(ch) + tracking
    else:
        d.text((pad, pad), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def drop_shadow(im, blur, alpha=110, off=(0, 10)):
    pad = blur * 2 + max(abs(off[0]), abs(off[1]))
    out = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 255))
    sh.putalpha(im.getchannel("A").point([v * alpha // 255 for v in range(256)]))
    out.paste(sh, (pad + off[0], pad + off[1]))
    out = out.filter(ImageFilter.GaussianBlur(blur))
    out.alpha_composite(im, (pad, pad))
    return out, pad


_LUT = {}


def fade(im, a):
    k = int(a * 255 + 0.5)
    lut = _LUT.get(k)
    if lut is None:
        lut = _LUT[k] = [v * k // 255 for v in range(256)]
    out = im.copy()
    out.putalpha(im.getchannel("A").point(lut))
    return out


def put(dst, im, x, y, scale=1.0, alpha=1.0, anchor="mm", rot=0.0):
    """Composite im onto dst with its anchor point at (x, y), scaled, faded and turned."""
    if im is None or alpha <= 0.004 or scale <= 0.02:
        return
    if abs(scale - 1) > 0.004:
        im = im.resize((max(1, int(im.width * scale + 0.5)), max(1, int(im.height * scale + 0.5))), Image.BILINEAR)
    if abs(rot) > 0.2:
        im = im.rotate(rot, resample=Image.BICUBIC, expand=True)
    if alpha < 0.996:
        im = fade(im, alpha)
    ax = {"l": 0.0, "m": 0.5, "r": 1.0}[anchor[0]]
    ay = {"t": 0.0, "m": 0.5, "b": 1.0}[anchor[1]]
    x0, y0 = int(round(x - im.width * ax)), int(round(y - im.height * ay))
    sx, sy = max(0, -x0), max(0, -y0)
    ex, ey = min(im.width, dst.width - x0), min(im.height, dst.height - y0)
    if ex > sx and ey > sy:
        dst.alpha_composite(im, (x0 + sx, y0 + sy), (sx, sy, ex, ey))


def wrap(text, f, max_w):
    lines, cur = [], ""
    for word in str(text).split():
        t = (cur + " " + word).strip()
        if f.getlength(t) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


# ------------------------------------------------------------------ icons
def _poly(d, pts, k, fill):
    d.polygon([(x * k, y * k) for x, y in pts], fill=fill)


def _icon_paint(name, d, k, n, c):
    """Paint icon `name` in an n x n box (unscaled units), colour c."""
    m, w = n / 2, max(2, n * 0.12)
    L = lambda pts, wd=w: d.line([(x * k, y * k) for x, y in pts], fill=c, width=int(wd * k), joint="curve")
    E = lambda x0, y0, x1, y1, **kw: d.ellipse([x0 * k, y0 * k, x1 * k, y1 * k], **kw)
    if name == "check":
        L([(n * .18, n * .54), (n * .42, n * .76), (n * .84, n * .28)], n * .15)
    elif name in ("x", "cross", "no"):
        L([(n * .22, n * .22), (n * .78, n * .78)], n * .15)
        L([(n * .78, n * .22), (n * .22, n * .78)], n * .15)
    elif name == "star":
        pts = []
        for i in range(10):
            r = n * .48 if i % 2 == 0 else n * .2
            a = math.pi * i / 5 - math.pi / 2
            pts.append((m + r * math.cos(a), m * 1.06 + r * math.sin(a)))
        _poly(d, pts, k, c)
    elif name == "heart":
        E(n * .08, n * .14, n * .54, n * .58, fill=c)
        E(n * .46, n * .14, n * .92, n * .58, fill=c)
        _poly(d, [(n * .1, n * .44), (n * .9, n * .44), (m, n * .9)], k, c)
    elif name == "bolt":
        _poly(d, [(n * .58, n * .04), (n * .18, n * .56), (n * .46, n * .56), (n * .38, n * .96),
                  (n * .82, n * .40), (n * .54, n * .40)], k, c)
    elif name in ("arrow", "right", "up", "down", "left"):
        pts = [(n * .1, n * .4), (n * .52, n * .4), (n * .52, n * .16), (n * .92, m), (n * .52, n * .84),
               (n * .52, n * .6), (n * .1, n * .6)]
        ang = {"up": -90, "down": 90, "left": 180}.get(name, 0)
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        _poly(d, [(m + (x - m) * ca - (y - m) * sa, m + (x - m) * sa + (y - m) * ca) for x, y in pts], k, c)
    elif name == "play":
        _poly(d, [(n * .28, n * .14), (n * .88, m), (n * .28, n * .86)], k, c)
    elif name == "clock":
        E(n * .08, n * .08, n * .92, n * .92, outline=c, width=int(w * k))
        L([(m, n * .24), (m, m), (n * .7, n * .62)])
    elif name in ("alert", "warning"):
        d.polygon([(m * k, n * .06 * k), (n * .96 * k, n * .9 * k), (n * .04 * k, n * .9 * k)], fill=c)
        L([(m, n * .36), (m, n * .62)], n * .11)
        E(m - n * .065, n * .7, m + n * .065, n * .83, fill=(0, 0, 0, 0))
    elif name in ("bulb", "idea"):
        E(n * .2, n * .04, n * .8, n * .64, fill=c)
        d.rectangle([n * .34 * k, n * .56 * k, n * .66 * k, n * .78 * k], fill=c)
        d.rectangle([n * .38 * k, n * .82 * k, n * .62 * k, n * .92 * k], fill=c)
    elif name in ("chat", "comment"):
        d.rounded_rectangle([n * .06 * k, n * .1 * k, n * .94 * k, n * .7 * k], radius=n * .16 * k, fill=c)
        _poly(d, [(n * .22, n * .66), (n * .46, n * .66), (n * .2, n * .92)], k, c)
    elif name == "camera":
        d.rounded_rectangle([n * .04 * k, n * .26 * k, n * .96 * k, n * .86 * k], radius=n * .12 * k, fill=c)
        d.rectangle([n * .32 * k, n * .14 * k, n * .62 * k, n * .3 * k], fill=c)
        E(n * .3, n * .34, n * .7, n * .74, fill=(0, 0, 0, 0))
        E(n * .39, n * .43, n * .61, n * .65, fill=c)
    elif name in ("money", "coin"):
        E(n * .04, n * .04, n * .96, n * .96, outline=c, width=int(w * k))
        E(n * .24, n * .24, n * .76, n * .76, fill=c)
    elif name == "fire":
        pts = []
        for i in range(41):
            u = i / 40 * 2 * math.pi
            r = 0.36 + 0.06 * math.sin(3 * u)
            x, y = math.sin(u) * r, -math.cos(u) * r
            y = y * (1.0 + 0.65 * (y < 0) * (1 - abs(x) / 0.4))
            pts.append((m + x * n, n * .62 + y * n))
        _poly(d, pts, k, c)
    elif name == "plus":
        L([(m, n * .14), (m, n * .86)], n * .17)
        L([(n * .14, m), (n * .86, m)], n * .17)
    elif name in ("trend", "growth", "chart"):
        L([(n * .08, n * .82), (n * .36, n * .52), (n * .56, n * .66), (n * .88, n * .26)], n * .12)
        _poly(d, [(n * .66, n * .18), (n * .96, n * .14), (n * .92, n * .44)], k, c)
    elif name == "eye":
        d.chord([n * .04 * k, n * .2 * k, n * .96 * k, n * .8 * k], 0, 360, fill=c)
        E(n * .32, n * .32, n * .68, n * .68, fill=(0, 0, 0, 0))
        E(n * .41, n * .41, n * .59, n * .59, fill=c)
    elif name == "bell":
        d.chord([n * .16 * k, n * .1 * k, n * .84 * k, n * 1.1 * k], 180, 360, fill=c)
        d.rectangle([n * .16 * k, n * .58 * k, n * .84 * k, n * .76 * k], fill=c)
        E(n * .42, n * .78, n * .58, n * .94, fill=c)
    else:  # dot
        E(n * .2, n * .2, n * .8, n * .8, fill=c)


ICONS = ["check", "x", "star", "heart", "bolt", "arrow", "up", "down", "play", "clock", "alert", "bulb",
         "chat", "camera", "money", "fire", "plus", "trend", "eye", "bell"]
_ICON_CACHE = {}


def icon_img(name, size, color):
    key = (name, int(size), tuple(color))
    if key not in _ICON_CACHE:
        n = int(size)
        _ICON_CACHE[key] = shape(n, n, lambda d, k: _icon_paint(name, d, k, n, tuple(color)), 4)
    return _ICON_CACHE[key]


def badge(size, fill, icon=None, icon_color=None, ring=None):
    n = int(size)

    def paint(d, k):
        d.ellipse([0, 0, n * k - 1, n * k - 1], fill=fill)
        if ring:
            d.ellipse([0, 0, n * k - 1, n * k - 1], outline=ring, width=int(n * .05 * k))
    im = shape(n, n, paint, 3)
    if icon:
        ic = icon_img(icon, n * 0.56, icon_color)
        im.alpha_composite(ic, ((n - ic.width) // 2, (n - ic.height) // 2))
    return im


def sparkle_img(size, color):
    n = int(size)

    def paint(d, k):
        pts = []
        for i in range(8):
            r = n / 2 if i % 2 == 0 else n * 0.13
            a = math.pi * i / 4
            pts.append(((n / 2 + r * math.sin(a)) * k, (n / 2 - r * math.cos(a)) * k))
        d.polygon(pts, fill=color)
    return shape(n, n, paint, 4)


# ------------------------------------------------------------------ elements
class Ctx:
    def __init__(self, cw, ch, brand, fonts, words):
        self.cw, self.ch = cw, ch
        self.S = min(cw, ch) / 1080.0
        self.accent, self.ink, self.paper = rgb(brand["accent"]), rgb(brand["ink"]), rgb(brand["paper"])
        self.fonts = fonts
        self.words = words
        self.float_y = ch * 0.15
        self.hero_y = ch * 0.39

    def px(self, v):
        return max(1, int(round(v * self.S)))


class El:
    tier = "float"
    enter, exit = 0.38, 0.28

    def __init__(self, g, c):
        self.g, self.c = g, c
        self.kind = g.get("type")
        self.start, self.end = float(g["start"]), float(g["end"])
        span = self.end - self.start
        self.enter = min(self.enter, span / 2.5)
        self.exit = min(self.exit, span / 3)
        self.hero = bool(g.get("hero", self.tier == "hero"))
        self.anims = []       # extra (a, b) windows where the look changes
        self.sfx = []         # (time, sound, gain)

    def live(self, t):
        return self.start <= t < self.end

    def inn(self, t):
        return ramp(t, self.start, self.enter)

    def out(self, t):
        return ramp(t, self.end - self.exit, self.exit)

    def still(self, t):
        if t < self.start + self.enter or t > self.end - self.exit:
            return False
        return not any(a <= t < b for a, b in self.anims)

    def scrim(self, t):
        return 0.0

    def draw(self, cv, t):
        raise NotImplementedError

    def float_xy(self):
        side = self.g.get("side", "center")
        x = {"left": self.c.cw * 0.30, "right": self.c.cw * 0.70}.get(side, self.c.cw / 2)
        y = self.c.ch * float(self.g["y"]) if "y" in self.g else (self.c.hero_y if self.hero else self.c.float_y)
        return x, y


def pop_env(el, t, from_scale=0.55):
    """Standard float entrance/exit: scale pop with overshoot, rise, fade."""
    i, o = el.inn(t), el.out(t)
    sc = (from_scale + (1 - from_scale) * e_back(i)) * (1 - 0.1 * e_in_out(o))
    a = e_out(min(1.0, i * 1.8)) * (1 - e_out(o))
    dy = el.c.px(26) * (1 - e_out(i)) - el.c.px(18) * e_in_out(o)
    return sc, a, dy


class Hook(El):
    """Big title at the top, words popping in one by one over a soft dark gradient."""
    enter, exit = 0.5, 0.32

    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        text = g.get("text", "")
        size = 112 if len(text) <= 18 else 96 if len(text) <= 42 else 80
        f = c.fonts.get("display", size * S, text)
        hi = {w.lower().strip(",.!?") for w in g.get("hi", [])}
        lines = wrap(text, f, c.cw * 0.86)
        lh = int(sum(f.getmetrics()) * 1.04)
        kick = g.get("kicker")
        top = c.ch * 0.085 + (c.px(64) if kick else 0)
        self.words = []
        sp = f.getlength(" ")
        k = 0
        n = len(text.split())
        stag = min(0.09, 0.9 / max(1, n))
        t0 = self.start + (0.22 if kick else 0.08)
        for li, ln in enumerate(lines):
            ws = ln.split()
            widths = [f.getlength(w) for w in ws]
            x = c.cw / 2 - (sum(widths) + sp * (len(ws) - 1)) / 2
            for w, wd in zip(ws, widths):
                col = c.accent if w.lower().strip(",.!?") in hi else c.paper
                spr, pad = drop_shadow(text_img(w, f, col, stroke=c.px(7), stroke_fill=c.ink), c.px(10), 120, (0, c.px(6)))
                self.words.append((spr, x + wd / 2, top + li * lh + lh / 2, t0 + k * stag))
                x += wd + sp
                k += 1
        self.kick = None
        if kick:
            kf = c.fonts.get("body", 34 * S, kick)
            self.kick = text_img(kick.upper(), kf, c.accent, stroke=c.px(3), stroke_fill=c.ink, tracking=c.px(5))
            self.kick_y = c.ch * 0.085
        last = t0 + k * stag
        self.bar_t = last + 0.2
        self.bar_y = top + len(lines) * lh + c.px(14)
        self.bar_w, self.bar_h = int(c.cw * 0.22), c.px(12)
        self.bar_full = round_box(self.bar_w, self.bar_h, self.bar_h / 2, c.accent)
        gh = int(self.bar_y + c.px(150))
        self.grad = Image.new("RGBA", (c.cw, gh), (0, 0, 0, 0))
        gd = ImageDraw.Draw(self.grad)
        for yy in range(gh):
            gd.line([(0, yy), (c.cw, yy)], fill=(0, 0, 0, int(165 * (1 - yy / gh) ** 1.6)))
        self.anims.append((self.start, self.bar_t + 0.4))
        self.sfx.append((self.start + 0.05, "chime", 0.13))
        for _, _, _, tk in self.words:
            self.sfx.append((tk, "tick", 0.035))

    def draw(self, cv, t):
        c, o = self.c, self.out(t)
        keep = 1 - e_out(o)
        lift = -c.px(24) * e_in_out(o)
        put(cv, self.grad, c.cw / 2, 0, alpha=e_out(ramp(t, self.start, 0.45)) * keep, anchor="mt")
        if self.kick:
            p = e_out(ramp(t, self.start, 0.35))
            put(cv, self.kick, c.cw / 2, self.kick_y + c.px(14) * (1 - p) + lift, alpha=p * keep)
        for spr, x, y, tk in self.words:
            p = ramp(t, tk, 0.42)
            if p <= 0:
                continue
            put(cv, spr, x, y + c.px(34) * (1 - e_out(p)) + lift, scale=0.35 + 0.65 * e_back(p),
                alpha=clamp01(p * 2.2) * keep)
        p = e_out(ramp(t, self.bar_t, 0.35))
        if p > 0:
            bar = self.bar_full if p >= 1 else round_box(max(self.bar_h, int(self.bar_w * p)), self.bar_h,
                                                         self.bar_h / 2, c.accent)
            put(cv, bar, c.cw / 2, self.bar_y + lift, alpha=keep)


class Tag(El):
    """Pill with optional icon: pops in with overshoot."""
    enter = 0.36

    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        text = g.get("text", "")
        f = c.fonts.get("display", 54 * S, text)
        t = text_img(text, f, c.ink)
        ic = g.get("icon")
        lead = c.px(62) if ic else 0
        h = t.height + c.px(26)
        w = t.width + c.px(60) + lead
        box = round_box(w, h, h / 2, c.accent)
        if ic:
            icm = icon_img(ic, c.px(46), c.ink)
            box.alpha_composite(icm, (c.px(30), (h - icm.height) // 2))
        box.alpha_composite(t, (c.px(30) + lead, (h - t.height) // 2))
        self.img, _ = drop_shadow(box, c.px(14), 100, (0, c.px(8)))
        self.sfx.append((self.start, "pop", 0.10))

    def draw(self, cv, t):
        sc, a, dy = pop_env(self, t)
        x, y = self.float_xy()
        put(cv, self.img, x, y + dy, scale=sc, alpha=a)


class Highlight(El):
    """Big line of text; a marker sweeps behind the key part (or underline / circle)."""
    enter = 0.32

    def __init__(self, g, c):
        super().__init__(g, c)
        text = g.get("text", "")
        style = g.get("style", "marker")
        size = (84 if len(text) < 20 else 70) * c.S
        f = c.fonts.get("display", size, text)
        if f.getlength(text) > c.cw * 0.84:  # one line only: shrink to fit
            f = c.fonts.get("display", size * c.cw * 0.84 / f.getlength(text), text)
        st = c.px(6)
        self.text = text_img(text, f, c.paper, stroke=st, stroke_fill=c.ink)
        mark = g.get("mark") or text
        i = text.lower().find(mark.lower())
        if i < 0:
            i, mark = 0, text
        pad = 4 + st
        x0 = pad + f.getlength(text[:i]) - c.px(12)
        x1 = pad + f.getlength(text[:i + len(mark)]) + c.px(12)
        asc, desc = f.getmetrics()
        W, H = self.text.width + c.px(40), self.text.height + c.px(60)
        self.W, self.H, self.ox, self.oy = W, H, c.px(20), c.px(30)
        self.style = style
        self.mx0, self.mx1 = x0 + self.ox, x1 + self.ox
        if style == "underline":
            y = self.oy + pad + asc + c.px(8)
            self.mark = round_box(int(x1 - x0), c.px(14), c.px(7), c.accent)
            self.mark_y = y
        elif style == "circle":
            self.mark = None
            self.cbox = (self.mx0 - c.px(6), self.oy + pad - c.px(4), self.mx1 + c.px(6), self.oy + pad + asc + desc + c.px(10))
        else:
            mh = int((asc + desc) * 0.5)
            mw = int(x1 - x0)
            sk = c.px(10)
            self.mark = shape(mw, mh, lambda d, k: d.polygon(
                [(sk * k, 0), (mw * k, 0), ((mw - sk) * k, mh * k), (0, mh * k)], fill=rgb(c.accent, 235)))
            self.mark_y = self.oy + pad + asc - mh * 0.62
        self.sweep = self.start + 0.22
        self.anims.append((self.start, self.sweep + 0.5))
        self.sfx += [(self.start, "pop", 0.09), (self.sweep, "swish", 0.10)]

    def draw(self, cv, t):
        c = self.c
        sc, a, dy = pop_env(self, t, 0.8)
        layer = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        p = e_in_out(ramp(t, self.sweep, 0.45))
        if p > 0 and self.style in ("marker", "underline"):
            w = max(1, int(self.mark.width * p))
            m = self.mark.crop((0, 0, w, self.mark.height))
            put(layer, m, self.mx0, self.mark_y, anchor="lt")
        put(layer, self.text, self.ox, self.oy, anchor="lt")
        if p > 0 and self.style == "circle":
            x0, y0, x1, y1 = self.cbox
            ww, hh = int(x1 - x0 + c.px(20)), int(y1 - y0 + c.px(20))
            q = c.px(10)
            ring = shape(ww, hh, lambda d, k: d.arc([q * k, q * k, (ww - q) * k, (hh - q) * k], -200, -200 + 372 * p,
                                                   fill=c.accent, width=int(c.px(8) * k)))
            put(layer, ring, (x0 + x1) / 2, (y0 + y1) / 2)
        x, y = self.float_xy()
        put(cv, layer, x, y + dy, scale=sc, alpha=a)


class Kinetic(El):
    """The spoken words themselves, big, each popping in the moment it is said."""
    enter, exit = 0.05, 0.25

    def __init__(self, g, c):
        super().__init__(g, c)
        a, b = int(g["word"]), int(g.get("to", g["word"]))
        hi = {int(i) for i in g.get("hi", [])}
        upper = g.get("case") == "upper"
        ws = [w for w in c.words if a <= w["i"] <= b]
        alltext = " ".join(w["text"] for w in ws)
        max_w, max_lines = c.cw * 0.86, int(g.get("lines", 2))
        base = float(g.get("size", 100)) * c.S
        # Short phrases stay on one page: shrink the type (down to 70%) until they fit.
        for scale in (1.0, 0.9, 0.8, 0.7):
            f = c.fonts.get("display", base * scale, alltext)
            fh = c.fonts.get("display", base * scale * 1.14, alltext)
            pages, lh = self.layout(ws, f, fh, hi, upper, max_w, max_lines)
            if len(pages) == 1 or len(ws) > 8:
                break
        cy = c.ch * float(g["y"]) if "y" in g else (c.hero_y if g.get("pos") == "center" else c.ch * 0.16)
        self.items = []   # (sprite, x, y, t_word, page)
        self.page_t = []
        for pi, pg in enumerate(pages):
            top = cy - lh * len(pg) / 2
            self.page_t.append(pg[0][0][0][3])
            for li, (ln, lw) in enumerate(pg):
                x = c.cw / 2 - lw / 2
                for txt, ff, wd, tw, h in ln:
                    spr = text_img(txt, ff, c.accent if h else c.paper, stroke=c.px(8), stroke_fill=c.ink)
                    spr, _ = drop_shadow(spr, c.px(8), 110, (0, c.px(5)))
                    self.items.append((spr, x + wd / 2, top + li * lh + lh / 2, tw, pi))
                    x += wd + f.getlength(" ")
                    self.anims.append((tw - 0.04, tw + 0.3))
                    self.sfx.append((tw, "tick", 0.05 if h else 0.03))
        self.page_end = self.page_t[1:] + [self.end + 1]
        for nt in self.page_t[1:]:
            self.anims.append((nt - 0.14, nt))

    @staticmethod
    def layout(ws, f, fh, hi, upper, max_w, max_lines):
        sp = f.getlength(" ")
        lh = int(sum(f.getmetrics()) * 1.02)
        pages, cur, line, lw = [], [], [], 0.0
        for w in ws:
            txt = w["text"] if w["text"][-1:] in "?!" else w["text"].rstrip(",.")
            txt = txt.upper() if upper else txt
            ff = fh if w["i"] in hi else f
            wd = ff.getlength(txt)
            if line and lw + sp + wd > max_w:
                cur.append((line, lw))
                line, lw = [], 0.0
                if len(cur) == max_lines:
                    pages.append(cur)
                    cur = []
            line.append((txt, ff, wd, w["start"], w["i"] in hi))
            lw += (sp if len(line) > 1 else 0) + wd
        if line:
            cur.append((line, lw))
        if cur:
            pages.append(cur)
        return pages, lh

    def draw(self, cv, t):
        o = 1 - e_out(self.out(t))
        for spr, x, y, tw, pi in self.items:
            if not (self.page_t[pi] - 0.05 <= t < self.page_end[pi]):
                continue
            p = ramp(t, tw - 0.04, 0.26)
            if p <= 0:
                continue
            pa = 1 - ramp(t, self.page_end[pi] - 0.12, 0.1)
            put(cv, spr, x, y + self.c.px(22) * (1 - e_out(p)), scale=0.5 + 0.5 * e_back(p),
                alpha=clamp01(p * 2.5) * pa * o)


class Typewriter(El):
    """Dark card; the text types itself out with a blinking cursor."""
    enter = 0.3

    def __init__(self, g, c):
        super().__init__(g, c)
        text = g.get("text", "")
        f = c.fonts.get("body", float(g.get("size", 58)) * c.S, text)
        self.lines = wrap(text, f, c.cw * 0.76)
        self.sprites = [text_img(ln, f, c.paper) for ln in self.lines]
        self.f = f
        self.lh = int(sum(f.getmetrics()) * 1.12)
        self.padx, self.pady = c.px(44), c.px(34)
        W = int(max(s.width for s in self.sprites) + self.padx * 2 + c.px(20))
        H = int(self.lh * len(self.lines) + self.pady * 2)
        box = round_box(W, H, c.px(28), rgb(c.ink, 228), outline=rgb(c.accent, 200), width=c.px(3))
        self.base, self.bpad = drop_shadow(box, c.px(16), 110, (0, c.px(8)))
        self.W, self.H = W, H
        self.n = sum(len(ln) for ln in self.lines)
        self.t0 = self.start + 0.28
        self.tdur = min(self.n * 0.045, max(0.5, (self.end - self.start) * 0.55))
        self.done = self.t0 + self.tdur
        self.cursor = round_box(c.px(6), int(self.lh * 0.72), c.px(3), c.accent)
        self.anims.append((self.start, self.done + 1.0))
        for k in range(0, self.n, 2):
            self.sfx.append((self.t0 + self.tdur * k / max(1, self.n), "click", 0.05))

    def draw(self, cv, t):
        c = self.c
        sc, a, dy = pop_env(self, t, 0.9)
        layer = self.base.copy()
        shown = int(self.n * clamp01((t - self.t0) / self.tdur)) if t >= self.t0 else 0
        left = shown
        ox, oy = self.bpad + self.padx, self.bpad + self.pady
        cx, cy = ox, oy
        for li, (ln, spr) in enumerate(zip(self.lines, self.sprites)):
            if left <= 0:
                break
            k = min(len(ln), left)
            w = int(4 + self.f.getlength(ln[:k])) if k < len(ln) else spr.width
            put(layer, spr.crop((0, 0, max(1, w), spr.height)), ox, oy + li * self.lh, anchor="lt")
            cx, cy = ox + w, oy + li * self.lh
            left -= len(ln)
        blink = t < self.done or (t < self.done + 1.0 and int((t - self.done) * 4) % 2 == 1)
        if blink and t >= self.t0 - 0.1:
            put(layer, self.cursor, cx + c.px(4), cy + self.lh * 0.5, anchor="lm")
        x, y = self.float_xy()
        put(cv, layer, x, y + dy, scale=sc, alpha=a)


# ---------------- hero elements
class Hero(El):
    tier = "hero"
    enter, exit = 0.45, 0.32

    def scrim(self, t):
        return 0.30 * e_out(self.inn(t)) * (1 - e_in_out(self.out(t)))

    def make_base(self, w, h, fill=None, outline=None):
        c = self.c
        box = round_box(w, h, c.px(46), fill or c.paper, outline=outline, width=c.px(3) if outline else 0)
        self.base, self.bpad = drop_shadow(box, c.px(24), 130, (0, c.px(14)))
        self.w, self.h = w, h

    def env(self, t):
        i, o = self.inn(t), self.out(t)
        sc = (0.86 + 0.14 * e_back(i)) * (1 - 0.05 * e_in_out(o))
        a = e_out(min(1.0, i * 1.7)) * (1 - e_out(o))
        dy = self.c.px(30) * (1 - e_out(i)) - self.c.px(20) * e_in_out(o)
        return sc, a, dy

    def draw(self, cv, t):
        sc, a, dy = self.env(t)
        if a <= 0.004:
            return
        layer = self.base.copy()
        self.paint(layer, t, self.bpad, self.bpad)
        x, y = self.float_xy()
        put(cv, layer, x, y + dy, scale=sc, alpha=a)

    def paint(self, layer, t, ox, oy):
        pass

    def title_words(self, text, f, color, y, t0, max_w):
        """Lay out text centred in the card; returns (items, bottom y). Items rise in word by word."""
        lines = wrap(text, f, max_w)
        lh = int(sum(f.getmetrics()) * 1.04)
        sp = f.getlength(" ")
        items, k = [], 0
        for li, ln in enumerate(lines):
            ws = ln.split()
            wds = [f.getlength(w) for w in ws]
            x = self.w / 2 - (sum(wds) + sp * (len(ws) - 1)) / 2
            for w, wd in zip(ws, wds):
                items.append((text_img(w, f, color), x + wd / 2, y + li * lh + lh / 2, t0 + k * 0.06))
                x += wd + sp
                k += 1
        return items, y + lh * len(lines)

    @staticmethod
    def paint_words(layer, items, t, ox, oy, rise):
        for spr, x, y, tk in items:
            p = ramp(t, tk, 0.4)
            if p > 0:
                put(layer, spr, ox + x, oy + y + rise * (1 - e_out(p)), scale=0.9 + 0.1 * e_back(p), alpha=clamp01(p * 2))


class Card(Hero):
    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        title, sub = g.get("title", ""), g.get("sub", "")
        ft = c.fonts.get("display", 84 * S, title)
        fs = c.fonts.get("body", 46 * S, sub)
        inner = c.cw * 0.70
        tw = max(ft.getlength(l) for l in wrap(title, ft, inner))
        sw = max(fs.getlength(l) for l in wrap(sub, fs, inner)) if sub else 0
        self.w = int(min(c.cw * 0.88, max(c.cw * 0.62, max(tw, sw) + c.px(120))))
        y = c.px(54)
        self.icon = None
        if g.get("icon"):
            self.icon = badge(c.px(124), c.accent, g["icon"], c.ink)
            self.icon_y = y + c.px(62)
            y += c.px(124) + c.px(28)
        else:
            self.bar_y = y + c.px(6)
            self.bar_w, self.bar_h = c.px(120), c.px(12)
            y += c.px(44)
        lt = self.start + 0.1
        self.tw, y = self.title_words(title, ft, c.ink, y, lt, inner)
        self.sub = []
        if sub:
            ink2 = mix(c.ink, c.paper, 0.32)
            self.sub, y = self.title_words(sub, fs, ink2, y + c.px(18), lt + 0.06 * len(self.tw) + 0.12, inner)
            self.sub = [(s, x, yy, lt + 0.06 * len(self.tw) + 0.12) for s, x, yy, _ in self.sub]
        self.make_base(self.w, int(y + c.px(58)))
        last = max([tk for *_, tk in self.tw + self.sub] + [self.start])
        self.anims.append((self.start, last + 0.5))
        self.sfx.append((self.start - 0.12, "whoosh", 0.22))
        if self.icon:
            self.sfx.append((self.start + 0.15, "pop", 0.08))

    def paint(self, layer, t, ox, oy):
        c, lt = self.c, t - self.start
        if self.icon:
            p = ramp(lt, 0.05, 0.45)
            if p > 0:
                put(layer, self.icon, ox + self.w / 2, oy + self.icon_y, scale=e_back(p, 2.2), rot=-25 * (1 - e_out(p)))
        else:
            p = e_out(ramp(lt, 0.18, 0.4))
            if p > 0:
                put(layer, round_box(max(self.bar_h, int(self.bar_w * p)), self.bar_h, self.bar_h / 2, c.accent),
                    ox + self.w / 2, oy + self.bar_y, anchor="mt")
        self.paint_words(layer, self.tw, t, ox, oy, c.px(26))
        self.paint_words(layer, self.sub, t, ox, oy, c.px(16))


def item_times(g):
    out = []
    for it in g.get("items") or []:
        if isinstance(it, dict):
            out.append((str(it.get("text", "")), float(it.get("t", g["start"]))))
        elif isinstance(it, (list, tuple)):
            out.append((str(it[0]), float(it[1])))
        else:
            out.append((str(it), g["start"]))
    return out


class ListCard(Hero):
    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        items = item_times(g)
        ft = c.fonts.get("display", 66 * S, g.get("title", ""))
        fi = c.fonts.get("body", 52 * S, " ".join(t for t, _ in items))
        self.w = int(c.cw * 0.82)
        y = c.px(44)
        self.tw, y = self.title_words(g.get("title", ""), ft, c.ink, y, self.start + 0.1, self.w - c.px(100))
        y += c.px(22)
        self.row_h = int(sum(fi.getmetrics()) + c.px(34))
        style = g.get("style", "check")
        self.rows = []
        first = self.start + 0.45
        for k, (text, at) in enumerate(items):
            at = max(at, first + k * 0.15)
            if style == "numbers":
                b = badge(c.px(58), c.accent)
                num = text_img(str(k + 1), c.fonts.get("display", 34 * S), c.ink)
                b.alpha_composite(num, ((b.width - num.width) // 2, (b.height - num.height) // 2))
            elif style == "dots":
                b = badge(c.px(26), c.accent)
            else:
                b = badge(c.px(58), c.accent, "check", c.ink)
            spr = text_img(text, fi, c.ink)
            self.rows.append((b, spr, y + k * self.row_h + self.row_h / 2, at))
            self.anims.append((at - 0.05, at + 0.5))
            self.sfx.append((at - 0.03, "tick", 0.07))
        y += self.row_h * len(items) + c.px(30)
        self.make_base(self.w, int(y))
        self.anims.append((self.start, self.start + 1.0))
        self.sfx.append((self.start - 0.12, "whoosh", 0.22))
        self.x_b = c.px(84)
        self.x_t = c.px(136)

    def paint(self, layer, t, ox, oy):
        c = self.c
        self.paint_words(layer, self.tw, t, ox, oy, c.px(20))
        for b, spr, y, at in self.rows:
            p = ramp(t, at - 0.05, 0.38)
            if p <= 0:
                continue
            pb = ramp(t, at, 0.4)
            put(layer, b, ox + self.x_b, oy + y, scale=e_back(pb, 2.4), alpha=clamp01(pb * 3))
            put(layer, spr, ox + self.x_t - c.px(50) * (1 - e_out(p)), oy + y, alpha=clamp01(p * 1.6), anchor="lm")


def fmt_num(v, dec, sep=True):
    s = f"{v:,.{dec}f}" if sep else f"{v:.{dec}f}"
    return s


class Counter(El):
    """A number that counts up (or down) to its value, then lands with a bump."""
    enter = 0.35

    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        self.v1 = float(g.get("value", 100))
        self.v0 = float(g.get("from", 0))
        self.dec = int(g.get("decimals", 0 if self.v1 == int(self.v1) and self.v0 == int(self.v0) else 1))
        self.pre, self.suf = str(g.get("prefix", "")), str(g.get("suffix", ""))
        self.sep = g.get("sep", True)
        final = self.pre + fmt_num(self.v1, self.dec, self.sep) + self.suf
        size = (150 if len(final) <= 8 else 120 if len(final) <= 11 else 96) * S * (1.15 if self.hero else 1)
        self.f = c.fonts.get("display", size, final + "0123456789,.")
        lab = g.get("label", "")
        self.lab = None
        if lab:
            fl = c.fonts.get("body", 46 * S, lab)
            self.lab = text_img(lab, fl, c.paper)
        nw = self.f.getlength(final)
        nh = sum(self.f.getmetrics())
        W = int(max(nw * 1.12 + c.px(60), (self.lab.width if self.lab else 0) + c.px(110)))  # room for the landing bump
        H = int(nh + (self.lab.height + c.px(4) if self.lab else 0) + c.px(56))
        plate = round_box(W, H, c.px(40), rgb(c.ink, 238 if self.hero else 200))
        self.base, self.bpad = drop_shadow(plate, c.px(18), 120, (0, c.px(10)))
        self.W, self.H, self.nh = W, H, nh
        self.tc = self.start + 0.3
        self.cd = float(g.get("count", min(1.6, max(0.6, (self.end - self.start) * 0.5))))
        self.land = self.tc + self.cd
        self.cache = {}
        self.anims.append((self.start, self.land + 0.35))
        if self.hero:
            self.sfx.append((self.start - 0.12, "whoosh", 0.2))
        else:
            self.sfx.append((self.start, "pop", 0.09))
        n_ticks = int(self.cd / 0.07)
        for k in range(n_ticks):
            u = k / max(1, n_ticks)
            self.sfx.append((self.tc + self.cd * (1 - (1 - u) ** (1 / 3)), "tick", 0.035))
        self.sfx.append((self.land, "ding", 0.10))

    def scrim(self, t):
        return Hero.scrim(self, t) if self.hero else 0.0

    def num(self, t):
        v = self.v0 + (self.v1 - self.v0) * e_out(ramp(t, self.tc, self.cd))
        s = self.pre + fmt_num(v, self.dec, self.sep) + self.suf
        spr = self.cache.get(s)
        if spr is None:
            if len(self.cache) > 64:
                self.cache.clear()
            spr = self.cache[s] = text_img(s, self.f, self.c.accent, stroke=self.c.px(5), stroke_fill=self.c.ink)
        return spr

    def draw(self, cv, t):
        c = self.c
        sc, a, dy = pop_env(self, t, 0.7)
        layer = self.base.copy()
        bump = 1 + 0.12 * math.sin(math.pi * ramp(t, self.land, 0.3))
        cx = self.base.width / 2
        top = self.bpad + c.px(28)
        put(layer, self.num(t), cx, top + self.nh / 2, scale=bump)
        if self.lab:
            p = e_out(ramp(t, self.start + 0.2, 0.4))
            put(layer, self.lab, cx, top + self.nh + c.px(4) + c.px(12) * (1 - p), alpha=p, anchor="mt")
        x, y = self.float_xy()
        put(cv, layer, x, y + dy, scale=sc, alpha=a)


class Progress(El):
    """Label, a bar that fills to the value, and a percent that counts with it."""
    enter = 0.35

    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        self.val = clamp01(float(g.get("value", 100)) / float(g.get("max", 100)))
        self.shown = float(g.get("value", 100))
        self.suf = str(g.get("suffix", "%"))
        lab = g.get("label", "")
        fl = c.fonts.get("body", 46 * S, lab)
        self.fp = c.fonts.get("display", 56 * S)
        self.lab = text_img(lab, fl, c.paper) if lab else None
        self.W = int(c.cw * 0.80)
        self.bw, self.bh = self.W - c.px(80), c.px(36)
        H = int(c.px(36) + max(sum(fl.getmetrics()), sum(self.fp.getmetrics())) + c.px(18) + self.bh + c.px(40))
        plate = round_box(self.W, H, c.px(36), rgb(c.ink, 238 if self.hero else 210))
        self.track = round_box(self.bw, self.bh, self.bh / 2, rgb(c.paper, 55))
        self.base, self.bpad = drop_shadow(plate, c.px(18), 120, (0, c.px(10)))
        self.H = H
        self.tf = self.start + 0.35
        self.fd = float(g.get("fill", min(1.6, max(0.6, (self.end - self.start) * 0.5))))
        self.cache = {}
        self.anims.append((self.start, self.tf + self.fd + 0.1))
        self.sfx += [(self.start, "pop", 0.08), (self.tf, "rise", 0.09), (self.tf + self.fd, "ding", 0.09)]

    def scrim(self, t):
        return Hero.scrim(self, t) if self.hero else 0.0

    def draw(self, cv, t):
        c = self.c
        sc, a, dy = pop_env(self, t, 0.85)
        layer = self.base.copy()
        ox, oy = self.bpad + c.px(40), self.bpad + c.px(36)
        if self.lab:
            put(layer, self.lab, ox - c.px(4), oy, anchor="lt")
        p = e_in_out(ramp(t, self.tf, self.fd)) * self.val
        s = f"{round(self.shown * p / max(self.val, 1e-6)):d}{self.suf}" if self.val > 0 else f"0{self.suf}"
        if s not in self.cache:
            self.cache[s] = text_img(s, self.fp, c.accent)
        put(layer, self.cache[s], ox + self.bw + c.px(4), oy, anchor="rt")
        by = self.bpad + self.H - c.px(40) - self.bh
        put(layer, self.track, ox, by, anchor="lt")
        if p > 0:
            fw = max(self.bh, int(self.bw * p))
            put(layer, round_box(fw, self.bh, self.bh / 2, c.accent), ox, by, anchor="lt")
        x, y = self.float_xy()
        put(cv, layer, x, y + dy, scale=sc, alpha=a)


class IconPop(El):
    """A big icon badge that spins in with a ring pulse, label underneath."""
    enter = 0.45

    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        n = c.px(200 if not self.hero else 260)
        self.badge = badge(n, c.accent, g.get("icon", "check"), c.ink, ring=rgb(c.paper, 255))
        self.badge, _ = drop_shadow(self.badge, c.px(14), 110, (0, c.px(8)))
        self.n = n
        lab = g.get("text") or g.get("label")
        self.lab = None
        if lab:
            f = c.fonts.get("display", 64 * S, lab)
            self.lab, _ = drop_shadow(text_img(lab, f, c.paper, stroke=c.px(6), stroke_fill=c.ink), c.px(8), 110, (0, c.px(5)))
        self.anims.append((self.start, self.start + 1.0))
        self.sfx += [(self.start, "pop", 0.11), (self.start + 0.3, "ding", 0.07)]

    def scrim(self, t):
        return Hero.scrim(self, t) if self.hero else 0.0

    def draw(self, cv, t):
        c = self.c
        x, y = self.float_xy()
        o = self.out(t)
        keep = 1 - e_out(o)
        lt = t - self.start
        p = ramp(lt, 0, 0.45)
        by = y - (c.px(40) if self.lab else 0)
        r = ramp(lt, 0.28, 0.5)
        if 0 < r < 1:
            rr = int(self.n * (1 + 0.6 * e_out(r)))
            ring = shape(rr, rr, lambda d, k: d.ellipse([k * 2, k * 2, (rr - 2) * k, (rr - 2) * k], outline=c.accent,
                                                         width=int(c.px(8) * k)), 2)
            put(cv, ring, x, by, alpha=(1 - r) * keep)
        put(cv, self.badge, x, by, scale=e_back(p, 2.0) * (1 - 0.1 * e_in_out(o)), alpha=clamp01(p * 3) * keep,
            rot=-30 * (1 - e_out(p)))
        if self.lab:
            q = e_out(ramp(lt, 0.18, 0.4))
            put(cv, self.lab, x, by + self.n / 2 + c.px(20) + c.px(20) * (1 - q), alpha=q * keep, anchor="mt")


class EndCard(Hero):
    enter = 0.6

    def __init__(self, g, c):
        super().__init__(g, c)
        S = c.S
        title, sub = g.get("title", ""), g.get("sub", "")
        ft = c.fonts.get("display", 88 * S, title)
        fs = c.fonts.get("body", 46 * S, sub)
        inner = c.cw * 0.70
        self.w = int(c.cw * 0.80)
        y = c.px(70)
        self.tw, y = self.title_words(title, ft, c.ink, y, self.start + 0.12, inner)
        self.sub = []
        if sub:
            self.sub, y = self.title_words(sub, fs, mix(c.ink, c.paper, 0.32), y + c.px(14), 0, inner)
            ts = self.start + 0.3 + 0.06 * len(self.tw)
            self.sub = [(s_, x, yy, ts) for s_, x, yy, _ in self.sub]
        self.btn = None
        btxt = g.get("button", "Follow")
        if btxt:
            fb = c.fonts.get("display", 48 * S, btxt)
            bt = text_img(btxt, fb, c.ink)
            ic = icon_img("plus", c.px(40), c.ink)
            bw, bh = bt.width + ic.width + c.px(84), bt.height + c.px(28)
            btn = round_box(bw, bh, bh / 2, c.accent)
            btn.alpha_composite(ic, (c.px(34), (bh - ic.height) // 2))
            btn.alpha_composite(bt, (c.px(34) + ic.width + c.px(12), (bh - bt.height) // 2))
            self.btn, _ = drop_shadow(btn, c.px(10), 90, (0, c.px(6)))
            self.btn_y = y + c.px(40) + bh / 2
            self.btn_t = self.start + 0.55 + 0.06 * len(self.tw)
            y += c.px(40) + bh
        self.make_base(self.w, int(y + c.px(64)))
        self.spark = sparkle_img(c.px(54), c.accent)
        self.spots = [(-0.46, -0.1, 1.0, 0.0), (0.47, 0.05, 0.8, 1.3), (-0.38, 0.55, 0.6, 2.5), (0.42, -0.55, 0.7, 3.7)]
        self.anims.append((self.start, self.end))   # it keeps breathing until the video ends
        self.sfx += [(self.start, "chime", 0.14), (self.start - 0.12, "whoosh", 0.18)]
        if self.btn:
            self.sfx.append((self.btn_t, "pop", 0.09))

    def paint(self, layer, t, ox, oy):
        c, lt = self.c, t - self.start
        self.paint_words(layer, self.tw, t, ox, oy, c.px(28))
        self.paint_words(layer, self.sub, t, ox, oy, c.px(14))
        if self.btn:
            p = ramp(t, self.btn_t, 0.45)
            if p > 0:
                pulse = 1 + 0.035 * math.sin(2 * math.pi * 1.3 * max(0, t - self.btn_t - 0.45))
                put(layer, self.btn, ox + self.w / 2, oy + self.btn_y, scale=e_back(p, 2.2) * pulse, alpha=clamp01(p * 3))

    def draw(self, cv, t):
        super().draw(cv, t)
        c = self.c
        sc, a, dy = self.env(t)
        x, y = self.float_xy()
        lt = t - self.start
        for sx, sy, sz, ph in self.spots:
            p = e_out(ramp(lt, 0.5 + ph * 0.08, 0.5))
            k = 0.55 + 0.45 * math.sin(lt * 3.4 + ph)
            put(cv, self.spark, x + sx * self.w, y + dy + sy * self.h, scale=sz * p * (0.6 + 0.4 * k),
                alpha=a * p * (0.5 + 0.5 * k), rot=lt * 40 + ph * 30)


TYPES = {"hook": Hook, "tag": Tag, "highlight": Highlight, "kinetic": Kinetic, "type": Typewriter,
         "card": Card, "list": ListCard, "counter": Counter, "progress": Progress, "icon": IconPop,
         "end": EndCard}
HERO_TYPES = ("card", "list", "end")


def is_hero(g):
    return g.get("type") in HERO_TYPES or bool(g.get("hero"))


class Lazy:
    """Stands in for one graphic. Its sprites are built when it first comes on screen and
    dropped when it leaves, so memory stays flat however long the video is."""

    def __init__(self, g, ctx, cls):
        self.g, self.ctx, self.cls = g, ctx, cls
        self.kind = g.get("type")
        self.start, self.end = float(g["start"]), float(g["end"])
        self.hero = is_hero(g)
        self.obj = None

    def live(self, t):
        return self.start <= t < self.end

    def get(self):
        if self.obj is None:
            self.obj = self.cls(self.g, self.ctx)
        return self.obj

    def release(self):
        self.obj = None

    def cues(self):
        """Sound cues, from a throwaway build (only one graphic is ever built at a time here)."""
        return self.cls(self.g, self.ctx).sfx

    def still(self, t):
        return self.get().still(t)

    def scrim(self, t):
        return self.get().scrim(t)

    def draw(self, cv, t):
        self.get().draw(cv, t)


def build(graphics, ctx):
    els = []
    for g in graphics:
        cls = TYPES.get(g.get("type", "tag"))
        if cls is None:
            raise SystemExit(f"Unknown graphic type: {g.get('type')} (use one of: {', '.join(TYPES)})")
        els.append(Lazy(g, ctx, cls))
    return els


# ------------------------------------------------------------------ the frame stream
def stream(els, cw, ch, n_frames, fps, write):
    """Draw every frame and hand it to write(bytes). Returns (drawn, reused, blank)."""
    blank = bytes(cw * ch * 4)
    els = sorted(els, key=lambda e: e.start)
    last_key, last_bytes, last_still = None, None, False
    drawn = reused = empty = 0
    for i in range(n_frames):
        t = i / fps
        act = []
        for e in els:
            if e.live(t):
                act.append(e)
            elif t >= e.end and getattr(e, "obj", None) is not None:
                e.release()
        if not act:
            write(blank)
            empty += 1
            last_key = None
            continue
        key = tuple(id(e) for e in act)
        still = all(e.still(t) for e in act)
        if still and last_still and key == last_key:
            write(last_bytes)
            reused += 1
            continue
        dim = max(e.scrim(t) for e in act)
        cv = Image.new("RGBA", (cw, ch), (0, 0, 0, int(255 * dim)))
        for e in sorted(act, key=lambda e: not e.hero):
            e.draw(cv, t)
        last_bytes, last_key, last_still = cv.tobytes(), key, still
        write(last_bytes)
        drawn += 1
    return drawn, reused, empty
