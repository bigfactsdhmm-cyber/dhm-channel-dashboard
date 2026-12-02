#!/usr/bin/env python3
"""Which YouTube channels have YouTube's verified tick, from each channel's public page (no API quota).

The tick sits next to the channel name in the page header ("CHECK_CIRCLE_FILLED" in the header title).
Ticks inside video lists belong to whoever uploaded those videos, so only the header is read.
Writes data/verified.json: {"checked": ISO time, "ids": {channel id: true/false}}.
A page that cannot be read keeps its last answer. Runs at most once every 20 hours unless --force.
"""
import json, os, re, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data/verified.json")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
now = datetime.now(timezone.utc)

try:
    prev = json.load(open(OUT))
except Exception:
    prev = {"checked": "", "ids": {}}
if "--force" not in sys.argv and prev.get("checked") and now - datetime.fromisoformat(prev["checked"]) < timedelta(hours=20):
    print(f"verified ticks: checked {prev['checked'][:16]}, not due ({sum(prev['ids'].values())} with a tick)")
    sys.exit(0)

stats = json.load(open(os.path.join(HERE, "data/stats.json")))
official = json.load(open(os.path.join(HERE, "data/official.json")))
ids = [i for i in stats if re.fullmatch(r"UC[\w-]{22}", i)] + [o["id"] for o in official]


def tick(cid):
    try:
        html = urllib.request.urlopen(urllib.request.Request(
            f"https://www.youtube.com/channel/{cid}", headers={"user-agent": UA, "accept-language": "en"}),
            timeout=30).read().decode("utf-8", "ignore")
    except Exception:
        return None
    i = html.find('"pageHeaderRenderer":{')
    if i < 0:
        return None
    head = html[i:i + 20000]
    t = head.find('"title":{"dynamicTextViewModel"')
    if t < 0:
        return None
    # the title block ends where the avatar starts
    end = head.find('"image":{"decoratedAvatarViewModel"', t)
    return "CHECK_CIRCLE_FILLED" in head[t:end if end > 0 else t + 3000]


with ThreadPoolExecutor(4) as ex:
    got = dict(zip(ids, ex.map(tick, ids)))
failed = [i for i, v in got.items() if v is None]
out = {i: (v if v is not None else prev["ids"].get(i, False)) for i, v in got.items()}
json.dump({"checked": now.isoformat(), "ids": out}, open(OUT, "w"), indent=1)
print(f"verified ticks: {sum(out.values())} of {len(out)} channels, {len(failed)} pages not read")
