#!/usr/bin/env python3
"""Daily public checks (no API quota) for the Monetization and Newest channels tabs.

Monetized: a channel counts as monetized when YouTube serves ads on its videos. For each channel with
500+ subscribers (YouTube's minimum for the Partner Program) up to 3 of its most-viewed recent long
videos are opened; ad slots in the page ("adPlacements"/"playerAds") mean ads are switched on. Ads are
not served on every view, so a channel stays "monetized" for 14 days after ads were last seen.
-> data/monetized.json {"checked": ISO, "seen": {channel id: ISO time ads were last seen}}

Join dates: channels missing from data/created.json get the "Joined <date>" from their About page.
The join dates are filled on every run; the ads check runs at most once every 20 hours unless --force.
"""
import json, os, re, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT, CREATED = os.path.join(HERE, "data/monetized.json"), os.path.join(HERE, "data/created.json")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
now = datetime.now(timezone.utc)

try:
    prev = json.load(open(OUT))
except Exception:
    prev = {"checked": "", "seen": {}}



def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"user-agent": UA, "accept-language": "en"}),
                                  timeout=30).read().decode("utf-8", "ignore")


stats = json.load(open(os.path.join(HERE, "data/stats.json")))
official = json.load(open(os.path.join(HERE, "data/official.json")))
chans = {o["id"]: o["subs"] for o in official}
chans.update({i: r.get("subs") or 0 for i, r in stats.items() if re.fullmatch(r"UC[\w-]{22}", i)})


def ads(cid):
    """True if ads were seen on one of the channel's videos, False if none, None if it could not be read."""
    try:
        feed = get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}")
        ents = re.findall(r"<yt:videoId>([^<]+)</yt:videoId>.*?<media:title>([^<]*)</media:title>.*?views=\"(\d+)\"", feed, re.S)
        longs = sorted([e for e in ents if "#short" not in e[1].lower()] or ents, key=lambda e: -int(e[2]))
        # the channel's most-viewed videos of all time (refresh-stats.py) first, then the newest uploads
        top = [(v["id"], v.get("title", ""), str(v.get("views", 0))) for v in (stats.get(cid, {}).get("top") or [])
               if "#short" not in v.get("title", "").lower()][:3]
        seen_ids = set()
        for vid, _, _ in top + longs[:3]:
            if vid in seen_ids:
                continue
            seen_ids.add(vid)
            h = get(f"https://www.youtube.com/watch?v={vid}")
            if '"adPlacements"' in h or '"playerAds"' in h:
                return True
        return False
    except Exception:
        return None


def joined(cid):
    try:
        m = re.search(r"Joined ([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", get(f"https://www.youtube.com/channel/{cid}/about"))
    except Exception:
        return None
    return f"{m.group(3)}-{MONTHS.index(m.group(1)) + 1:02d}-{int(m.group(2)):02d}" if m else None


# join dates for new channels: every run (only channels without one are looked up)
created = json.load(open(CREATED)) if os.path.exists(CREATED) else {}
missing = [i for i in chans if i not in created]
with ThreadPoolExecutor(4) as ex:
    for i, d in zip(missing, ex.map(joined, missing)):
        if d:
            created[i] = d
json.dump(created, open(CREATED, "w"), indent=1)
print(f"join dates: {len(missing)} missing, {sum(i in created for i in missing)} found")

if "--force" not in sys.argv and prev.get("checked") and now - datetime.fromisoformat(prev["checked"]) < timedelta(hours=20):
    print(f"monetized: checked {prev['checked'][:16]}, not due")
    sys.exit(0)

check = [i for i, s in chans.items() if s >= 500]
with ThreadPoolExecutor(4) as ex:
    got = dict(zip(check, ex.map(ads, check)))
seen = {i: t for i, t in prev.get("seen", {}).items() if now - datetime.fromisoformat(t) < timedelta(days=14)}
for i, v in got.items():
    if v:
        seen[i] = now.isoformat()
json.dump({"checked": now.isoformat(), "seen": seen}, open(OUT, "w"), indent=1)
print(f"monetized: ads on {sum(bool(v) for v in got.values())} of {len(check)} channels with 500+ subscribers "
      f"({sum(v is None for v in got.values())} not read); {len(seen)} counted as monetized")

