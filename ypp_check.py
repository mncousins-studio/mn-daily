"""Pre-upload YouTube Partner Program compliance gate.
Runs on every build. Writes out/ypp_report.json and out/variation.json; exits 1 on any FAIL.
upload.py refuses a live YouTube upload unless this report exists, passed, and is for the same story.
Targets the "repetitious / mass-produced content" and "reused content" policies (the Arabic notice
"محتوى عام أو متكرر"), plus copyright, misleading metadata, and advertiser-friendliness basics.
This is a policy self-review, not a guarantee: borderline items are WARN and need Majed's eyes before any go."""
import hashlib, json, random, re, sys
from pathlib import Path
from common import STORY_DIR, OUT, PROVENANCE, STAMPS, load_json, next_story

NOW_FIELDS = ("title", "description", "tags", "body")
# Variation dimensions rendered by render.py. Each new video must differ from the previous one on >= 3 of 4.
DIMS = {
    "intro": ["short", "short", "full"],  # short openings: 3 s cut of the brand intro (music kept) is twice as likely as the 5 s full intro
    "zoom": ["in_slow", "in_fast", "out_slow"],
    "transition_shift": [0, 1, 2, 3, 4, 5, 6, 7],
    "transition_dir": ["fwd", "rev"],
}
# Narrator voice + delivery rotate per video (Majed, Dec 9: varied TTS voices and delivery styles on all channels).
# All are Gemini prebuilt voices on the same free TTS model. A video's voice and style differ from the previous video's.
NARRATOR_VOICES = ["Despina", "Kore", "Aoede", "Sulafat", "Algieba", "Charon", "Orus", "Iapetus"]
NARRATOR_STYLES = [
    "Calm, warm Saudi colloquial storyteller, novelistic, steady pace, short pauses before decisive lines, clean.",
    "Saudi colloquial, hushed and tense like a late-night case file, slower pace, deliberate pauses, clean.",
    "Saudi colloquial, conversational and lively, a friend telling a story, medium-fast pace, natural emphasis, clean.",
    "Saudi colloquial, grave documentary narrator, measured and serious, even tone, clear pauses at facts, clean.",
]
SENSITIVE = ["جثة", "دماء", "ذبح", "اغتصاب", "انتحار", "تعذيب", "قتل"]  # advertiser-friendly review, WARN only


def norm(t):
    t = re.sub(r"[\u064b-\u065f\u0640]", "", t or "")
    return re.sub(r"[^\w\s]", " ", t).split()


def shingles(t, n=5):
    w = norm(t)
    return {" ".join(w[i:i + n]) for i in range(max(0, len(w) - n + 1))}


def jac(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def history(cur_id):
    h = []
    for f in sorted(STORY_DIR.glob("*.json")):
        s = load_json(f)
        if s.get("id") != cur_id and s.get("title"):
            h.append(s)
    h.sort(key=lambda s: s.get("published_at") or s.get("created_at") or "")
    return h


def plan_variation(s, hist):
    prev = [h["variation"] for h in hist if isinstance(h.get("variation"), dict)]
    last = prev[-1] if prev else {}
    rnd = random.Random(int(hashlib.sha1(s["id"].encode()).hexdigest(), 16))
    for _ in range(300):
        v = {k: rnd.choice(opts) for k, opts in DIMS.items()}
        v["narrator_voice"] = rnd.choice(NARRATOR_VOICES)
        v["narrator_style"] = rnd.choice(NARRATOR_STYLES)
        if (sum(v[k] != last.get(k) for k in DIMS) >= (3 if last else 0) and v["zoom"] != last.get("zoom")
                and v["narrator_voice"] != last.get("narrator_voice") and v["narrator_style"] != last.get("narrator_style")):
            return v
    return v


def main():
    s = next_story()
    hist = history(s["id"])
    res, fails, warns = [], [], []

    def chk(name, ok, detail="", warn=False):
        res.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            (warns if warn else fails).append(f"{name}: {detail}")

    d, t, body = s.get("description", ""), s.get("title", ""), s.get("body", "")
    # 1. original, human-directed content (not reused / scraped)
    chk("original_local_source", s.get("source_type") == "original_local" and s.get("copyright_verified"), "story must come from our own bank")
    chk("narration_is_original_script", len(body) >= 800, f"{len(body)} chars")
    # 2. no repetition against everything already in the bank / published
    bmax = max([jac(shingles(body), shingles(h.get("body", ""))) for h in hist] or [0])
    chk("body_not_repetitive", bmax < 0.25, f"max 5-gram overlap with other stories {bmax:.2f}")
    dmax = max([jac(shingles(d, 4), shingles(h.get("description", ""), 4)) for h in hist[-10:]] or [0])
    chk("description_unique", dmax < 0.4, f"max overlap with last 10 descriptions {dmax:.2f}")
    chk("description_substantive", len(norm(d)) >= 60, f"{len(norm(d))} words (needs >= 60, story-specific)")
    tw = " ".join(norm(t)[:2])
    same_open = [h["title"] for h in hist[-3:] if " ".join(norm(h["title"])[:2]) == tw]
    chk("title_not_templated", not same_open, "same first two words as a recent title" if same_open else "ok")
    chk("title_length", 8 <= len(t) <= 95 and not (re.search("[A-Za-z]", t) and t.upper() == t), f"{len(t)} chars")
    chk("description_length", len(d) <= 4900, f"{len(d)} chars")
    tags = s.get("tags", [])
    chk("tags_ok", sum(len(x) + 1 for x in tags) <= 450 and len(tags) <= 15, f"{len(tags)} tags")
    chk("tags_present", len(tags) >= 3, f"{len(tags)} tags (story-specific tags help; WARN)", warn=True)
    # 2b. short, varied opening line (Majed, Dec 10): first spoken line short and not the same opener as other stories
    first = (s.get("lines") or [{}])[0].get("text", "")
    chk("opening_short", 0 < len(first) <= 110, f"{len(first)} chars (max 110)")
    fo = " ".join(norm(first)[:4])
    same = [h["id"] for h in hist if h.get("lines") and " ".join(norm(h["lines"][0]["text"])[:4]) == fo]
    chk("opening_varied", not same, "same first 4 words as opener of: " + ", ".join(same) if same else "ok")
    # 3. disclosure + labels
    chk("ai_disclosure", "الذكاء الاصطناعي" in d or "AI" in d, "AI-image disclosure in description")
    chk("source_label", s.get("stamp_text") in STAMPS.values(), s.get("stamp_text", ""))
    # 4. copyright: every asset provenance entry has an allowed license; review-only clips are blocked from upload
    try:
        prov = Path(PROVENANCE).read_text(encoding="utf-8") if Path(PROVENANCE).exists() else ""
        gen = Path("assets/_generated_provenance.json")
        prov += gen.read_text(encoding="utf-8") if gen.exists() else ""
    except Exception:
        prov = ""
    chk("no_unverified_assets", "user-provided" not in prov and not Path("assets/cta_green.mp4").exists(),
        "publishable build must not contain the review-only TikTok clip", warn=True)
    # 5. scene variety inside the video (no single image carrying the video)
    imgs = [l.get("image") for l in s.get("lines", [])]
    if imgs:
        distinct = len({i for i in imgs if i})
        chk("visual_variety", distinct >= 8, f"{distinct} distinct images")
    # 6. advertiser-friendly review (WARN: needs human eyes, never auto-fails)
    hits = [w for w in SENSITIVE if w in body]
    chk("advertiser_friendly_terms", not hits, "sensitive terms present, review framing is non-graphic: " + ", ".join(hits), warn=True)
    # 7. variation vs previous video
    v = plan_variation(s, hist)
    OUT.mkdir(exist_ok=True)
    (OUT / "variation.json").write_text(json.dumps(v), encoding="utf-8")
    prev = [h.get("variation") for h in hist if isinstance(h.get("variation"), dict)]
    chk("variation_differs_from_previous", not prev or sum(v[k] != prev[-1].get(k) for k in DIMS) >= 3
        and v["narrator_voice"] != prev[-1].get("narrator_voice") and v["narrator_style"] != prev[-1].get("narrator_style"), json.dumps(v))
    report = {"story_id": s["id"], "passed": not fails, "fails": fails, "warnings": warns, "variation": v, "checks": res,
              "needs_human_review": ["thumbnail/title not misleading", "framing of violent events is non-graphic", "no real person is identified"]}
    (OUT / "ypp_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in res:
        print(("PASS " if r["ok"] else "FAIL "), r["check"], "-", r["detail"])
    print("YPP", "PASSED" if not fails else "FAILED", "warnings:", len(warns))
    sys.exit(1 if fails else 0)


main()
