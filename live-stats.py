#!/usr/bin/env python3
"""Fresh subscriber / view / video counts for every channel on the dashboard, for the live-updating
numbers at the top of the page. Runs with live-check.py every 3 min (live-now.sh).

YouTube API channels.list, 50 channels per call: ~8 quota units per run, ~2,300 a day.
Writes data/live-stats.json: {"at": ISO, "channels": {id: {"subs", "views", "videos"}}}
("subs" is left out when the channel hides its subscriber count). The page reads it from the
live-status branch every minute and patches the tiles and totals.
Note: YouTube itself only updates channel view counts every so often, so the totals move in steps.
"""
import json, os, re, sys, warnings
from datetime import datetime, timezone

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data/live-stats.json")


def ids():
    js = open(os.path.join(HERE, "channels.js"), encoding="utf-8").read()
    out = []
    for key in ("OFFICIAL", "CHANNELS", "OFFICE"):
        m = re.search(rf"^window\.{key} = (.*?);\n(?=window\.|\Z)", js, re.S | re.M)
        if not m:
            continue
        data = json.loads(m.group(1))
        items = [c for p in data for c in p.get("channels", [])] if key == "OFFICE" else data
        for c in items:
            if isinstance(c, dict) and re.fullmatch(r"UC[\w-]{22}", c.get("id") or "") and c["id"] not in out:
                out.append(c["id"])
    return out


try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_file(os.path.expanduser("~/youtube-cleanup/token.json"))
    if not creds.valid:
        creds.refresh(Request())
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    all_ids, got = ids(), {}
    for i in range(0, len(all_ids), 50):
        for c in yt.channels().list(part="statistics", id=",".join(all_ids[i:i + 50])).execute().get("items", []):
            s = c.get("statistics", {})
            row = {"views": int(s.get("viewCount", 0) or 0), "videos": int(s.get("videoCount", 0) or 0)}
            if not s.get("hiddenSubscriberCount"):
                row["subs"] = int(s.get("subscriberCount", 0) or 0)
            got[c["id"]] = row
except Exception as e:
    print(f"live stats: not read ({str(e)[:100]}) - kept the last numbers")
    sys.exit(0)

if not got:
    print("live stats: no channels returned - kept the last numbers")
    sys.exit(0)
json.dump({"at": datetime.now(timezone.utc).isoformat(), "channels": got}, open(OUT, "w"), separators=(",", ":"))
print(f"live stats: {len(got)} of {len(all_ids)} channels, "
      f"{sum(r['views'] for r in got.values()):,} views, {sum(r.get('subs', 0) for r in got.values()):,} subscribers")
