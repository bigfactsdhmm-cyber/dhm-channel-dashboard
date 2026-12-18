#!/usr/bin/env python3
"""Fresh subscriber / view / video counts for every channel on the dashboard, for the live-updating
numbers at the top of the page. Runs with live-check.py (live-now.sh), at most every 30 min.

YouTube API channels.list + videos.list (recent videos): ~35 quota units per run.
Writes data/live-stats.json: {"at": ISO, "channels": {id: {"subs", "views", "videos"}}}
("subs" is left out when the channel hides its subscriber count). The page reads it from the
live-status branch every minute and patches the tiles and totals.
Views = YouTube channel total + views the last 14 days of videos gained since that total was taken.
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


# Quota: every tool shares one Google project's 10,000 units a day; every 10 min (~5,000/day) used it
# up on 2026-12-17. Since then it uses the Faith Flix project's own quota, every 15 min (~3,400/day),
# leaving room there for movie uploads (~1,600 units each).
STAMP = os.path.join(HERE, "data/.live-stats-at")
if os.path.exists(STAMP) and datetime.now().timestamp() - os.path.getmtime(STAMP) < 14 * 60 and "--now" not in sys.argv:
    sys.exit(0)
open(STAMP, "w").close()
try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_file(os.path.expanduser("~/youtube-cleanup/token_faithflix.json"))  # own Google project/quota (Faith Flix), not the shared one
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
    # YouTube refreshes a channel's total views only every few hours, but each video's views within
    # minutes. So the views of the channel's recent videos (last 14 days, from feed-videos.json) are
    # read too, and what they gained since YouTube last refreshed the channel total is added on top.
    # Per-channel base in data/live-stats-base.json: {"ch": channel total, "at": ISO, "v": {video: views}}.
    from datetime import date, timedelta
    feed = json.load(open(os.path.join(HERE, "data/feed-videos.json")))
    cut = (date.today() - timedelta(days=14)).isoformat()
    BASE = os.path.join(HERE, "data/live-stats-base.json")
    try:
        base = json.load(open(BASE))
    except Exception:
        base = {}
    track = {}  # video -> channel
    for cid in got:
        for v in feed.get(cid, []):
            if v.get("at", "") >= cut:
                track[v["id"]] = cid
        for vid in base.get(cid, {}).get("v", {}):
            track.setdefault(vid, cid)  # keep the base videos until the next reset
    vv, vids = {}, list(track)
    for i in range(0, len(vids), 50):
        for v in yt.videos().list(part="statistics,snippet", id=",".join(vids[i:i + 50])).execute().get("items", []):
            vv[v["id"]] = (int(v.get("statistics", {}).get("viewCount", 0) or 0), v["snippet"].get("publishedAt", ""))
    now_iso = datetime.now(timezone.utc).isoformat()
    for cid, row in got.items():
        b = base.get(cid)
        mine = {vid: vv[vid][0] for vid, c in track.items() if c == cid and vid in vv}
        if not b or b["ch"] != row["views"]:  # first run, or YouTube refreshed the channel total
            base[cid] = b = {"ch": row["views"], "at": now_iso, "v": mine}
        gained = 0
        for vid, views in mine.items():
            if vid in b["v"]:
                gained += max(0, views - b["v"][vid])
            elif vv[vid][1] > b["at"]:  # published after the channel total was taken: all its views are new
                gained += views
            else:
                b["v"][vid] = views  # first seen: start counting from now
        row["views"] += gained
        row["gained"] = gained
    json.dump(base, open(BASE, "w"), separators=(",", ":"))
except Exception as e:
    print(f"live stats: not read ({str(e)[:100]}) - kept the last numbers")
    sys.exit(0)

if not got:
    print("live stats: no channels returned - kept the last numbers")
    sys.exit(0)
# What the whole network gained since the previous reading: the page counts the totals up smoothly
# from the previous reading to this one over the time between them, so the numbers keep moving
# (about one reading behind, but every number shown is a real one).
try:
    old = json.load(open(OUT))
    gain = {k: sum(max(0, r.get(k, 0) - old["channels"][c].get(k, 0)) for c, r in got.items() if c in old["channels"])
            for k in ("views", "subs")}
    prev_at = old["at"]
except Exception:
    gain, prev_at = {"views": 0, "subs": 0}, None
json.dump({"at": datetime.now(timezone.utc).isoformat(), "prevAt": prev_at, "gain": gain, "channels": got},
          open(OUT, "w"), separators=(",", ":"))
print(f"live stats: {len(got)} of {len(all_ids)} channels, "
      f"{sum(r['views'] for r in got.values()):,} views (+{sum(r['gained'] for r in got.values()):,} from {len(vv)} recent videos), {sum(r.get('subs', 0) for r in got.values()):,} subscribers")
