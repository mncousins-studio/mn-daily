"""Original Subscribe/Like/Bell animation, drawn here with PIL (generated, no third-party material).
Writes assets/cta_original.mov (RGBA, 700x240, 30 fps, 6 s seamless loop, no audio)."""
import math, subprocess, shutil, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

FONT = sys.argv[1]
W, H, S, FPS, DUR = 700, 240, 3, 30, 6.0
RED, GREY, BLUE, INK = (230, 33, 23), (96, 96, 96), (24, 119, 242), (60, 60, 60)
f_btn = ImageFont.truetype(FONT, 46 * S, layout_engine=ImageFont.Layout.RAQM)


def ease(x): x = max(0, min(1, x)); return x * x * (3 - 2 * x)
def seg(t, a, b): return ease((t - a) / (b - a))


def thumb(d, cx, cy, sz, col, fill, up=True):
    s = sz / 100.0
    def P(pts):
        out = []
        for x, y in pts:
            y = y if up else -y
            out.append(((cx + x * s) * S, (cy + y * s) * S))
        return out
    body = [(-8, -4), (6, -4), (14, -34), (22, -42), (30, -34), (26, -12), (46, -12), (50, -4), (46, 22), (40, 34), (-8, 34)]
    d.polygon(P(body), fill=col if fill else None, outline=col, width=int(5 * s * S) or 1)
    d.polygon(P([(-40, -4), (-14, -4), (-14, 34), (-40, 34)]), fill=col if fill else None, outline=col, width=int(5 * s * S) or 1)


def bell(img, cx, cy, sz, col, ang, ring):
    layer = Image.new("RGBA", (200 * S, 200 * S), (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
    s = sz / 100.0 * S; c = 100 * S
    d.pieslice((c - 34 * s, c - 46 * s, c + 34 * s, c + 22 * s), 180, 360, fill=col)
    d.polygon([(c - 34 * s, c - 12 * s), (c + 34 * s, c - 12 * s), (c + 44 * s, c + 26 * s), (c - 44 * s, c + 26 * s)], fill=col)
    d.ellipse((c - 11 * s, c + 22 * s, c + 11 * s, c + 44 * s), fill=col)
    d.ellipse((c - 7 * s, c - 56 * s, c + 7 * s, c - 42 * s), fill=col)
    layer = layer.rotate(ang, resample=Image.BICUBIC, center=(c, c - 50 * s))
    img.alpha_composite(layer, (int(cx * S - 100 * S), int(cy * S - 100 * S)))
    if ring > 0:
        d2 = ImageDraw.Draw(img)
        for k, sg in ((1, 1), (1, -1)):
            for r in (62, 78):
                a = 255 if ring > 0.2 else int(255 * ring / 0.2)
                bb = (cx * S - r * sz / 100 * S, cy * S - r * sz / 100 * S, cx * S + r * sz / 100 * S, cy * S + r * sz / 100 * S)
                d2.arc(bb, 330 if sg > 0 else 150, 30 if sg > 0 else 210, fill=col[:3] + (a // (1 if r == 62 else 2),), width=5 * S)


def frame(t):
    img = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((30 * S, 50 * S, 670 * S, 200 * S), 75 * S, fill=(0, 0, 0, 90))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(7 * S)))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((30 * S, 40 * S, 670 * S, 190 * S), 75 * S, fill=(246, 246, 246, 255))
    # like: pressed at 0.6 s (blue fill + bounce)
    liked = t > 0.75
    bounce = 1 + 0.25 * math.sin(math.pi * seg(t, 0.6, 1.1)) if 0.6 < t < 1.1 else 1
    thumb(d, 112, 118, 62 * bounce, BLUE if liked else INK, liked, True)
    d.line((70 * S, 172 * S, 160 * S, 172 * S), fill=(BLUE if liked else (200, 200, 200)) + (255,), width=4 * S)
    thumb(d, 205, 112, 56, INK, False, False)
    # subscribe button pressed at 1.9 s
    sub = t > 2.05
    press = 1 - 0.07 * math.sin(math.pi * seg(t, 1.85, 2.15)) if 1.85 < t < 2.15 else 1
    txt = "تم الاشتراك" if sub else "اشترك"
    bw = 250 if sub else 190
    cx, cy = 400, 115
    bx0, by0, bx1, by1 = cx - bw / 2 * press, cy - 38 * press, cx + bw / 2 * press, cy + 38 * press
    d.rounded_rectangle((bx0 * S, by0 * S, bx1 * S, by1 * S), 12 * S, fill=(GREY if sub else RED) + (255,))
    fs = ImageFont.truetype(FONT, int(42 * S * press), layout_engine=ImageFont.Layout.RAQM)
    d.text((cx * S, cy * S), txt, font=fs, fill=(255, 255, 255, 255), anchor="mm", language="ar")
    # bell: clicked at 3.4 s, rings until 5.2 s
    bx = 600 if not sub else 610
    ringing = 3.45 < t < 5.2
    ang = 0
    if ringing:
        k = (t - 3.45); ang = 22 * math.sin(k * 24) * max(0, 1 - k / 1.8)
    bell(img, bx, 122, 52, (BLUE if ringing or t >= 5.2 else GREY) + (255,), ang, seg(t, 3.45, 3.7) * (1 - seg(t, 4.8, 5.2)) if ringing else 0)
    # cursor
    pts = [(0.0, 330, 260), (0.5, 120, 150), (1.2, 122, 150), (1.7, 395, 140), (2.5, 400, 140), (3.1, 600, 150), (3.9, 605, 150), (4.6, 640, 270)]
    for (t0, x0, y0), (t1, x1, y1) in zip(pts, pts[1:]):
        if t0 <= t <= t1:
            u = ease((t - t0) / (t1 - t0)); mx, my = x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
            cur = [(0, 0), (0, 34), (9, 26), (15, 40), (22, 37), (16, 24), (28, 24)]
            d.polygon([((mx + x) * S, (my + y) * S) for x, y in cur], fill=(0, 0, 0, 255), outline=(255, 255, 255, 255))
            break
    # seamless loop: fade out at the end, fade in at the start
    a = min(1, t / 0.25) * min(1, (DUR - t) / 0.25)
    if a < 1:
        r, g, b, al = img.split(); img.putalpha(al.point(lambda v: int(v * a)))
    return img.resize((W, H), Image.LANCZOS)


out = Path("/tmp/cta_frames"); shutil.rmtree(out, ignore_errors=True); out.mkdir()
n = int(DUR * FPS)
for i in range(n):
    frame(i / FPS).save(out / f"{i:04d}.png")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(out / "%04d.png"), "-c:v", "qtrle", "-pix_fmt", "argb", "assets/cta_original.mov"], check=True)
print("ok", n)
