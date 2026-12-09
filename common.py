"""Shared helpers. Story bank lives in a PRIVATE repo checked out at STORY_DIR."""
import json, os, sys
from pathlib import Path

STORY_DIR = Path(os.environ.get("STORY_DIR", "private/stories"))
OUT = Path(os.environ.get("OUT_DIR", "out"))
PROVENANCE = Path(os.environ.get("PROVENANCE", "private/provenance.json"))


def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


# approved stamp labels (MN agent STYLE_CASEFILE.md). A = independently documented, B = only source is the family's published account.
# No label exists for viewer-submitted stories or fiction: they fail the build until Majed decides.
STAMPS = {"A": "قصة حقيقية", "B": "مستوحاة من رواية منشورة"}


def verify_story(s: dict):
    if s.get("source_type") != "original_local":
        return False, "source_type must be original_local"
    if not s.get("copyright_verified"):
        return False, "copyright_verified missing"
    if len((s.get("body") or "").strip()) < 800:
        return False, "body too short for 10-15 min"
    if not s.get("real_event_label"):
        return False, "missing real_event_label (قصة حقيقية attribution line)"
    if s.get("stamp_text") not in STAMPS.values():
        return False, "stamp_text missing or not an approved label (class A or B); unclassified stories are refused"
    d = s.get("description") or ""
    if not ("الذكاء الاصطناعي" in d or "AI" in d):
        return False, "description must disclose AI-generated images (mention الذكاء الاصطناعي)"
    return True, "ok"


def next_story():
    for f in sorted(STORY_DIR.glob("*.json")):
        s = load_json(f)
        if s.get("status") == "pending":
            ok, why = verify_story(s)
            if not ok:
                sys.exit(f"REJECTED {s.get('id')}: {why}")
            s["_file"] = str(f)
            return s
    sys.exit("STORY BANK EMPTY: write a new story")
