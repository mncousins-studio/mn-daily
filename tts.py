"""Audio-first TTS, quota-safe. Free-tier design (no billing):
 - Lines of the same speaker are batched into ONE request (<= BATCH_CHARS characters), so a 10-15 min story needs
   roughly 10-15 requests/day instead of 100+. Audio is split back into lines at the longest silences.
 - The voice stays the one used for earlier MN Cousins episodes: narrator = Despina on gemini-2.5-flash-preview-tts.
   Other free Gemini TTS models have their own quota but may sound different, so they are used ONLY when
   GEMINI_TTS_MODELS lists them (comma separated, first = preferred). A quota error (429) moves to the next model,
   then waits and retries; if every model is out of quota the run stops with a clear message.
 - A batch whose split does not look right (segment lengths vs text lengths) is re-rolled, then falls back to
   splitting by character share."""
import base64, json, os, re, subprocess, sys, time, urllib.error, urllib.request, wave
from pathlib import Path
from common import OUT, next_story, load_json

MODELS = [m.strip() for m in os.environ.get("GEMINI_TTS_MODELS", "gemini-2.5-flash-preview-tts").split(",") if m.strip()]
KEY = os.environ["GEMINI_API_KEY"]
BATCH_CHARS = int(os.environ.get("TTS_BATCH_CHARS", "700"))
RATE = 24000


def call(model, text, v):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": v["voice"]}}}}}
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": KEY})
    r = json.load(urllib.request.urlopen(req, timeout=180))
    return base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])


def synth(text, v):
    """Returns PCM bytes. Rotates models on 429, waits once for the per-minute window, then gives up loudly."""
    exhausted = set()
    for attempt in range(6):
        for m in MODELS:
            if m in exhausted:
                continue
            try:
                return call(m, text, v)
            except urllib.error.HTTPError as e:
                msg = e.read()[:300]
                print("tts", m, "HTTP", e.code, msg, file=sys.stderr)
                if e.code == 429:
                    exhausted.add(m)
                else:
                    time.sleep(6 * (attempt + 1))
            except Exception as e:
                print("tts", m, type(e).__name__, file=sys.stderr); time.sleep(6 * (attempt + 1))
        if len(exhausted) == len(MODELS):
            if attempt == 0:
                print("all models rate limited, waiting 65 s for the per-minute window", file=sys.stderr)
                time.sleep(65); exhausted.clear()
            else:
                sys.exit("TTS QUOTA EXHAUSTED on all listed models (free tier daily limit?). Try again after midnight Pacific.")
    sys.exit("TTS failed")


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm)


def silences(path):
    p = subprocess.run(["ffmpeg", "-i", str(path), "-af", "silencedetect=noise=-38dB:d=0.25", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    s = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", p)]
    e = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", p)]
    return list(zip(s, e[:len(s)]))


def split_batch(pcm, texts, tmp):
    """Cut batch audio into len(texts) segments at the longest inner silences. None if it does not look right."""
    total = len(pcm) / 2 / RATE
    n = len(texts)
    if n == 1:
        return [pcm]
    write_wav(tmp, pcm)
    inner = [(a, b) for a, b in silences(tmp) if a > 0.4 and b < total - 0.1 and b > a]
    if len(inner) < n - 1:
        return None
    cuts = sorted(sorted(inner, key=lambda x: x[1] - x[0], reverse=True)[:n - 1])
    pts = [0.0] + [(a + b) / 2 for a, b in cuts] + [total]
    segs = [pcm[int(pts[i] * RATE) * 2:int(pts[i + 1] * RATE) * 2] for i in range(n)]
    chars = [len(t) for t in texts]
    for i, sg in enumerate(segs):  # duration share must roughly follow text share
        share = (len(sg) / 2 / RATE) / total
        if not (0.35 <= share / (chars[i] / sum(chars)) <= 2.6):
            return None
    return segs


def split_by_chars(pcm, texts):
    tot = sum(len(t) for t in texts); n = len(pcm) // 2; out, pos = [], 0
    for i, t in enumerate(texts):
        k = n - pos if i == len(texts) - 1 else int(n * len(t) / tot)
        out.append(pcm[pos * 2:(pos + k) * 2]); pos += k
    return out


def main():
    s = next_story()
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
    print(f"{len(lines)} lines -> {len(batches)} TTS requests, models {MODELS}")
    pcm_lines = {}
    for b in batches:
        idx = [i for i, _ in b]; texts = [lines[i]["text"] for i in idx]
        v = voices.get(b[0][1], voices["narrator"])
        prompt = (f"{v['style']}\n\nRead the following {len(texts)} line(s) in order, leaving a clear pause of about one "
                  "second between lines. Read only the text, add nothing:\n\n" + "\n\n".join(texts))
        segs = None
        for roll in range(3):
            pcm = synth(prompt, v)
            segs = split_batch(pcm, texts, d / "_tmp.wav")
            if segs:
                break
            print("split check failed, re-rolling", roll, file=sys.stderr)
        if not segs:
            segs = split_by_chars(pcm, texts)
        for i, sg in zip(idx, segs):
            pcm_lines[i] = sg
        time.sleep(4)  # stay under per-minute limits
    tl, t = [], 0.0
    for i, ln in enumerate(lines):
        p = d / f"{i:04d}.wav"; write_wav(p, pcm_lines[i]); dd = len(pcm_lines[i]) / 2 / RATE
        pause = ln.get("pause", 0.35)
        tl.append({"i": i, "text": ln["text"], "start": round(t, 3), "dur": dd, "pause": pause,
                   "sfx": ln.get("sfx"), "image": ln.get("image")})
        t += dd + pause
    (OUT / "timeline.json").write_text(json.dumps({"story": s["id"], "stamp_text": s["stamp_text"], "total": t, "lines": tl}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("audio total sec", round(t, 1), "requests", len(batches))


main()
