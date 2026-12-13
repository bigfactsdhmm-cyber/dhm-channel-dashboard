#!/usr/bin/env python3
"""Which channels are live on YouTube right now (Channels live now button). No API quota.

Every channel's public /live page is opened: when the channel is streaming, YouTube serves the stream's
watch page ("isLive":true, a viewer count). A scheduled (upcoming) stream is not counted as live.
Writes data/live-now.json:
  {"checked": ISO, "count": N, "live": [{id, name, video, title, viewers, since}],
   "ended": [{id, name, video, title, since, ended}]}   (streams that stopped in the last 24 h)
and shows a Mac notification when a channel goes live or goes off. A page that cannot be read keeps
its last answer; if YouTube starts refusing requests (429) the run stops and keeps the last list.
"""
import html, json, os, re, subprocess, sys, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data/live-now.json")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
now = datetime.now(timezone.utc)


def channels():
    """{id: name} for every channel on the dashboard: network tiles, official and office channels."""
    js = open(os.path.join(HERE, "channels.js"), encoding="utf-8").read()
    out = {}
    for key in ("OFFICIAL", "CHANNELS", "OFFICE"):
        m = re.search(rf"^window\.{key} = (.*?);\n(?=window\.|\Z)", js, re.S | re.M)
        if not m:
            continue
        data = json.loads(m.group(1))
        items = [c for p in data for c in p.get("channels", [])] if key == "OFFICE" else data
        for c in items:
            if isinstance(c, dict) and re.fullmatch(r"UC[\w-]{22}", c.get("id") or ""):
                out.setdefault(c["id"], c["name"].strip())
    return out


class Refused(Exception):
    pass


def check(cid):
    """{video, title, viewers} if live, False if not, None if the page could not be read."""
    try:
        h = urllib.request.urlopen(urllib.request.Request(
            f"https://www.youtube.com/channel/{cid}/live", headers={"user-agent": UA, "accept-language": "en"}),
            timeout=30).read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise Refused()
        return None
    except Exception:
        return None
    can = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', h)
    if not can or '"isLive":true' not in h or '"isUpcoming":true' in h:
        return False
    title = re.search(r'<meta name="title" content="([^"]*)"', h)
    viewers = re.search(r'"originalViewCount":"(\d+)"', h)
    return {"video": can.group(1), "title": html.unescape(title.group(1)) if title else "",
            "viewers": int(viewers.group(1)) if viewers else None}


def notify(text):
    subprocess.run(["osascript", "-e", f'display notification {json.dumps(text)} with title "Channels live now"'],
                   capture_output=True)


try:
    prev = json.load(open(OUT))
except Exception:
    prev = {"live": [], "ended": []}
was = {x["id"]: x for x in prev.get("live", [])}

chans = channels()
refused = False


def safe(cid):
    global refused
    if refused:
        return None
    try:
        return check(cid)
    except Refused:
        refused = True
        return None


with ThreadPoolExecutor(4) as ex:
    got = dict(zip(chans, ex.map(safe, chans)))
if refused:
    print(f"live now: YouTube is refusing requests (429) - kept the last list ({len(was)} live)")
    sys.exit(0)

live, ended = [], [e for e in prev.get("ended", []) if now - datetime.fromisoformat(e["ended"]) < timedelta(hours=24)]
for cid, name in chans.items():
    r = got.get(cid)
    old = was.get(cid)
    if r is None and old:  # not read: keep the last answer
        live.append(old)
        continue
    if r:
        same = old and old.get("video") == r["video"]
        live.append({"id": cid, "name": name, **r, "since": old["since"] if same else now.isoformat()})
        if not old:
            notify(f"{name} is LIVE: {r['title']}")
        elif not same:  # a new stream replaced the old one
            ended.insert(0, {**old, "ended": now.isoformat()})
    elif old:
        ended.insert(0, {**old, "ended": now.isoformat()})
        notify(f"{name} went OFF (live since {datetime.fromisoformat(old['since']).astimezone():%H:%M})")
live.sort(key=lambda x: -(x.get("viewers") or 0))
json.dump({"checked": now.isoformat(), "count": len(live), "live": live, "ended": ended[:40]},
          open(OUT, "w"), indent=1, ensure_ascii=False)
unread = sum(v is None for v in got.values())
print(f"live now: {len(live)} of {len(chans)} channels live ({unread} pages not read)"
      + (f": {', '.join(x['name'] for x in live)}" if live else ""))
