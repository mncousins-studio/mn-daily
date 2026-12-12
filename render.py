"""Render from timeline.json: images per line (Ken Burns, never static), SFX, ambience low,
karaoke ASS subs (Almarai, bottom, fixed, one line, word turns red), intro + outro."""
import json, subprocess, sys
from pathlib import Path
from common import OUT, load_json

import os
W, H, FPS = (1080, 1920, 30) if os.environ.get("VERTICAL") else (1920, 1080, 30)
STYLE = os.environ.get("STYLE", "case_file")  # case_file | classic
# case_file rules (Majed): images stay fully clear (text never covers an image), no transition SFX.
# The image sits in the top zone HI; stamp and subtitle strips live in the clean paper zone below it.
STORY_SFX = {"door_knock", "footsteps", "thud"}  # allowlist: only story sounds play; every caption/text/UI tick is dropped
UI_SFX = {"whoosh", "swoosh", "stamp", "pop", "ding", "transition", "text"}  # tonal UI sounds: banned in every style
HI = int(H * (0.62 if H > W else 0.70))
tl = load_json(OUT / "timeline.json")
FULLBLEED = os.environ.get("DUBA_FULLBLEED") == "1"
if FULLBLEED and (H >= W or tl.get("story") != "duba-fires-1370h" or STYLE != "case_file"):
    sys.exit("Duba layout requires the Duba story and landscape case-file format")
ASSETS = Path("assets")  # intro.mp4, outro.mp4, ambience.wav (all listed in provenance)


def ass_time(t):
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def speech_bounds(path, total):
    """(onset, end) of actual speech inside a TTS wav via silencedetect, so words never show early."""
    import re
    p = subprocess.run(["ffmpeg", "-i", str(path), "-af", "silencedetect=noise=-38dB:d=0.06", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", p)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", p)]
    onset = ends[0] if starts and starts[0] < 0.05 and ends else 0.0
    end = total
    if starts and (not ends or starts[-1] > (ends[-1] if ends else 0)):
        end = starts[-1]
    return onset, max(end, onset + 0.2)


def build_stamp(text):
    """Red stamp for this story's classification, one short line, auto-sized so it always fits (never clipped)."""
    from PIL import Image, ImageDraw, ImageFont
    fpth = "assets/fonts/Tajawal-Black.ttf"
    limit = 1700 if H > W else 5200
    size = 120
    while True:
        f = ImageFont.truetype(fpth, size, layout_engine=ImageFont.Layout.RAQM)
        x0, y0, x1, y1 = ImageDraw.Draw(Image.new("RGB", (10, 10))).textbbox((0, 0), text, font=f, language="ar")
        pad = size // 3
        if (x1 - x0) + 2 * pad + 20 <= limit or size <= 40:
            break
        size -= 6
    tw, th = x1 - x0, y1 - y0
    bw, bh = tw + 2 * pad, th + 2 * pad
    st = Image.new("RGBA", (bw + 20, bh + 20), (0, 0, 0, 0)); d = ImageDraw.Draw(st)
    d.rectangle((6, 6, bw + 14, bh + 14), outline=(205, 45, 30, 255), width=10)
    d.text((10 + pad - x0, 10 + pad - y0), text, font=f, fill=(205, 45, 30, 255), language="ar")
    p = OUT / "stamp.png"
    st.rotate(6, expand=True, resample=Image.BICUBIC).save(p)
    return str(p)


def build_ass():
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\n\n[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,"
            "Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,"
            "MarginL,MarginR,MarginV,Encoding\n"
            + ("Style: A,Tajawal Black,%d,&H00101010,&H00101010,&H00CDE6F0,&H00CDE6F0,0,0,0,0,100,100,0,0,3,8,0,2,60,60,%d,1\n" % ((34, 55) if H > W else (24, 14))
               if STYLE == "case_file" else "")
            # Primary = not yet spoken (white), Secondary = spoken (red). \k fills Secondary->Primary,
            # so swap: Primary red, Secondary white and use \kf reversed via colour order below.
            + ("Style: K,Tajawal Black,60,&H000000FF,&H00101010,&H00CDE6F0,&H00CDE6F0,0,0,0,0,100,100,0,0,3,14,0,2,60,60,%d,1\n\n" % (150 if H > W else 70)
               if STYLE == "case_file" else
               "Style: K,Almarai,64,&H000000FF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,4,1,2,60,60,70,1\n\n") +
            "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    if FULLBLEED:
        head = head.replace("0,2,60,60,70,1", "0,2,60,60,54,1")
    ev = []
    for ln in tl["lines"]:
        words = ln["text"].split()
        onset, end = speech_bounds(OUT / "audio" / f"{ln['i']:04d}.wav", ln["dur"])
        # chunks: one line only (<= 26 chars, <= 6 words); the next chunk replaces it, nothing upcoming is shown
        chunks, cur = [], []
        for w in words:
            if cur and (len(" ".join(cur + [w])) > 26 or len(cur) >= 6):
                chunks.append(cur); cur = []
            cur.append(w)
        if cur:
            chunks.append(cur)
        # word time proportional to its letters, inside the real speech span
        letters = [max(1, len(w.strip("،.؟!,:؛"))) for w in words]
        span = end - onset
        unit = span / sum(letters)
        t = ln["start"] + onset
        wi = 0
        for c in chunks:
            for j in range(len(c)):
                dur_w = letters[wi] * unit
                dk, rd = "{\\c&H101010&}", "{\\c&H0000FF&}"
                # libass lays style runs out left-to-right (inside a run bidi works). Arabic reads right to left,
                # so the newest word comes first (leftmost), then the earlier words.
                # progressive reveal: only words already spoken are shown (newest word red, at the left end)
                runs = [(c[j], rd), (" ".join(c[:j]), dk)]
                txt = " ".join(f"{col}\u202b{s}\u202c" for s, col in runs if s)  # RLE..PDF keeps trailing punctuation (، .) on the correct side of each Arabic run
                # captions are burned into the body only (the end card is appended after) and always cleared 0.3 s early
                if t < tl["total"] - 0.3:
                    ev.append(f"Dialogue: 0,{ass_time(t)},{ass_time(min(t + dur_w, tl['total'] - 0.3))},K,,0,0,0,,{txt}")
                t += dur_w; wi += 1
    if STYLE == "case_file":  # attribution strip: always on for the whole body, separate from the stamp
        ev.append(f"Dialogue: 0,{ass_time(0)},{ass_time(tl['total'] - 0.3)},A,,0,0,0,,بحسب روايتهم")
    (OUT / "subs.ass").write_text(head + "\n".join(ev), encoding="utf-8")


def _variation():
    p = OUT / "variation.json"
    return json.loads(p.read_text()) if p.exists() else {}


VAR = _variation()
ZEXPR = {"in_fast": "min(zoom+0.0010,1.22)", "out_slow": "if(eq(on,1),1.15,max(zoom-0.0006,1.0))"}.get(
    VAR.get("zoom"), "min(zoom+0.0006,1.15)")


def segment_clip(i, ln, extra=0.0):
    """One visual per line (min 4s: lines shorter than 4s reuse next image via image field)."""
    d = ln["dur"] + ln["pause"] + extra
    img = ln.get("image")
    out = OUT / f"seg{i:04d}.mp4"
    frames = int(d * FPS)
    paper = "assets/images/paper_v.jpg" if H > W else "assets/images/default.jpg"
    if FULLBLEED:
        if not img:
            sys.exit("Duba layout requires a story image in each scene")
        # Centered cover crop; vary direction per cut. Keep moving throughout the shot.
        step = f"min(on/{max(1, frames-1)},1)"
        travel = f"(0.5-0.5*cos(PI*{step}))"
        motion = travel if i % 2 == 0 else f"(1-{travel})"
        z = f"zoompan=z='1.015+0.070*{motion}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={W}x{H}:fps={FPS}"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", img, "-vf",
                        f"scale=2560:1440:force_original_aspect_ratio=increase,crop=2560:1440,setsar=1,{z},format=yuv420p",
                        "-t", str(d), "-an", str(out)], check=True)
        return out
    if STYLE == "case_file" and img:
        # landscape: the whole 16:9 picture is shown (never cropped), centred in the image zone on the paper
        fw = (int(HI * 16 / 9) // 2 * 2) if H <= W else W
        zx = (W - fw) // 2
        z = f"zoompan=z='{ZEXPR}':d={frames}:s={fw}x{HI}:fps={FPS}"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", paper, "-i", img, "-filter_complex",
                        f"[0:v]scale={W}:{H},setsar=1,fps={FPS}[p];[1:v]scale=2400:-1,{z},setsar=1[z];[p][z]overlay={zx}:0,format=yuv420p",
                        "-t", str(d), "-an", str(out)], check=True)
        return out
    img = img or paper
    z = f"zoompan=z='{ZEXPR}':d={frames}:s={W}x{H}:fps={FPS}"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", img, "-vf",
                    f"scale=2400:-1,{z},format=yuv420p", "-t", str(d), "-an", str(out)], check=True)
    return out


def main():
    build_ass()
    # Scenes: a new scene starts when the image changes (or line has "transition"). Between scenes we use a
    # free ffmpeg xfade transition inspired by the reference style (fadeblack, hblur whip, fadewhite,
    # dissolve, horzclose = TV-off slit, zoomin). Cuts inside a scene are hard cuts.
    T = 0.4
    order = ["fadeblack", "hblur", "fadewhite", "dissolve", "horzclose", "zoomin", "fadeblack", "wipeleft"]
    sh = VAR.get("transition_shift", 0) % len(order)
    order = order[sh:] + order[:sh]
    if VAR.get("transition_dir") == "rev":
        order = order[::-1]
    scenes, cur, prev_img = [], [], None
    for i, ln in enumerate(tl["lines"]):
        img = ln.get("image")
        if cur and (ln.get("transition") or (img and img != prev_img)):
            scenes.append(cur); cur = []
        cur.append(i); prev_img = img or prev_img
    scenes.append(cur)
    scene_files, scene_len, scene_tr = [], [], []
    for sk, idxs in enumerate(scenes):
        last = sk == len(scenes) - 1
        # one continuous clip per scene (the picture keeps one slow zoom while several lines are spoken)
        first = tl["lines"][idxs[0]]
        whole = {"image": first.get("image"), "dur": sum(tl["lines"][i]["dur"] + tl["lines"][i]["pause"] for i in idxs), "pause": 0}
        clips = [segment_clip(idxs[0], whole, extra=(0.0 if last else T))]
        lst = OUT / f"scene{sk}.txt"
        lst.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
        sf = OUT / f"scene{sk}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(sf)], check=True)
        scene_files.append(sf)
        scene_len.append(sum(tl["lines"][i]["dur"] + tl["lines"][i]["pause"] for i in idxs) + (0 if last else T))
        scene_tr.append(tl["lines"][idxs[0]].get("transition") or order[sk % len(order)])
    video = OUT / "body_video.mp4"
    if len(scene_files) == 1:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(scene_files[0]), "-c", "copy", str(video)], check=True)
    else:
        ins, fl, run, label = [], [], scene_len[0], "[0:v]"
        for k in range(1, len(scene_files)):
            ins += ["-i", str(scene_files[k])]
            out = f"[x{k}]"
            fl.append(f"{label}[{k}:v]xfade=transition={scene_tr[k]}:duration={T}:offset={run - T:.3f}{out}")
            run += scene_len[k] - T; label = out
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(scene_files[0]), *ins, "-filter_complex", ";".join(fl),
                        "-map", label, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(video)], check=True)
    # narration track with pauses, SFX at line start, ambience at -26 dB
    inputs, filt, mix = [], [], []
    k = 0
    for ln in tl["lines"]:
        inputs += ["-i", str(OUT / "audio" / f"{ln['i']:04d}.wav")]
        ms = int(ln["start"] * 1000)
        filt.append(f"[{k}:a]adelay={ms}|{ms}[n{k}]"); mix.append(f"[n{k}]"); k += 1
        if ln.get("sfx") in STORY_SFX:  # story SFX stay; caption/transition sounds never play
            inputs += ["-i", f"assets/sfx/{ln['sfx']}.wav"]
            filt.append(f"[{k}:a]adelay={ms}|{ms},volume=0.6[n{k}]"); mix.append(f"[n{k}]"); k += 1
    inputs += ["-stream_loop", "-1", "-i", str(ASSETS / "ambience.wav")]
    filt.append(f"[{k}:a]volume=0.05[amb]"); mix.append("[amb]")
    filt.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=longest,"
                f"atrim=0:{tl['total']:.2f}[a]")
    audio = OUT / "mix.m4a"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt),
                    "-map", "[a]", "-c:a", "aac", str(audio)], check=True)
    body = OUT / "body.mp4"
    cf = STYLE == "case_file"
    cta_file = next((p for p in ("assets/cta_green.mp4", "assets/cta_original.mov") if Path(p).exists()), None)  # green clip = review copies only
    cta = cf and os.environ.get("CTA_OVERLAY", "1") == "1" and cta_file is not None
    fc = f"[0:v]ass={OUT/'subs.ass'}:fontsdir=assets/fonts[s0]"
    last = "[s0]"
    if cf:  # red "real story" stamp for the first 3.5 s (label required on every real-event story)
        stamp_x, stamp_y = ("38", 42) if FULLBLEED else ("(W-w)/2", HI + 20)
        fc += f";[1:v]scale=iw*{(W/1920) if H > W else 0.36 if FULLBLEED else 0.3:.3f}:-1[st];{last}[st]overlay={stamp_x}:{stamp_y}:enable='between(t,0.3,3.8)'[s1]"
        last = "[s1]"
    inputs = ["-i", str(video), "-i", build_stamp(tl["stamp_text"]) if cf else "assets/images/stamp_real.png", "-i", str(audio)]
    if FULLBLEED:
        if cta_file != "assets/cta_original.mov" or not cta:
            sys.exit("Duba layout requires the original muted CTA")
        from PIL import Image, ImageDraw
        logo = Image.open(ASSETS / "logo.png").convert("RGBA")
        logo = logo.resize((160, 160), Image.Resampling.LANCZOS)
        mask = Image.new("L", logo.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 159, 159), fill=255)
        logo.putalpha(mask)
        logo.save(OUT / "corner_logo.png")
    if cta:  # subscribe/like/bell animation: green keyed out, looped, MUTED (video only), clean zone only
        cw = 520 if H > W else 360
        ch = int(cw * 240 / 700)
        cy = (H - 150 - 110 - 20 - ch) if H > W else (HI + 12)   # always above the caption strip, below the image
        cx = "40" if FULLBLEED else "(W-w)/2"
        if FULLBLEED:
            cy = H - ch - 38
        t0 = 0 if H > W or FULLBLEED else 3.9                                  # landscape: wait until the stamp has gone
        green = cta_file.endswith(".mp4")
        key = (f"trim=end_frame=250,setpts=PTS-STARTPTS,loop=loop={int(tl['total'] // 8.4) + 2}:size=250:start=0,"
               "chromakey=0x0dff00:0.22:0.08,despill=type=green,") if green else ""
        # TikTok clip: its widget shrinks away after ~8.5 s, so loop only the first 250 frames (8.4 s) with the loop filter
        inputs += (["-i", cta_file] if green else ["-stream_loop", "-1", "-i", cta_file])
        fc += (f";[3:v]{key}scale={cw}:{ch},format=yuva420p[cta];"
               f"{last}[cta]overlay={cx}:{cy}:enable='gte(t,{t0})':shortest=0[s2]")
        last = "[s2]"
    if FULLBLEED:
        inputs += ["-i", str(OUT / "corner_logo.png")]
        fc += f";{last}[4:v]overlay=W-w-40:40[s3]"
        last = "[s3]"
    fc += f";{last}null[o]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc, "-map", "[o]", "-map", "2:a",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy", "-shortest", str(body)], check=True)
    final = OUT / "final.mp4"
    sc = lambda n: f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30"
    # The brand intro (with its music) is always kept: "short" is a 3.0 s cut of it (music + logo reveal), "full" is the 5 s original.
    if VAR.get("intro") == "short":
        iv = f"[0:v]trim=1.6:4.6,setpts=PTS-STARTPTS,{sc(0)},fade=t=out:st=2.5:d=0.5[a]"
        ia = "[0:a]atrim=1.6:4.6,asetpts=PTS-STARTPTS,afade=t=in:d=0.25,afade=t=out:st=2.4:d=0.6[ia]"
    else:
        iv = f"[0:v]{sc(0)}[a]"
        ia = "[0:a]anull[ia]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(ASSETS / "intro.mp4"), "-i", str(body),
                    "-i", str(ASSETS / "outro.mp4"), "-filter_complex",
                    f"{iv};{ia};[1:v]setsar=1[b];[2:v]{sc(2)}[c];"
                    "[a][ia][b][1:a][c][2:a]concat=n=3:v=1:a=1[v][au]"
                    + (";[au]volume=-2dB[limited]" if FULLBLEED else ""),
                    "-map", "[v]", "-map", ("[limited]" if FULLBLEED else "[au]"), "-c:v", "libx264", "-crf", "20",
                    "-c:a", "aac", str(final)], check=True)
    print("rendered", final)


if __name__ == "__main__":
    main()
