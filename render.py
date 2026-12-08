"""Render from timeline.json: images per line (Ken Burns, never static), SFX, ambience low,
karaoke ASS subs (Almarai, bottom, fixed, one line, word turns red), intro + outro."""
import json, subprocess, sys
from pathlib import Path
from common import OUT, load_json

W, H, FPS = 1920, 1080, 30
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
            "Style: K,Almarai,64,&H000000FF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,4,1,2,60,60,70,1\n\n"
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
            txt = "".join(f"{{\\k{int(per_word*100)}}}{w} " for w in c).strip()
            end = t + per_word * len(c)
            ev.append(f"Dialogue: 0,{ass_time(t)},{ass_time(end)},K,,0,0,0,,{txt}")
            t = end
    (OUT / "subs.ass").write_text(head + "\n".join(ev), encoding="utf-8")


def segment_clip(i, ln):
    """One visual per line (min 4s: lines shorter than 4s reuse next image via image field)."""
    d = ln["dur"] + ln["pause"]
    img = ln.get("image") or "assets/images/default.jpg"
    out = OUT / f"seg{i:04d}.mp4"
    frames = int(d * FPS)
    z = f"zoompan=z='min(zoom+0.0006,1.15)':d={frames}:s={W}x{H}:fps={FPS}"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", img, "-vf",
                    f"scale=2400:-1,{z},format=yuv420p", "-t", str(d), "-an", str(out)], check=True)
    return out


def main():
    build_ass()
    segs = [segment_clip(i, ln) for i, ln in enumerate(tl["lines"])]
    lst = OUT / "segs.txt"
    lst.write_text("".join(f"file '{s.resolve()}'\n" for s in segs))
    video = OUT / "body_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", str(video)], check=True)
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
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(audio),
                    "-vf", f"ass={OUT/'subs.ass'}:fontsdir=assets/fonts", "-c:v", "libx264", "-preset",
                    "veryfast", "-crf", "20", "-c:a", "copy", "-shortest", str(body)], check=True)
    final = OUT / "final.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(ASSETS / "intro.mp4"), "-i", str(body),
                    "-i", str(ASSETS / "outro.mp4"), "-filter_complex",
                    "[0:v]scale=1920:1080,setsar=1,fps=30[a];[1:v]setsar=1[b];[2:v]scale=1920:1080,setsar=1,fps=30[c];"
                    "[a][0:a][b][1:a][c][2:a]concat=n=3:v=1:a=1[v][au]",
                    "-map", "[v]", "-map", "[au]", "-c:v", "libx264", "-crf", "20", "-c:a", "aac", str(final)],
                   check=True)
    print("rendered", final)


main()
