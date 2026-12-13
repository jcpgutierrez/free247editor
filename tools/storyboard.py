"""Storyboard before render: one PNG of the plan, so the user picks before anything renders.

    .venv/bin/python tools/storyboard.py <plan.json> [out.png]

plan.json:
{
  "video": "kit/video-projects/x/assets/cut.mp4",   # frames are pulled from here
  "title": "1022 · RC drift review",
  "beats": [                                         # key moments, in order
    {"t": 1.2, "label": "Hook", "codes": "H4", "note": "WLTOYS 284191 / DRIFT SETUP",
     "overlay": "optional/mock.png"}                 # optional RGBA PNG laid over the frame
  ],
  "options": [                                       # 2-3 directions to choose from
    {"name": "A", "preset": "Affi Product Review", "codes": "H4 · C2 · L3 · B9 · E2",
     "note": "Fast, product-first", "still": "optional/mock.png or a timestamp"}
  ]
}

Light on memory: one ffmpeg call per frame (single-frame seek), thumbnails only.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

TW, TH = 270, 480          # thumbnail size (9:16)
PAD, GAP = 40, 24
COLS = 5
BG, CARD, FG, DIM, ACCENT = (17, 18, 22), (30, 32, 38), (240, 240, 242), (150, 153, 162), (255, 214, 10)
AVENIR = "/System/Library/Fonts/Avenir Next.ttc"


def font(size, index=0):
    try:
        return ImageFont.truetype(AVENIR, size, index=index)
    except OSError:
        return ImageFont.load_default()


def grab(video, t, tmp):
    out = Path(tmp) / f"f_{t:.3f}.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", video, "-frames:v", "1",
                    "-vf", f"scale={TW * 2}:{TH * 2}", "-q:v", "3", str(out)], check=True)
    return Image.open(out).convert("RGBA")


def thumb(img, overlay=None):
    img = img.resize((TW * 2, TH * 2))
    if overlay:
        img.alpha_composite(Image.open(overlay).convert("RGBA").resize(img.size))
    return img.resize((TW, TH), Image.LANCZOS)


def wrap(text, f, width):
    words, lines, line = text.split(), [], ""
    for w in words:
        trial = f"{line} {w}".strip()
        if f.getlength(trial) <= width:
            line = trial
        else:
            lines.append(line)
            line = w
    return lines + [line] if line else lines


def tile(sheet, d, x, y, img, top, mid, note):
    sheet.paste(img.convert("RGB"), (x, y))
    d.text((x, y + TH + 12), top, font=font(24, 0), fill=ACCENT)
    d.text((x, y + TH + 44), mid, font=font(22, 5), fill=FG)
    for i, line in enumerate(wrap(note, font(20, 7), TW)[:3]):
        d.text((x, y + TH + 74 + i * 26), line, font=font(20, 7), fill=DIM)


def main(plan_path, out_path=None):
    plan = json.loads(Path(plan_path).read_text())
    video = plan["video"]
    beats, options = plan.get("beats", []), plan.get("options", [])
    out_path = out_path or str(Path(plan_path).with_name("storyboard.png"))

    cell_h = TH + 160
    beat_rows = -(-len(beats) // COLS)
    width = PAD * 2 + COLS * TW + (COLS - 1) * GAP
    height = PAD + 90 + beat_rows * (cell_h + GAP) + (90 + cell_h if options else 0) + PAD
    sheet = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(sheet)
    d.text((PAD, PAD), plan.get("title", "Storyboard"), font=font(44, 0), fill=FG)
    d.text((PAD, PAD + 54), "Key moments · codes from the Style Menu", font=font(22, 7), fill=DIM)

    with tempfile.TemporaryDirectory() as tmp:
        y0 = PAD + 100
        for i, b in enumerate(beats):
            x = PAD + (i % COLS) * (TW + GAP)
            y = y0 + (i // COLS) * (cell_h + GAP)
            img = thumb(grab(video, b["t"], tmp), b.get("overlay"))
            tile(sheet, d, x, y, img, f'{b["t"]:.1f}s · {b.get("codes", "")}', b.get("label", ""), b.get("note", ""))

        if options:
            y = y0 + beat_rows * (cell_h + GAP)
            d.line((PAD, y, width - PAD, y), fill=CARD, width=2)
            d.text((PAD, y + 24), "Options · reply with a letter", font=font(32, 0), fill=FG)
            for i, o in enumerate(options[:COLS]):
                x = PAD + i * (TW + GAP)
                still = o.get("still", beats[0]["t"] if beats else 0)
                img = (Image.open(still).convert("RGBA") if isinstance(still, str) else grab(video, still, tmp))
                img = thumb(img)
                tile(sheet, d, x, y + 90, img, f'Option {o["name"]}', o.get("preset", ""),
                     f'{o.get("codes", "")}. {o.get("note", "")}')

    sheet.save(out_path)
    print(out_path)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(*sys.argv[1:3])
