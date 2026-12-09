"""Gate: every file in assets/ must be logged with source + license, or the build fails."""
import json, sys
from pathlib import Path
from common import PROVENANCE

ok_licenses = {"CC0", "CC-BY", "own", "generated", "licensed-purchase", "public-domain", "user-provided"}
log = json.loads(PROVENANCE.read_text(encoding="utf-8")) if PROVENANCE.exists() else {}
g = Path("assets/_generated_provenance.json")
if g.exists():
    log.update(json.loads(g.read_text()))
bad = []
for f in Path("assets").rglob("*"):
    if f.is_file() and f.name != "_generated_provenance.json":
        e = log.get(str(f))
        if not e or e.get("license") not in ok_licenses or not e.get("source"):
            bad.append(str(f))
if bad:
    sys.exit("PROVENANCE MISSING for:\n" + "\n".join(bad))
print("provenance ok")
