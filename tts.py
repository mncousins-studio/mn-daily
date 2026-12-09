"""Audio-first TTS with the SAME Gemini voices used for earlier MN Cousins episodes (narrator = Despina).
Calls the Gemini API directly (needs GEMINI_API_KEY). Each line is synthesized separately, then
verified by transcription-free sanity checks (duration vs text length); lines that look dropped/garbled
are re-rolled up to 3 times. Model name is configurable: GEMINI_TTS_MODEL."""
import base64, json, os, subprocess, sys, time, urllib.error, urllib.request, wave
from pathlib import Path
from common import OUT, next_story, load_json

MODEL = os.environ.get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
KEY = os.environ["GEMINI_API_KEY"]
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"


def synth(text, v, path):
    body = {"contents": [{"parts": [{"text": f"{v['style']}\n\n{text}"}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": v["voice"]}}}}}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": KEY})
    for attempt in range(8):
        try:
            r = json.load(urllib.request.urlopen(req, timeout=120))
            pcm = base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
            return len(pcm) / 2 / 24000
        except urllib.error.HTTPError as e:
            code = e.code
            print("retry", attempt, "HTTP", code, e.read()[:200], file=sys.stderr)
            time.sleep((20 if code == 429 else 8) * (attempt + 1))
        except Exception as e:
            print("retry", attempt, type(e).__name__, file=sys.stderr); time.sleep(8 * (attempt + 1))
    sys.exit("TTS failed for line")


def plausible(text, dur):
    # Arabic colloquial narration ~ 11-17 chars/sec; outside 0.4x-2.5x of that = dropped or garbled
    cps = len(text) / max(dur, 0.1)
    return 5 <= cps <= 30


def main():
    s = next_story()
    voices = load_json("voices.json")
    d = OUT / "audio"; d.mkdir(parents=True, exist_ok=True)
    tl, t = [], 0.0
    for i, ln in enumerate(s["lines"]):
        v = voices.get(ln.get("speaker", "narrator"), voices["narrator"])
        p = d / f"{i:04d}.wav"
        for _ in range(3):
            dd = synth(ln["text"], v, p)
            if plausible(ln["text"], dd):
                break
        pause = ln.get("pause", 0.35)
        tl.append({"i": i, "text": ln["text"], "start": round(t, 3), "dur": dd, "pause": pause,
                   "sfx": ln.get("sfx"), "image": ln.get("image")})
        t += dd + pause
    (OUT / "timeline.json").write_text(json.dumps({"story": s["id"], "total": t, "lines": tl}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("audio total sec", round(t, 1))


main()
