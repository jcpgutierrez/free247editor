#!/usr/bin/env python3
"""Light graphics engine: ffmpeg + Pillow. Runs well on 8 GB computers.

The same steps as the hand-built edits it comes from: cut by word ranges, snap
every cut to a real silence so no syllable is clipped, tighten long pauses,
alternate a small punch-in zoom to hide jump cuts, word-by-word captions with
the spoken word highlighted, Pillow-drawn cards and tags, synthesized sound
effects, one ffmpeg pass for the final video. No browser and no Node needed.

A project is a folder with:
  assets/raw.mp4    the source (any ffmpeg-readable file)
  assets/raw.json   word timings from tools/transcribe.mjs
  edit.json         your edit decisions (see EDIT_EXAMPLE below)

Commands (run from the free247editor folder):
  python tools/light/light.py cut <project>          -> assets/cut.mp4 + assets/cut.json
  python tools/light/light.py render <project> [--draft] [--out file.mp4]
  python tools/light/light.py example <project>      -> writes a starter edit.json
  python tools/light/light.py selftest <out.mp4>     -> renders a short test video

Times in "graphics" are on the CUT timeline in seconds, or give "word": N (the raw
word index from raw.json) and the graphic starts when that word is spoken.
"""
import array
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import wave

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:  # pragma: no cover
    sys.exit("Pillow is missing. Run: python -m pip install Pillow")

EDIT_EXAMPLE = {
    "canvas": [1080, 1920],
    "keep": "all",
    "pace": "tight",
    "zoom": 1.08,
    "fix": {},
    "grade": "natural",
    "brand": {"accent": "#FFD23F", "ink": "#151515", "paper": "#FFFFFF"},
    "captions": {"pos": "lower", "color": "#FFFFFF", "highlight": "#FFD23F",
                 "font": "Arial", "size": 72, "words": 3, "case": "as-is"},
    "graphics": [
        {"type": "hook", "text": "Big hook text here", "start": 0.1, "end": 2.8},
        {"type": "tag", "text": "Key word", "word": 12, "dur": 2.0},
        {"type": "card", "title": "The main point", "sub": "one short line", "start": 6.0, "end": 9.0},
        {"type": "list", "title": "3 things", "items": [["First", 10.0], ["Second", 11.0], ["Third", 12.0]],
         "start": 9.6, "end": 13.5},
        {"type": "end", "title": "Follow for more", "sub": "@yourname", "hold": 1.2},
    ],
    "sfx": True,
    "music": None,
    "music_volume": 0.10,
}

FPS = 30
PACE = {"tight": (0.34, 0.20), "natural": (0.60, 0.32)}  # tighten pauses longer than A down to B
GRADE = {
    "natural": "eq=contrast=1.04:saturation=1.06:gamma=0.98",
    "warm": "colorbalance=rs=0.04:gs=0.01:bs=-0.04,eq=contrast=1.04:saturation=1.08",
    "cool": "colorbalance=rs=-0.03:bs=0.05,eq=contrast=1.04:saturation=1.02",
    "bw": "hue=s=0,eq=contrast=1.10",
    "teal": "colorbalance=rs=-0.05:bs=0.06:rh=0.06:bh=-0.05,eq=contrast=1.05:saturation=1.10",
    "none": "null",
}


# ------------------------------------------------------------------ helpers
def run(cmd, cwd=None, quiet=True):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-12:])
        sys.exit(f"{cmd[0]} failed:\n{tail}")
    return r


_FC = None


def fc_args(path):
    """ffmpeg 7+ reads a filter graph from a file with -/filter_complex; older builds use -filter_complex_script."""
    global _FC
    if _FC is None:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-h", "full"], capture_output=True, text=True)
        _FC = "-filter_complex_script" if "filter_complex_script" in r.stdout else "-/filter_complex"
    return [_FC, path]


def probe(path):
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,width,height:stream_tags=rotate:stream_side_data_list:format=duration",
             "-of", "json", path])
    d = json.loads(r.stdout)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    has_audio = any(s.get("codec_type") == "audio" for s in d.get("streams", []))
    w, h = (v["width"], v["height"]) if v else (0, 0)
    rot = 0
    if v:
        rot = int(float((v.get("tags") or {}).get("rotate", 0) or 0))
        for sd in v.get("side_data_list") or []:
            if "rotation" in sd:
                rot = int(float(sd["rotation"]))
    if abs(rot) % 180 == 90:
        w, h = h, w
    return w, h, float(d["format"].get("duration", 0)), has_audio


def hex_rgb(h, a=255):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def ass_color(h):
    r, g, b, _ = hex_rgb(h)
    return f"&H00{b:02X}{g:02X}{r:02X}&"


def even(x):
    return max(2, int(round(x / 2)) * 2)


def load(p, default=None):
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(p, data):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)


FONT_FILES = [
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/ariblk.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def font(size, path=None):
    for p in ([path] if path else []) + FONT_FILES:
        if p and os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


# ------------------------------------------------------------------ cut
def silences(raw, cache):
    if os.path.exists(cache):
        return load(cache)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", raw, "-vn", "-af",
                        "silencedetect=noise=-32dB:d=0.22", "-f", "null", "-"],
                       capture_output=True, text=True)
    out, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            out.append([round(start, 3), round(float(m.group(1)), 3)])
            start = None
    save(cache, out)
    return out


def cut(project):
    E = load(os.path.join(project, "edit.json"), {}) or {}
    A = os.path.join(project, "assets")
    raw = os.path.join(A, "raw.mp4")
    if not os.path.exists(raw):
        sys.exit(f"Missing {raw}. Copy the source video there first.")
    W = (load(os.path.join(A, "raw.json")) or {}).get("words") or []
    if not W:
        sys.exit("assets/raw.json has no words. Run: node tools/transcribe.mjs <project>/assets/raw.mp4")
    SIL = silences(raw, os.path.join(A, "silences.json"))
    src_w, src_h, src_dur, has_audio = probe(raw)
    OUT_W, OUT_H = E.get("canvas") or [1080, 1920]
    tighten_over, keep_pause = PACE.get(E.get("pace", "tight"), PACE["tight"])
    zoom = float(E.get("zoom", 1.08) or 1.0)
    fix = {int(k): v for k, v in (E.get("fix") or {}).items()}
    keep = E.get("keep", "all")
    if keep in (None, "all"):
        keep = [[0, len(W) - 1]]
    PAD_IN, PAD_OUT = 0.05, 0.09

    def word_end(i):
        e = W[i]["end"]
        if i + 1 < len(W):
            e = min(e, W[i + 1]["start"] + 0.02)
        return e

    def snap_start(t):
        for s, e in SIL:
            if t - 0.35 <= e <= t + 0.18:
                return max(e - PAD_IN, s)
        return max(0.0, t - PAD_IN)

    def snap_end(t):
        for s, e in SIL:
            if t - 0.18 <= s <= t + 0.45:
                return min(s + PAD_OUT, src_dur)
        return min(t + PAD_OUT, src_dur)

    merged = []
    for a, b in sorted((max(0, int(a)), min(len(W) - 1, int(b))) for a, b in keep):
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))

    segs = []
    for rid, (a, b) in enumerate(merged):
        s, e = snap_start(W[a]["start"]), snap_end(word_end(b))
        z = 1.0 if rid % 2 == 0 else zoom
        cuts = []
        for ps, pe in SIL:
            if s < ps and pe < e and (pe - ps) > tighten_over:
                cuts.append((ps + keep_pause / 2, pe - keep_pause / 2))
        for k in range(a, b):
            ge, gs = word_end(k), W[k + 1]["start"]
            if gs - ge > tighten_over + 0.06:
                cuts.append((ge + 0.11, gs - 0.08))
        cuts.sort()
        mc = []
        for c0, c1 in cuts:
            if c1 - c0 < 0.12:
                continue
            if mc and c0 <= mc[-1][1]:
                mc[-1] = (mc[-1][0], max(c1, mc[-1][1]))
            else:
                mc.append((c0, c1))
        cur = s
        for c0, c1 in mc:
            if c0 > cur and c1 < e:
                segs.append([cur, c0, z, rid])
                cur = c1
        segs.append([cur, e, z, rid])

    # No sliver clips: merge anything under MIN_CLIP back into its neighbour.
    MIN_CLIP = 0.32
    changed = True
    while changed:
        changed = False
        for k, (a0, b0, z0, r0) in enumerate(segs):
            if b0 - a0 >= MIN_CLIP:
                continue
            if k > 0 and segs[k - 1][3] == r0:
                segs[k - 1:k + 1] = [[segs[k - 1][0], b0, segs[k - 1][2], r0]]
                changed = True
                break
            if k + 1 < len(segs) and segs[k + 1][3] == r0:
                segs[k:k + 2] = [[a0, segs[k + 1][1], z0, r0]]
                changed = True
                break
    segs = [x for x in segs if x[1] - x[0] > 0.06]
    # Alternate the punch-in per clip as well, so a long kept range still gets variety.
    if zoom > 1.0:
        for k, sg in enumerate(segs):
            sg[2] = 1.0 if k % 2 == 0 else zoom

    parts = []
    for i, (a, b, z, _) in enumerate(segs):
        cw, ch = even(OUT_W / z), even(OUT_H / z)
        vf = (f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase:flags=bicubic,"
              f"crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})*0.42,scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1")
        parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,fps={FPS},{vf}[v{i}];")
        if has_audio:
            parts.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,aresample=48000,"
                         f"afade=t=in:d=0.012,afade=t=out:st={max(0.0, b - a - 0.015):.3f}:d=0.015[a{i}];")
        else:
            parts.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{b - a:.3f}[a{i}];")
    cat = "".join(f"[v{i}][a{i}]" for i in range(len(segs)))
    parts.append(f"{cat}concat=n={len(segs)}:v=1:a=1[cv][ca];")
    parts.append(f"[cv]{GRADE.get(E.get('grade', 'natural'), GRADE['natural'])}[ov];")
    parts.append("[ca]loudnorm=I=-15:TP=-1.5:LRA=9,aresample=48000[oa]")
    script = os.path.join(A, "cut.filter")
    with open(script, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, *fc_args(script),
         "-map", "[ov]", "-map", "[oa]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", os.path.join(A, "cut.mp4")])

    words, cursor = [], 0.0
    taken = set()
    for a, b, z, rid in segs:
        for i, w in enumerate(W):
            if i in taken:
                continue
            mid = (w["start"] + min(w["end"], w["start"] + 0.6)) / 2
            if a <= mid < b:
                taken.add(i)
                text = fix.get(i, w["text"])
                if text is None:
                    continue
                st, en = max(a, w["start"]), min(b, word_end(i))
                words.append({"i": i, "text": text, "start": round(st - a + cursor, 3),
                              "end": round(max(en - a + cursor, st - a + cursor + 0.08), 3)})
        cursor += b - a
    removed, prev = [], 0.0
    for a, b, _, _ in segs:
        if a - prev > 0.05:
            removed.append([round(prev, 3), round(a, 3)])
        prev = b
    if src_dur - prev > 0.05:
        removed.append([round(prev, 3), round(src_dur, 3)])
    save(os.path.join(A, "cut.json"), {"duration": round(cursor, 3), "source_duration": round(src_dur, 3),
                                       "canvas": [OUT_W, OUT_H], "fps": FPS,
                                       "segments": [[round(a, 3), round(b, 3), z, r] for a, b, z, r in segs],
                                       "removed": removed, "words": words})
    print(f"{len(merged)} kept ranges -> {len(segs)} clips | {src_dur:.1f}s -> {cursor:.1f}s | {len(words)} words")
    print(f"wrote {os.path.join(A, 'cut.mp4')} and cut.json")


# ------------------------------------------------------------------ graphics
def rounded(size, radius, fill):
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=radius, fill=fill)
    return im


def wrap(draw, text, f, max_w):
    lines, cur = [], ""
    for word in str(text).split():
        t = (cur + " " + word).strip()
        if draw.textlength(t, font=f) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def text_block(lines, f, fill, stroke=0, stroke_fill=None, spacing=1.12, align="center"):
    probe_im = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * spacing)
    w = int(max(probe_im.textlength(t, font=f) for t in lines)) + stroke * 2 + 4
    h = lh * len(lines) + stroke * 2 + 4
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for k, t in enumerate(lines):
        tw = d.textlength(t, font=f)
        x = (w - tw) / 2 if align == "center" else stroke
        d.text((x, stroke + k * lh), t, font=f, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def shadowed(im, blur=18, alpha=110, off=(0, 10)):
    pad = blur * 2
    out = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, alpha))
    sh.putalpha(im.getchannel("A").point(lambda v: v * alpha // 255))
    out.alpha_composite(sh, (pad + off[0], pad + off[1]))
    out = out.filter(ImageFilter.GaussianBlur(blur))
    out.alpha_composite(im, (pad, pad))
    return out, pad


def graphic_layers(g, cw, ch, brand, font_file):
    """Return [(PIL image, x, y, start, end, hero)] for one graphic."""
    accent, ink, paper = brand["accent"], brand["ink"], brand["paper"]
    kind = g.get("type", "tag")
    s, e = g["start"], g["end"]
    probe_d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    S = cw / 1080.0
    if kind == "hook":
        f = font(int(96 * S), font_file)
        lines = wrap(probe_d, g["text"], f, cw * 0.84)
        im = text_block(lines, f, hex_rgb(paper), stroke=int(7 * S), stroke_fill=hex_rgb(ink))
        im, pad = shadowed(im, blur=int(16 * S), alpha=120)
        return [(im, (cw - im.width) // 2, int(ch * 0.16) - pad, s, e, False)]
    if kind == "tag":
        f = font(int(54 * S), font_file)
        t = text_block([g["text"]], f, hex_rgb(ink))
        box = rounded((t.width + int(64 * S), t.height + int(30 * S)), int(30 * S), hex_rgb(accent))
        box.alpha_composite(t, ((box.width - t.width) // 2, (box.height - t.height) // 2))
        im, pad = shadowed(box, blur=int(14 * S), alpha=90)
        return [(im, (cw - im.width) // 2, int(ch * 0.10) - pad, s, e, False)]
    if kind in ("card", "end"):
        ft, fs = font(int(84 * S), font_file), font(int(46 * S), font_file)
        inner = cw * 0.72
        tl = text_block(wrap(probe_d, g.get("title", ""), ft, inner), ft, hex_rgb(ink))
        sl = text_block(wrap(probe_d, g.get("sub", ""), fs, inner), fs, hex_rgb(ink, 190)) if g.get("sub") else None
        bw = int(max(tl.width, sl.width if sl else 0) + 120 * S)
        bh = int(tl.height + (sl.height + 24 * S if sl else 0) + 110 * S)
        box = rounded((bw, bh), int(46 * S), hex_rgb(paper))
        bar = rounded((int(120 * S), int(12 * S)), int(6 * S), hex_rgb(accent))
        box.alpha_composite(bar, ((bw - bar.width) // 2, int(30 * S)))
        box.alpha_composite(tl, ((bw - tl.width) // 2, int(58 * S)))
        if sl:
            box.alpha_composite(sl, ((bw - sl.width) // 2, int(58 * S + tl.height + 24 * S)))
        im, pad = shadowed(box, blur=int(24 * S), alpha=130)
        return [(im, (cw - im.width) // 2, int(ch * 0.36 - im.height / 2), s, e, True)]
    if kind == "list":
        ft, fi = font(int(66 * S), font_file), font(int(52 * S), font_file)
        items = g.get("items") or []
        width = int(cw * 0.80)
        tl = text_block(wrap(probe_d, g.get("title", ""), ft, width - 100 * S), ft, hex_rgb(ink))
        row_h = int(fi.getmetrics()[0] + fi.getmetrics()[1] + 34 * S)
        bh = int(tl.height + 80 * S + row_h * len(items) + 30 * S)
        box = rounded((width, bh), int(42 * S), hex_rgb(paper))
        box.alpha_composite(tl, ((width - tl.width) // 2, int(40 * S)))
        im, pad = shadowed(box, blur=int(24 * S), alpha=130)
        x0, y0 = (cw - im.width) // 2, int(ch * 0.34 - im.height / 2)
        layers = [(im, x0, y0, s, e, True)]
        for k, it in enumerate(items):
            text, t = it[0], it[1]
            dot = rounded((int(22 * S), int(22 * S)), int(11 * S), hex_rgb(accent))
            tx = text_block([str(text)], fi, hex_rgb(ink), align="left")
            row = Image.new("RGBA", (int(width - 120 * S), row_h), (0, 0, 0, 0))
            row.alpha_composite(dot, (0, (row_h - dot.height) // 2))
            row.alpha_composite(tx, (int(44 * S), (row_h - tx.height) // 2))
            layers.append((row, x0 + pad + int(70 * S), y0 + pad + int(tl.height + 80 * S + k * row_h),
                           max(s, float(t)), e, False))
        return layers
    raise SystemExit(f"Unknown graphic type: {kind}")


# ------------------------------------------------------------------ captions
def ts(t):
    cs = int(round(max(0.0, t) * 100))
    return f"{cs // 360000:d}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def captions_ass(words, cw, ch, C, path):
    if C.get("pos", "lower") == "none":
        open(path, "w").close()
        return 0
    size = int(C.get("size", 72) * cw / 1080)
    per = int(C.get("words", 3))
    base, hi = ass_color(C.get("color", "#FFFFFF")), ass_color(C.get("highlight", "#FFD23F"))
    pos = C.get("pos", "lower")
    align, margin = {"upper": (8, int(ch * 0.20)), "middle": (5, 0), "lower": (2, int(ch * 0.22))}.get(pos, (2, int(ch * 0.22)))
    upper = C.get("case") == "upper"

    def clean(w):
        w = w.replace("{", "").replace("}", "").replace("\\", "")
        w = w if w.endswith("?") or w.endswith("!") else w.rstrip(",.")
        return w.upper() if upper else w

    groups, cur = [], []
    for w in words:
        if cur and (len(cur) == per or w["start"] - cur[-1]["end"] > 0.35):
            groups.append(cur)
            cur = []
        cur.append(w)
        if w["text"][-1:] in ".?!,":
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    out = [f"""[Script Info]
ScriptType: v4.00+
PlayResX: {cw}
PlayResY: {ch}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{C.get('font', 'Arial')},{size},{base},{base},&H00101010&,&H78000000&,-1,0,0,0,100,100,1,0,1,{max(2, size // 22)},3,{align},70,70,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""]
    for gi, grp in enumerate(groups):
        g_end = grp[-1]["end"] + 0.25
        if gi + 1 < len(groups):
            g_end = min(g_end, groups[gi + 1][0]["start"])
        for k, w in enumerate(grp):
            st = w["start"]
            en = grp[k + 1]["start"] if k + 1 < len(grp) else g_end
            if en - st < 0.02:
                continue
            pop = "{\\fscx92\\fscy92\\t(0,90,\\fscx100\\fscy100)}" if k == 0 else ""
            txt = " ".join((f"{{\\c{hi}}}{clean(x['text'])}{{\\c{base}}}" if j == k else clean(x["text"]))
                           for j, x in enumerate(grp))
            out.append(f"Dialogue: 0,{ts(st)},{ts(en)},Cap,,0,0,0,,{pop}{txt}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(out)
    return len(groups)


# ------------------------------------------------------------------ sound
SR = 48000


class Bed:
    def __init__(self, dur):
        self.n = int((dur + 1) * SR)
        self.buf = array.array("f", [0.0]) * self.n
        self.rnd = random.Random(3)

    def add(self, t0, samples, gain):
        i0 = int(t0 * SR)
        for k, v in enumerate(samples):
            j = i0 + k
            if 0 <= j < self.n:
                self.buf[j] += v * gain

    def whoosh(self, dur=0.5):
        out, lp, lp2, n = [], 0.0, 0.0, int(dur * SR)
        for k in range(n):
            u = k / n
            cut_ = 0.02 + 0.16 * math.sin(math.pi * u)
            lp += cut_ * (self.rnd.uniform(-1, 1) - lp)
            lp2 += cut_ * (lp - lp2)
            out.append(lp2 * math.sin(math.pi * u) ** 2 * 3.2)
        return out

    @staticmethod
    def chime(freqs=(1318.5, 1975.5, 2637.0), dur=1.4):
        n = int(dur * SR)
        return [sum(math.sin(2 * math.pi * f * k / SR) * math.exp(-k / SR * (2.2 + j)) / (j + 1)
                    for j, f in enumerate(freqs)) * min(1, k / 120) * 0.5 for k in range(n)]

    @staticmethod
    def pop(f=880, dur=0.09):
        n = int(dur * SR)
        return [math.sin(2 * math.pi * (f + 500 * (1 - k / n)) * k / SR) * math.exp(-k / SR * 45) * min(1, k / 30)
                for k in range(n)]

    def write(self, path):
        peak = max(1e-6, max(abs(v) for v in self.buf))
        scale = min(1.0, 0.9 / peak)
        pcm = array.array("h", (int(max(-1, min(1, v * scale)) * 32767) for v in self.buf))
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SR)
            wf.writeframes(pcm.tobytes())


# ------------------------------------------------------------------ render
def resolve_times(graphics, words, total, hold):
    by_i = {w["i"]: w for w in words}
    out = []
    for g in graphics:
        g = dict(g)
        if "word" in g and "start" not in g:
            w = by_i.get(int(g["word"]))
            if not w:
                print(f"note: word {g['word']} was cut, skipping {g.get('type')} '{g.get('text') or g.get('title')}'")
                continue
            g["start"] = max(0.0, w["start"] - 0.05)
        if g.get("type") == "end" and "start" not in g:
            g["start"] = max(0.0, total - float(g.get("lead", 0.8)))
        g.setdefault("start", 0.0)
        if "end" not in g:
            g["end"] = total + hold if g.get("type") == "end" else g["start"] + float(g.get("dur", 2.2))
        g["end"] = min(float(g["end"]), total + hold)
        g["start"] = float(g["start"])
        if g["end"] - g["start"] > 0.2:
            out.append(g)
    # Centre cards (card, list, end) never overlap: an earlier one ends when the next begins.
    big = sorted((g for g in out if g.get("type") in ("card", "list", "end")), key=lambda g: g["start"])
    for a, b in zip(big, big[1:]):
        a["end"] = min(a["end"], b["start"])
    for g in out:
        items = g.get("items") or []
        if g.get("type") == "list" and items and not isinstance(items[0], (list, tuple)):
            step = max(0.4, (g["end"] - g["start"] - 0.9) / max(1, len(items)))
            g["items"] = [[t, g["start"] + 0.4 + k * step] for k, t in enumerate(items)]
    return [g for g in out if g["end"] - g["start"] > 0.2]


def render(project, draft=False, out=None):
    E = load(os.path.join(project, "edit.json"), {}) or {}
    A = os.path.join(project, "assets")
    C = load(os.path.join(A, "cut.json"))
    if not C or not os.path.exists(os.path.join(A, "cut.mp4")):
        cut(project)
        C = load(os.path.join(A, "cut.json"))
    cw, ch = C["canvas"]
    total = C["duration"]
    brand = {**EDIT_EXAMPLE["brand"], **(E.get("brand") or {})}
    has_end = any(g.get("type") == "end" for g in E.get("graphics") or [])
    hold = float(next((g.get("hold", 1.2) for g in E.get("graphics") or [] if g.get("type") == "end"), 0.0))
    work = os.path.join(A, "light")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)

    capcfg = {**EDIT_EXAMPLE["captions"], **(E.get("captions") or {})}
    ngroups = captions_ass(C["words"], cw, ch, capcfg, os.path.join(work, "captions.ass"))

    graphics = resolve_times(E.get("graphics") or [], C["words"], total, hold if has_end else 0.0)
    layers = []
    for g in graphics:
        layers += graphic_layers(g, cw, ch, brand, brand.get("font_file"))
    hero = sorted([(s, e) for (_, _, _, s, e, h) in layers if h])

    # Background blur behind hero cards, eased in and out (one gblur, driven by sendcmd).
    blur, ramp = 18, 0.35
    cmds = ["0.0 gblur@b sigma 0.01;"]
    for a, b in hero:
        for k in range(9):
            u = k / 8
            v = 3 * u * u - 2 * u ** 3
            cmds.append(f"{a + ramp * u:.3f} gblur@b sigma {max(0.01, blur * v):.2f};")
        for k in range(9):
            u = k / 8
            v = 3 * u * u - 2 * u ** 3
            cmds.append(f"{b - ramp + ramp * u:.3f} gblur@b sigma {max(0.01, blur * (1 - v)):.2f};")
    with open(os.path.join(work, "blur.cmd"), "w") as f:
        f.write("\n".join(cmds) + "\n")

    # Sound: pops on tags and list rows, whoosh into cards, chime on hook and end.
    full = total + (hold if has_end else 0.0)
    use_sfx = E.get("sfx", True)
    if use_sfx:
        bed = Bed(full)
        W1, CH, PP, PP2 = bed.whoosh(), bed.chime(), bed.pop(), bed.pop(1320, 0.07)
        for g in graphics:
            t = g["start"]
            if g["type"] in ("hook", "end"):
                bed.add(t, CH, 0.14)
            elif g["type"] in ("card", "list"):
                bed.add(max(0, t - 0.12), W1, 0.22)
            else:
                bed.add(t, PP, 0.10)
            for it in g.get("items") or []:
                if isinstance(it, (list, tuple)):
                    bed.add(float(it[1]) - 0.03, PP2, 0.06)
        bed.write(os.path.join(work, "sfx.wav"))

    inputs = ["-i", os.path.join("..", "cut.mp4")]
    fc = [f"[0:v]tpad=stop_mode=clone:stop_duration={hold if has_end else 0:.2f},"
          f"sendcmd=f=blur.cmd,gblur@b=sigma=0.01"]
    fc[-1] += ",ass=captions.ass[v0];" if ngroups else "[v0];"
    last = "v0"
    for k, (im, x, y, s, e, h) in enumerate(layers):
        name = f"g{k:02d}.png"
        im.save(os.path.join(work, name))
        dur = e - s
        fade = min(0.18, dur / 3)
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", name]
        idx = len([i for i in inputs if i == "-i"]) - 1
        fc.append(f"[{idx}:v]format=rgba,fade=t=in:st=0:d={fade:.3f}:alpha=1,"
                  f"fade=t=out:st={max(0, dur - fade):.3f}:d={fade:.3f}:alpha=1,"
                  f"setpts=PTS+{s:.3f}/TB[l{k}];")
        rise = int(40 * cw / 1080)
        fc.append(f"[{last}][l{k}]overlay=x={x}:y='{y}+{rise}*pow(max(0\\,1-(t-{s:.3f})/0.25)\\,2)':"
                  f"eof_action=pass:enable='between(t,{s:.3f},{e:.3f})'[o{k}];")
        last = f"o{k}"
    fc.append(f"[{last}]format=yuv420p[v];")
    audio = ["[0:a]apad[a0]"]
    mix = ["[a0]"]
    if use_sfx:
        inputs += ["-i", "sfx.wav"]
        idx = len([i for i in inputs if i == "-i"]) - 1
        audio.append(f"[{idx}:a]aresample=48000,pan=stereo|c0=c0|c1=c0[sfx]")
        mix.append("[sfx]")
    music = E.get("music")
    if music:
        mpath = music if os.path.isabs(music) else os.path.abspath(music)
        if os.path.exists(mpath):
            inputs += ["-stream_loop", "-1", "-i", mpath]
            idx = len([i for i in inputs if i == "-i"]) - 1
            vol = float(E.get("music_volume", 0.10))
            audio.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol},"
                         f"afade=t=out:st={max(0, full - 1.5):.3f}:d=1.5[mus]")
            mix.append("[mus]")
        else:
            print(f"note: music file not found, skipping: {music}")
    fc.append(";".join(audio) + ";")
    fc.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.95[a]")
    with open(os.path.join(work, "final.filter"), "w", encoding="utf-8") as f:
        f.write("".join(fc))

    renders = os.path.join(project, "renders")
    os.makedirs(renders, exist_ok=True)
    out = os.path.abspath(out or os.path.join(renders, os.path.basename(os.path.abspath(project)) + ("-draft" if draft else "") + ".mp4"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    q = ["-preset", "veryfast", "-crf", "22"] if draft else ["-preset", "medium", "-crf", "18"]
    run(["ffmpeg", "-y", "-loglevel", "error", *inputs, *fc_args("final.filter"),
         "-map", "[v]", "-map", "[a]", "-t", f"{full:.3f}", "-r", str(FPS), "-c:v", "libx264", *q,
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out], cwd=work)
    print(f"captions: {ngroups} phrases | graphics: {len(graphics)} ({len(layers)} layers) | "
          f"length {full:.1f}s")
    print(f"wrote {out}")
    return out


# ------------------------------------------------------------------ selftest
def selftest(out):
    tmp = tempfile.mkdtemp(prefix="light-test-")
    try:
        A = os.path.join(tmp, "assets")
        os.makedirs(A)
        # 9 s test clip: tone with a 1.4 s silent gap the cut should remove.
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=720x1280:r=30:d=9",
             "-f", "lavfi", "-i", "sine=f=330:r=48000:d=9",
             "-af", "volume='if(between(t,3.6,5.0),0,0.5)':eval=frame",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
             os.path.join(A, "raw.mp4")])
        names = "This is your light graphics test video made with Pillow".split()
        times = [0.2, 0.6, 1.0, 1.4, 2.0, 2.5, 3.0, 5.2, 5.9, 6.6]
        words = [{"text": t, "start": s, "end": s + 0.35} for t, s in zip(names, times)]
        words[-1]["text"] += "."
        save(os.path.join(A, "raw.json"), {"words": words})
        save(os.path.join(tmp, "edit.json"), {
            "keep": "all", "pace": "tight", "zoom": 1.08,
            "graphics": [{"type": "hook", "text": "Light graphics test", "start": 0.1, "end": 2.2},
                         {"type": "tag", "text": "Pillow", "word": 9, "dur": 1.0},
                         {"type": "end", "title": "Setup works", "sub": "ready to edit", "hold": 1.0}]})
        cut(tmp)
        render(tmp, draft=True, out=out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    w, h, d, a = probe(out)
    print(f"SELFTEST OK: {w}x{h}, {d:.1f}s, audio={'yes' if a else 'no'}")


def main(argv):
    if len(argv) < 2 or argv[0] not in ("cut", "render", "example", "selftest"):
        print(__doc__)
        return 1
    cmd, target = argv[0], argv[1]
    if cmd == "selftest":
        selftest(os.path.abspath(target))
    elif cmd == "example":
        p = os.path.join(target, "edit.json")
        if os.path.exists(p):
            sys.exit(f"{p} already exists")
        os.makedirs(target, exist_ok=True)
        save(p, EDIT_EXAMPLE)
        print("wrote", p)
    elif cmd == "cut":
        cut(target)
    else:
        out = argv[argv.index("--out") + 1] if "--out" in argv else None
        render(target, draft="--draft" in argv, out=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
