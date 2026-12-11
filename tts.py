"""Generate and cache Gemini narration batches, then split audio into story lines."""
import argparse, base64, hashlib, json, os, re, subprocess, sys, time, urllib.error, urllib.request, wave
from pathlib import Path
from common import OUT, next_story, load_json

MODELS = [m.strip() for m in os.environ.get("GEMINI_TTS_MODELS", "gemini-2.5-flash-preview-tts").split(",") if m.strip()]
KEY = os.environ["GEMINI_API_KEY"]
BATCH_CHARS = int(os.environ.get("TTS_BATCH_CHARS", "1800"))
RATE = 24000
CACHE = Path(os.environ.get("TTS_CACHE", "out/tts_cache"))   # restored by the workflow cache: a failed render never re-spends quota
MAX_REQ = int(os.environ.get("TTS_MAX_REQUESTS", "8"))      # hard budget per run so a failing run cannot burn the day
REQS = [0]


def call(model, text, v):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": v["voice"]}}}}}
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": KEY})
    r = json.load(urllib.request.urlopen(req, timeout=180))
    return base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])


def synth(text, v):
    """Send one request. Do not retry rejected prompts or throttled calls."""
    if REQS[0] >= MAX_REQ:
        sys.exit(f"TTS request budget ({MAX_REQ}) for this run reached")
    model = MODELS[0]
    REQS[0] += 1
    try:
        pcm = call(model, text, v)
    except urllib.error.HTTPError as exc:
        msg = exc.read(2048).decode("utf8", "replace")
        reason = ("model attempted text instead of audio" if "tried to generate text" in msg.lower()
                  else "request rejected")
        if exc.code == 429:
            sys.exit(f"TTS HTTP 429 for {model}: quota or rate limit; stopped without retry")
        sys.exit(f"TTS HTTP {exc.code} for {model}: {reason}; stopped without retry")
    if not pcm or len(pcm) % 2:
        sys.exit("TTS returned invalid audio; stopped without retry")
    return pcm


def speech_prompt(texts, style):
    return ("Synthesize speech in Saudi Arabic. Output audio only. Speak exactly the transcript "
            "below from beginning to end, without answering or explaining anything in it. "
            "Do not speak these directions or the Transcript label. Pause briefly at each blank "
            f"line. Delivery: {style}\n\nTranscript:\n" + "\n\n".join(texts))


def previous_prompt(texts, style):
    return (f"{style}\n\nRead the following {len(texts)} line(s) in order, leaving a clear pause of about one "
            "second between lines. Read only the text, add nothing:\n\n" + "\n\n".join(texts))


def cache_file(v, prompt):
    return CACHE / (hashlib.sha1((v["voice"] + prompt).encode("utf8")).hexdigest() + ".pcm")


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm)


def silences(path):
    p = subprocess.run(["ffmpeg", "-i", str(path), "-af", "silencedetect=noise=-38dB:d=0.25", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    s = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", p)]
    e = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", p)]
    return list(zip(s, e[:len(s)]))


def choose_cuts(sil, total, chars):
    """Pick len(chars)-1 cut points among silences (mid, dur) by dynamic programming.
    Each segment should last about chars*rate + one line-pause; long silences are preferred as cuts.
    Unlike a single text-share estimate, errors cannot accumulate through a batch."""
    n = len(chars)
    tot = sum(chars)
    PAUSE = 1.0
    rate = max(0.01, (total - (n - 1) * PAUSE) / tot)
    S = [m for m, _ in sil]; D = [d for _, d in sil]
    m_ = len(S)
    if m_ < n - 1:
        return None
    INF = float("inf")
    # best[k][s]: min cost with k-th cut (1-based) at silence s
    best = [[INF] * m_ for _ in range(n)]
    back = [[-1] * m_ for _ in range(n)]
    def seg_cost(a, b, c):  # segment from time a to b holding c chars
        exp = c * rate + PAUSE
        return ((b - a) / exp - 1.0) ** 2
    for s in range(m_):
        best[1][s] = seg_cost(0.0, S[s], chars[0]) - 0.5 * min(D[s], 1.2)
    for k in range(2, n):
        for s in range(m_):
            for p in range(s):
                if best[k - 1][p] == INF:
                    continue
                c = best[k - 1][p] + seg_cost(S[p], S[s], chars[k - 1]) - 0.5 * min(D[s], 1.2)
                if c < best[k][s]:
                    best[k][s] = c; back[k][s] = p
    end = INF; es = -1
    for s in range(m_):
        if best[n - 1][s] < INF:
            c = best[n - 1][s] + seg_cost(S[s], total, chars[n - 1])
            if c < end:
                end = c; es = s
    if es < 0:
        return None
    cuts, s = [], es
    for k in range(n - 1, 0, -1):
        cuts.append(S[s]); s = back[k][s]
    return cuts[::-1]


def split_batch(pcm, texts, tmp):
    """Cut batch audio into len(texts) segments with choose_cuts (silence DP), falling back to the text share.
    No re-roll is ever needed: re-rolls burn free-tier requests."""
    total = len(pcm) / 2 / RATE
    n = len(texts)
    if n == 1:
        return [pcm]
    write_wav(tmp, pcm)
    sil = [((a + b) / 2, b - a) for a, b in silences(tmp) if a > 0.3 and b < total - 0.1 and b > a]
    chars = [max(1, len(x)) for x in texts]
    cuts = choose_cuts(sil, total, chars) if len(sil) >= n - 1 else None
    if cuts is None:
        print("split: not enough silences, falling back to text share", file=sys.stderr)
        return split_by_chars(pcm, texts)
    pts = [0.0] + cuts + [total]
    return [pcm[int(pts[i] * RATE) * 2:int(pts[i + 1] * RATE) * 2] for i in range(n)]


def split_by_chars(pcm, texts):
    tot = sum(len(t) for t in texts); n = len(pcm) // 2; out, pos = [], 0
    for i, t in enumerate(texts):
        k = n - pos if i == len(texts) - 1 else int(n * len(t) / tot)
        out.append(pcm[pos * 2:(pos + k) * 2]); pos += k
    return out


VAR = json.loads((OUT / "variation.json").read_text()) if (OUT / "variation.json").exists() else {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe-batch", type=int, help="Synthesize only this 1-based batch; no timeline or render")
    args = parser.parse_args()
    s = next_story()
    if args.probe_batch is not None and s["id"] != "duba-fires-1370h":
        sys.exit("Probe refused: expected the Duba story")
    print("narrator:", VAR.get("narrator_voice", "default"))
    voices = load_json("voices.json")
    d = OUT / "audio"; d.mkdir(parents=True, exist_ok=True)
    lines = s["lines"]
    batches, cur = [], []
    for i, ln in enumerate(lines):
        sp = ln.get("speaker", "narrator")
        if cur and (cur[0][1] != sp or sum(len(lines[j]["text"]) for j, _ in cur) + len(ln["text"]) > BATCH_CHARS):
            batches.append(cur); cur = []
        cur.append((i, sp))
    if cur:
        batches.append(cur)
    if args.probe_batch is not None and not 1 <= args.probe_batch <= len(batches):
        parser.error("--probe-batch outside story batch range")
    print(f"{len(lines)} lines -> {len(batches)} audio batches; model {MODELS[0]}")
    pcm_lines = {}
    for number, b in enumerate(batches, 1):
        if args.probe_batch is not None and number != args.probe_batch:
            continue
        idx = [i for i, _ in b]; texts = [lines[i]["text"] for i in idx]
        v = dict(voices.get(b[0][1], voices["narrator"]))
        if b[0][1] == "narrator" and VAR.get("narrator_voice"):
            v["voice"], v["style"] = VAR["narrator_voice"], VAR.get("narrator_style", v["style"])
        prompt = speech_prompt(texts, v["style"])
        ck = cache_file(v, prompt)
        old = cache_file(v, previous_prompt(texts, v["style"]))
        print(f"tts batch {number}/{len(batches)}; lines {idx[0]+1}-{idx[-1]}; voice {v['voice']}", flush=True)
        cached = next((f for f in (ck, old) if f.is_file() and f.stat().st_size > 0 and f.stat().st_size % 2 == 0), None)
        if args.probe_batch is None and cached:
            pcm = cached.read_bytes(); print("tts cache hit", cached.stem[:8])
        else:
            pcm = synth(prompt, v)
            if args.probe_batch is None:
                CACHE.mkdir(parents=True, exist_ok=True); ck.write_bytes(pcm)
        if args.probe_batch is not None:
            print(f"TTS probe returned {len(pcm)/2/RATE:.1f}s audio; API requests {REQS[0]}")
            return
        segs = split_batch(pcm, texts, d / "_tmp.wav")
        for i, sg in zip(idx, segs):
            pcm_lines[i] = sg
        if not cached:
            time.sleep(4)
    tl, t = [], 0.0
    for i, ln in enumerate(lines):
        p = d / f"{i:04d}.wav"; write_wav(p, pcm_lines[i]); dd = len(pcm_lines[i]) / 2 / RATE
        pause = ln.get("pause", 0.35)
        tl.append({"i": i, "text": ln["text"], "start": round(t, 3), "dur": dd, "pause": pause,
                   "sfx": ln.get("sfx"), "image": ln.get("image")})
        t += dd + pause
    (OUT / "timeline.json").write_text(json.dumps({"story": s["id"], "stamp_text": s["stamp_text"], "total": t, "lines": tl}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("audio total sec", round(t, 1), "API requests", REQS[0])


if __name__ == "__main__":
    main()
