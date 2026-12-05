#!/usr/bin/env python3
"""Record the date each new channel was added to the dashboard -> data/added.json (Newest channels tab).

Channels already on the dashboard before 19 Nov 2026 are listed in data/known-before-2026-11-19.json;
any other channel id seen in .cache.json (the channels the build shows) without a date gets today's date.
Runs on this Mac only, before build.mjs (the build itself never writes data files).
"""
import json, os
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, "data/added.json")
added = json.load(open(P)) if os.path.exists(P) else {}
known = set(json.load(open(os.path.join(HERE, "data/known-before-2026-11-19.json"))))
ids = {c.get("id") for c in json.load(open(os.path.join(HERE, ".cache.json"))).get("channels", {}).values()}
new = [i for i in ids if i and i.startswith("UC") and i not in known and i not in added]
for i in new:
    added[i] = date.today().isoformat()
json.dump(added, open(P, "w"), indent=1, sort_keys=True)
print(f"added dates: {len(new)} new channels recorded" if new else "added dates: no new channels")
