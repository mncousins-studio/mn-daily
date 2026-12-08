"""Render from timeline.json: images per line (Ken Burns, never static), SFX, ambience low,
karaoke ASS subs (Almarai, bottom, fixed, one line, word turns red), intro + outro."""
import json, subprocess, sys
from pathlib import Path
from common import OUT, load_json

import os
W, H, FPS = (1080, 1920, 30) if os.environ.get("VERTICAL") else (1920, 1080, 30)
STYLE = os.environ.get("STYLE", "case_file")  # case_file | classic
tl = load_json(OUT / "timeline.json")
ASSETS = Path("assets")  # intro.mp4, outro.mp4, ambience.wav (all listed in provenance)


def ass_time(t):
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build_ass():
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\n\n[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,"
            "Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,"
            "MarginL,MarginR,MarginV,Encoding\n"
            # Primary = not yet spoken (white), Secondary = spoken (red). \k fills Secondary->Primary,
            # so swap: Primary red, Secondary white and use \kf reversed via colour order below.
            + ("Style: K,Tajawal Black,60,&H000000FF,&H00101010,&H00CDE6F0,&H00CDE6F0,0,0,0,0,100,100,0,0,3,14,0,2,60,60,%d,1\n\n" % (260 if H > W else 90)
               if STYLE == "case_file" else
               "Style: K,Almarai,64,&H000000FF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,4,1,2,60,60,70,1\n\n") +
            "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    ev = []
    for ln in tl["lines"]:
        words = ln["text"].split()
        # keep each cue to one fixed line: chunk to <= 6 words
        n = 6
        chunks = [words[i:i + n] for i in range(0, len(words), n)]
        per_word = ln["dur"] / max(1, len(words))
        t = ln["start"]
        for c in chunks:
            # libass lays out karaoke-tagged runs left-to-right, which scrambles Arabic. So draw each
            # word-state as its own event: words in visual (reversed) order, current word red.
            for j in range(len(c)):
                # libass lays style runs out left-to-right (inside a run bidi works). Arabic reads right to left,
                # so emit runs as: words after the current one, the current word (red), words before it.
                dk, rd = "{\\c&H101010&}", "{\\c&H0000FF&}"
                runs = [(" ".join(c[j + 1:]), dk), (c[j], rd), (" ".join(c[:j]), dk)]
                txt = " ".join(f"{col}{s}" for s, col in runs if s)
                ev.append(f"Dialogue: 0,{ass_time(t + j*per_word)},{ass_time(t + (j+1)*per_word)},K,,0,0,0,,{txt}")
            t += per_word * len(c)
    (OUT / "subs.ass").write_text(head + "\n".join(ev), encoding="utf-8")


def segment_clip(i, ln, extra=0.0):
    """One visual per line (min 4s: lines shorter than 4s reuse next image via image field)."""
    d = ln["dur"] + ln["pause"] + extra
    img = ln.get("image") or ("assets/images/paper_v.jpg" if H > W else "assets/images/default.jpg")
    out = OUT / f"seg{i:04d}.mp4"
    frames = int(d * FPS)
    z = f"zoompan=z='min(zoom+0.0006,1.15)':d={frames}:s={W}x{H}:fps={FPS}"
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
        clips = []
        for n, i in enumerate(idxs):
            ln = tl["lines"][i]
            clips.append(segment_clip(i, ln, extra=(T if (n == len(idxs) - 1 and not last) else 0.0)))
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
        if ln.get("sfx"):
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
    stamp = STYLE == "case_file"
    fc = f"[0:v]ass={OUT/'subs.ass'}:fontsdir=assets/fonts[s]"
    if stamp:  # red "real story" stamp for the first 3.5 s (label required on every real-event story)
        fc += f";[1:v]scale=iw*{W/1920*1.0:.3f}:-1[st];[s][st]overlay=(W-w)/2:{int(H*0.08)}:enable='between(t,0.3,3.8)'[o]"
    else:
        fc += ";[s]null[o]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", "assets/images/stamp_real.png", "-i", str(audio),
                    "-filter_complex", fc, "-map", "[o]", "-map", "2:a", "-c:v", "libx264", "-preset",
                    "veryfast", "-crf", "20", "-c:a", "copy", "-shortest", str(body)], check=True)
    final = OUT / "final.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(ASSETS / "intro.mp4"), "-i", str(body),
                    "-i", str(ASSETS / "outro.mp4"), "-filter_complex",
                    f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30[a];[1:v]setsar=1[b];[2:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30[c];"
                    "[a][0:a][b][1:a][c][2:a]concat=n=3:v=1:a=1[v][au]",
                    "-map", "[v]", "-map", "[au]", "-c:v", "libx264", "-crf", "20", "-c:a", "aac", str(final)],
                   check=True)
    print("rendered", final)


main()
