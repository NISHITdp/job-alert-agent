# File: prep/build_sets.py: builds prep/practice/sets.json (every coding set + the warm-up) for the practice page.
#   python prep/build_sets.py        -> writes prep/practice/sets.json
# The practice page (a Claude artifact) reads sets.json, so after building it the writer publishes it to the page.
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent
sets = []
for f in sorted((ROOT / "coding").glob("*.json")):
    d = date.fromisoformat(f.stem)
    sets.append({"date": f.stem, "title": f"{d.strftime('%a %b')} {d.day} set",
                 "problems": json.loads(f.read_text())["problems"]})
warm = json.loads((ROOT / "practice" / "warmup.json").read_text())
sets.append({"date": "warmup", "title": "Warm-up set (try the editor)", "problems": warm["problems"]})
out = ROOT / "practice" / "sets.json"
out.write_text(json.dumps({"sets": sets}, ensure_ascii=False, indent=1) + "\n")
print(f"{out}: {len(sets)} sets")
