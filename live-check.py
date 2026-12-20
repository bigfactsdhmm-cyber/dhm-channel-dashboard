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
LIVE_OFFICIAL = {"UCPX9bmZp9xCtGrOq1X_ybOA"}  # Dag Heward-Mills Xtra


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
            # official channels are not followed live (Xtra was moved to the network channels on 2026-12-20)
            if key == "OFFICIAL" and c.get("id") not in LIVE_OFFICIAL:
                continue
            # the Other Languages channels are not followed live either (the user's choice)
            if isinstance(c, dict) and c.get("category") == "Other Languages":
                continue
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


def still_live(videos):
    """Video ids YouTube's API still reports as broadcasting. The /live page sometimes comes back without
    the live markers for one check (Xtra flickered off on 2026-12-16), so a stream only counts as off
    once the API agrees. If the API can't be asked, nothing is confirmed off this round."""
    if not videos:
        return set()
    try:
        import warnings
        warnings.filterwarnings("ignore")
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
        creds = Credentials.from_authorized_user_file(os.path.expanduser("~/youtube-cleanup/token_faithflix.json"))  # own Google project/quota (Faith Flix), not the shared one
        if not creds.valid:
            creds.refresh(Request())
        yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
        items = yt.videos().list(part="snippet,liveStreamingDetails", id=",".join(videos[:50])).execute().get("items", [])
        return {v["id"] for v in items if v["snippet"].get("liveBroadcastContent") == "live"
                and not v.get("liveStreamingDetails", {}).get("actualEndTime")}
    except Exception as e:
        print(f"  (could not confirm streams going off: {str(e)[:80]})")
        return set(videos)


holding = still_live([was[c]["video"] for c in chans if was.get(c) and got.get(c) is False])
for cid, name in chans.items():
    r = got.get(cid)
    old = was.get(cid)
    if old and (r is None or (r is False and old["video"] in holding)):  # not read / still live per API: keep it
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
# Total views of each live stream (everyone who has opened it, not just those watching now) and the
# real start time, from the YouTube API (videos.list: 1 quota unit per 50 streams). Skipped quietly
# when the API is unavailable (quota used up, no token).
def api_details(ids):
    import warnings
    warnings.filterwarnings("ignore")
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_file(os.path.expanduser("~/youtube-cleanup/token_faithflix.json"))  # own Google project/quota (Faith Flix), not the shared one
    if not creds.valid:
        creds.refresh(Request())
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    out = {}
    for i in range(0, len(ids), 50):
        for v in yt.videos().list(part="statistics,liveStreamingDetails", id=",".join(ids[i:i + 50])).execute().get("items", []):
            d = v.get("liveStreamingDetails", {})
            out[v["id"]] = {"views": int(v.get("statistics", {}).get("viewCount", 0) or 0),
                            "viewers": int(d["concurrentViewers"]) if d.get("concurrentViewers") else None,
                            "start": d.get("actualStartTime")}
    return out


try:
    det = api_details([x["video"] for x in live]) if live else {}
except Exception as e:
    det = {}
    print(f"  (stream totals not read: {str(e)[:80]})")
for x in live:
    d = det.get(x["video"])
    if not d and was.get(x["id"], {}).get("video") == x["video"]:
        # API not available (daily quota used up): keep the last numbers instead of showing nothing
        for k in ("views", "viewers"):
            if was[x["id"]].get(k) is not None and x.get(k) is None:
                x[k] = was[x["id"]][k]
        if was[x["id"]].get("views") is not None:
            x["views"] = was[x["id"]]["views"]
    if d:
        x["views"] = d["views"]
        if d["viewers"] is not None:
            x["viewers"] = d["viewers"]
        if d["start"]:
            x["since"] = datetime.fromisoformat(d["start"].replace("Z", "+00:00")).isoformat()
live.sort(key=lambda x: -(x.get("viewers") or 0))
# "Went off" keeps every stream that really ended in the last 24 h, even if the channel is live again
# (the user wants that history). False "off" readings no longer get in: the API must confirm the end.
json.dump({"checked": now.isoformat(), "count": len(live), "live": live, "ended": ended[:40]},
          open(OUT, "w"), indent=1, ensure_ascii=False)
unread = sum(v is None for v in got.values())
print(f"live now: {len(live)} of {len(chans)} channels live ({unread} pages not read)"
      + (f": {', '.join(x['name'] for x in live)}" if live else ""))
