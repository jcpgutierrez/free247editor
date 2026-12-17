#!/usr/bin/env python3
"""Light graphics engine: ffmpeg + Pillow. Runs well on 8 GB computers.

The same steps as the hand-built edits it comes from: cut by word ranges, snap
every cut to a real silence so no syllable is clipped, tighten long pauses,
alternate a small punch-in zoom to hide jump cuts, word-by-word captions with
the spoken word highlighted, frame-by-frame motion graphics drawn with Pillow
(motion.py) and streamed straight into ffmpeg, synthesized sound effects, one
ffmpeg pass for the final video. No browser and no Node needed.

A project is a folder with:
  assets/raw.mp4    the source (any ffmpeg-readable file)
  assets/raw.json   word timings from tools/transcribe.mjs
  edit.json         your edit decisions (see EDIT_EXAMPLE below)

Commands (run from the free247editor folder):
  python tools/light/light.py cut <project>          -> assets/cut.mp4 + assets/cut.json
  python tools/light/light.py render <project> [--draft] [--out file.mp4]
  python tools/light/light.py example <project>      -> writes a starter edit.json
  python tools/light/light.py sheet <project> [video] -> contact sheet of every graphic
  python tools/light/light.py selftest <out.mp4>     -> renders a short test video

Times in "graphics" are on the CUT timeline in seconds, or give "word": N (the raw
word index from raw.json) and the graphic starts when that word is spoken. List
items, kinetic text and counters can be tied to words too (see EDIT_EXAMPLE).

Graphic types (float = small, sharp, top; hero = centred card, background blurs):
  hook       float  big title, words pop in one by one        text, kicker, hi
  tag        float  pill that pops in                         text, icon, side
  highlight  float  big line, marker sweeps behind a part     text, mark, style
  kinetic    float  the spoken words, each pops as it is said word, to, hi, case
  type       float  dark card, text types itself out          text
  counter    float  number counts up and lands                value, from, prefix, suffix, label
  progress   float  bar fills, percent counts with it         value, label
  icon       float  big icon badge spins in with a ring       icon, text
  card       hero   title + sub, words rise in                title, sub, icon
  list       hero   rows slide in as they are said            title, items, style
  end        hero   end card, button pulses, sparkles         title, sub, button, hold
counter, progress and icon become hero with "hero": true. Icons: see motion.ICONS.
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

import threading
import time
import queue

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    sys.exit("Pillow is missing. Run: python -m pip install Pillow")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion  # noqa: E402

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
        {"type": "hook", "text": "Big hook text here", "kicker": "watch this", "hi": ["hook"], "start": 0.1, "end": 2.8},
        {"type": "tag", "text": "Key word", "icon": "bolt", "word": 12, "dur": 2.0},
        {"type": "kinetic", "word": 15, "to": 20, "hi": [18]},
        {"type": "highlight", "text": "This is the one thing", "mark": "one thing", "style": "marker", "word": 22, "dur": 2.2},
        {"type": "card", "title": "The main point", "sub": "one short line", "icon": "bulb", "word": 26, "dur": 3.0},
        {"type": "counter", "value": 700000, "prefix": "₱", "suffix": "/mo", "label": "the goal", "word": 31, "dur": 2.6},
        {"type": "progress", "value": 80, "label": "Almost there", "word": 35, "dur": 2.4},
        {"type": "icon", "icon": "check", "text": "Done", "word": 38, "dur": 1.6},
        {"type": "type", "text": "typed out letter by letter", "word": 40, "dur": 2.6},
        {"type": "list", "title": "3 things", "word": 44, "dur": 4.5, "style": "check",
         "items": [{"text": "First", "word": 45}, {"text": "Second", "word": 48}, {"text": "Third", "word": 51}]},
        {"type": "end", "title": "Follow for more", "sub": "@yourname", "button": "Follow", "hold": 1.2},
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


def total_ram_gb():
    """Installed RAM in GB, or 0 if unknown (stdlib only, Mac / Windows / Linux).
    LIGHT_RAM_GB=8 pretends, to test the small-computer settings."""
    if os.environ.get("LIGHT_RAM_GB"):
        return float(os.environ["LIGHT_RAM_GB"])
    try:
        if sys.platform == "darwin":
            return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2 ** 30
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = MS()
            m.len = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.total / 2 ** 30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except Exception:
        return 0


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


# ------------------------------------------------------------------ captions
def ts(t):
    cs = int(round(max(0.0, t) * 100))
    return f"{cs // 360000:d}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def captions_ass(words, cw, ch, C, path, hide=()):
    """hide: (start, end) windows where a kinetic graphic already shows the words."""
    words = [w for w in words if not any(a - 0.05 <= w["start"] < b for a, b in hide)]
    if C.get("pos", "lower") == "none" or not words:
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

    @staticmethod
    def tone(f0, f1, dur, decay, gain=1.0):
        n, ph, out = int(dur * SR), 0.0, []
        for k in range(n):
            ph += 2 * math.pi * (f0 + (f1 - f0) * k / n) / SR
            out.append(math.sin(ph) * math.exp(-k / SR * decay) * min(1, k / 40) * gain)
        return out

    def click(self):
        n, lp, out = int(0.012 * SR), 0.0, []
        for k in range(n):
            lp += 0.5 * (self.rnd.uniform(-1, 1) - lp)
            out.append(lp * math.exp(-k / SR * 500) * 1.6)
        return out

    def sound(self, name):
        """Named, synthesized effects; built once per render."""
        if not hasattr(self, "_snd"):
            self._snd = {}
        if name not in self._snd:
            self._snd[name] = {
                "whoosh": lambda: self.whoosh(),
                "swish": lambda: self.whoosh(0.28),
                "chime": lambda: self.chime(),
                "ding": lambda: self.chime((1760.0, 2637.0), 0.6),
                "pop": lambda: self.pop(),
                "tick": lambda: self.pop(1500, 0.045),
                "click": lambda: self.click(),
                "rise": lambda: self.tone(420, 980, 0.55, 3.0, 0.5),
            }.get(name, lambda: self.pop())()
        return self._snd[name]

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
    """Turn word anchors into cut-timeline seconds and apply the two-tier rule: hero cards
    never overlap, floats come one at a time, and no float sits on top of a hero card."""
    by_i = {w["i"]: w for w in words}

    def word_t(i):
        w = by_i.get(int(i))
        return w["start"] if w else None

    def note(g, why):
        print(f"note: {why}, skipping {g.get('type')} '{g.get('text') or g.get('title') or ''}'")

    out = []
    for g in graphics:
        g = dict(g)
        kind = g["type"] = g.get("type", "tag")
        if "word" in g and "start" not in g:
            t = word_t(g["word"])
            if t is None:
                note(g, f"word {g['word']} was cut")
                continue
            g["start"] = max(0.0, t - 0.05)
        if kind == "end" and "start" not in g:
            g["start"] = max(0.0, total - float(g.get("lead", 0.8)))
        g["start"] = float(g.get("start", 0.0))
        if kind == "kinetic":
            if "word" not in g:
                note(g, "kinetic needs \"word\" (first spoken word) and \"to\" (last)")
                continue
            ws = [w for w in words if int(g["word"]) <= w["i"] <= int(g.get("to", g["word"]))]
            if not ws:
                note(g, "no kept words in that range")
                continue
            g.setdefault("end", ws[-1]["end"] + float(g.get("tail", 0.6)))
        if "end" not in g:
            g["end"] = total + hold if kind == "end" else g["start"] + float(g.get("dur", 2.2))
        g["end"] = min(float(g["end"]), total + hold)
        if kind == "list":
            items = []
            for it in g.get("items") or []:
                if isinstance(it, dict):
                    t = word_t(it["word"]) if "word" in it else it.get("t", it.get("start"))
                    items.append([str(it.get("text", "")), t])
                elif isinstance(it, (list, tuple)):
                    items.append([str(it[0]), float(it[1])])
                else:
                    items.append([str(it), None])
            # Items without a time follow the one before; order on screen is always list order.
            step = max(0.4, (g["end"] - g["start"] - 0.9) / max(1, len(items)))
            prev, fixed = None, []
            for txt, t in items:
                t = float(t) - 0.04 if t is not None else (prev + step if prev is not None else g["start"] + 0.45)
                t = max(t, prev + 0.15) if prev is not None else t
                fixed.append([txt, t])
                prev = t
            g["items"] = fixed
        if g["end"] - g["start"] > 0.2:
            out.append(g)

    heroes = sorted((g for g in out if motion.is_hero(g)), key=lambda g: g["start"])
    for a, b in zip(heroes, heroes[1:]):
        a["end"] = min(a["end"], b["start"])
    heroes = [g for g in heroes if g["end"] - g["start"] > 0.3]
    floats = []
    for g in sorted((g for g in out if not motion.is_hero(g)), key=lambda g: g["start"]):
        for h in heroes:
            if g["start"] < h["end"] and h["start"] < g["end"]:
                if g["start"] < h["start"]:
                    g["end"] = min(g["end"], h["start"])
                else:
                    g["start"] = h["end"] + 0.05
        if g["end"] - g["start"] >= 0.6:
            floats.append(g)
        else:
            note(g, "it would sit on top of a centre card")
    floats.sort(key=lambda g: g["start"])
    for a, b in zip(floats, floats[1:]):
        a["end"] = min(a["end"], b["start"])
    floats = [g for g in floats if g["end"] - g["start"] > 0.3]
    return sorted(heroes + floats, key=lambda g: g["start"])


def blur_windows(spans, gap=0.6):
    """Merge hero windows that nearly touch so the background stays blurred between them."""
    out = []
    for a, b in sorted(spans):
        if out and a - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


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
    full = total + (hold if has_end else 0.0)
    work = os.path.join(A, "light")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)

    graphics = resolve_times(E.get("graphics") or [], C["words"], total, hold if has_end else 0.0)
    fonts = motion.Fonts(brand.get("font_file"), brand.get("body_font_file"))
    els = motion.build(graphics, motion.Ctx(cw, ch, brand, fonts, C["words"]))
    save(os.path.join(work, "graphics.json"), graphics)

    capcfg = {**EDIT_EXAMPLE["captions"], **(E.get("captions") or {})}
    hide = [(e.start, e.end) for e in els if e.kind == "kinetic"]
    ngroups = captions_ass(C["words"], cw, ch, capcfg, os.path.join(work, "captions.ass"), hide)

    # Background blur behind hero cards, eased in and out (one gblur, driven by sendcmd).
    blur, ramp = 18, 0.35
    cmds = ["0.0 gblur@b sigma 0.01;"]
    for a, b in blur_windows([(e.start, e.end) for e in els if e.hero]):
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

    # Sound: every element lists its own cues (pops, ticks, whooshes, chimes).
    use_sfx = E.get("sfx", True)
    if use_sfx:
        bed = Bed(full)
        for e in els:
            for t, name, gain in e.cues():
                bed.add(max(0.0, t), bed.sound(name), gain)
        bed.write(os.path.join(work, "sfx.wav"))

    # Input 1 is the graphics, drawn frame by frame and piped in as raw RGBA.
    inputs = ["-i", os.path.join("..", "cut.mp4"),
              "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{cw}x{ch}", "-framerate", str(FPS),
              "-i", "pipe:0"]    # no -thread_queue_size here: ffmpeg 9.1 refuses it on an input
    fc = [f"[0:v]tpad=stop_mode=clone:stop_duration={hold if has_end else 0:.2f},"
          f"sendcmd=f=blur.cmd,gblur@b=sigma=0.01" + (",ass=captions.ass" if ngroups else "") + "[v0];",
          "[v0][1:v]overlay=0:0:eof_action=pass,format=yuv420p[v];"]
    audio = ["[0:a]apad[a0]"]
    mix = ["[a0]"]
    if use_sfx:
        inputs += ["-i", "sfx.wav"]
        audio.append("[2:a]aresample=48000,pan=stereo|c0=c0|c1=c0[sfx]")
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
    # The encoder holds frames in flight per thread and for look-ahead: on computers under 12 GB
    # cap both (about 1.4 GB peak for ffmpeg instead of 2+ GB). LIGHT_THREADS=n overrides.
    ram = total_ram_gb()
    small = bool(ram) and ram < 12
    threads = int(os.environ.get("LIGHT_THREADS") or (min(6, os.cpu_count() or 4) if small else 0))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", *inputs, *fc_args("final.filter"),
           "-map", "[v]", "-map", "[a]", "-t", f"{full:.3f}", "-r", str(FPS), "-c:v", "libx264", *q,
           *(["-threads", str(threads)] if threads else []),
           *(["-x264-params", "rc-lookahead=20"] if small else []),
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
    n_frames = int(math.ceil(full * FPS))
    t0 = time.time()
    with open(os.path.join(work, "ffmpeg.log"), "w+b") as log:
        proc = subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log)
        frames = queue.Queue(maxsize=4)   # a few frames in flight, never the whole track
        broken = []

        def pump():
            while True:
                b = frames.get()
                if b is None:
                    return
                if not broken:
                    try:
                        proc.stdin.write(b)
                    except (BrokenPipeError, OSError):
                        broken.append(1)

        th = threading.Thread(target=pump, daemon=True)
        th.start()
        drawn, reused, empty = motion.stream(els, cw, ch, n_frames, FPS, frames.put)
        frames.put(None)
        th.join()
        try:
            proc.stdin.close()
        except OSError:
            pass
        rc = proc.wait()
        if rc != 0:
            log.seek(0)
            tail = "\n".join(log.read().decode("utf-8", "replace").strip().splitlines()[-12:])
            sys.exit(f"ffmpeg failed:\n{tail}")
    save(os.path.join(work, "last.json"), {"out": out})
    print(f"captions: {ngroups} phrases | graphics: {len(els)} | frames: {drawn} drawn, {reused} held, "
          f"{empty} empty | {time.time() - t0:.1f}s | length {full:.1f}s")
    print(f"wrote {out}")
    return out


# ------------------------------------------------------------------ contact sheet
def sheet(project, video=None):
    """Two frames per graphic (arriving, settled) in one image, to check every graphic fast."""
    import io
    work = os.path.join(project, "assets", "light")
    G = load(os.path.join(work, "graphics.json"))
    video = video or (load(os.path.join(work, "last.json")) or {}).get("out")
    if not G or not video or not os.path.exists(video):
        sys.exit("Render first: light.py render <project>")
    shots = []
    for g in G:
        s, e = g["start"], g["end"]
        label = f"{g['type']} {g.get('text') or g.get('title') or ''}"[:28]
        shots.append((s + 0.18, label + " (in)"))
        shots.append((max(s + 0.5, e - 0.45), label))
    tw, cols = 240, 6
    thumbs = []
    for t, label in shots:
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1",
                            "-vf", f"scale={tw}:-2", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
        if r.returncode == 0 and r.stdout:
            thumbs.append((Image.open(io.BytesIO(r.stdout)).convert("RGB"), f"{t:.1f}s {label}"))
    if not thumbs:
        sys.exit("No frames could be read from " + video)
    th = thumbs[0][0].height
    f = motion.Fonts().get("body", 15)
    rows = (len(thumbs) + cols - 1) // cols
    im = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + 30) + 8), (24, 24, 24))
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    for k, (t_im, label) in enumerate(thumbs):
        x, y = 8 + (k % cols) * (tw + 8), 8 + (k // cols) * (th + 30)
        im.paste(t_im, (x, y))
        d.text((x + 2, y + th + 6), label, font=f, fill=(235, 235, 235))
    out = os.path.splitext(video)[0] + "-sheet.jpg"
    im.save(out, quality=88)
    print(f"wrote {out} ({len(thumbs)} frames)")
    return out


# ------------------------------------------------------------------ selftest
def selftest(out):
    tmp = tempfile.mkdtemp(prefix="light-test-")
    try:
        A = os.path.join(tmp, "assets")
        os.makedirs(A)
        # 14 s test clip: tone with a 1.4 s silent gap the cut should remove.
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=720x1280:r=30:d=14",
             "-f", "lavfi", "-i", "sine=f=330:r=48000:d=14",
             "-af", "volume='if(between(t,3.6,5.0),0,0.5)':eval=frame",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
             os.path.join(A, "raw.mp4")])
        names = ("This is your light graphics test video made with Pillow and it counts "
                 "to one hundred then lists three things first second third done").split()
        times = [0.2, 0.6, 1.0, 1.4, 2.0, 2.5, 3.0, 5.2, 5.6, 5.9, 6.3, 6.6, 7.0, 7.3, 7.6, 8.0,
                 8.8, 9.1, 9.5, 10.0, 10.6, 11.2, 12.4]
        words = [{"text": t, "start": s, "end": s + 0.3} for t, s in zip(names, times)]
        words[-1]["text"] += "."
        save(os.path.join(A, "raw.json"), {"words": words})
        save(os.path.join(tmp, "edit.json"), {
            "keep": "all", "pace": "tight", "zoom": 1.08,
            "graphics": [{"type": "hook", "text": "Light graphics test", "kicker": "selftest", "start": 0.1, "end": 2.0},
                         {"type": "kinetic", "word": 2, "to": 6, "hi": [5]},
                         {"type": "tag", "text": "Pillow", "icon": "bolt", "word": 9, "dur": 1.0},
                         {"type": "counter", "value": 100, "label": "counts", "word": 12, "dur": 2.0},
                         {"type": "list", "title": "Three things", "word": 17, "dur": 3.2,
                          "items": [{"text": "First", "word": 19}, {"text": "Second", "word": 20},
                                    {"text": "Third", "word": 21}]},
                         {"type": "end", "title": "Setup works", "sub": "ready to edit", "hold": 1.0}]})
        cut(tmp)
        render(tmp, draft=True, out=out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    w, h, d, a = probe(out)
    print(f"SELFTEST OK: {w}x{h}, {d:.1f}s, audio={'yes' if a else 'no'}")


def main(argv):
    if len(argv) < 2 or argv[0] not in ("cut", "render", "example", "selftest", "sheet"):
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
    elif cmd == "sheet":
        sheet(target, argv[2] if len(argv) > 2 else None)
    else:
        out = argv[argv.index("--out") + 1] if "--out" in argv else None
        render(target, draft="--draft" in argv, out=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
