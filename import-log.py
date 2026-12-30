#!/usr/bin/env python3
"""Grok Bot's upload log -> data/grok-log.txt + data/held.json for build.mjs.

Source, first that has upload rows: a path given as the first argument; the live Google Sheet
whose id is in data/live-sheet-id.txt (shared "anyone with the link", read with no login);
the newest "UPLOAD LOG*.xlsx" in ~/Downloads.
grok-log.txt uses the same line format as videos.txt, with go-live times in brackets so the
dashboard can tag channels whose videos aren't public yet.
"""
import glob, json, os, re, sys, urllib.request
from datetime import datetime
import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
# Channels taken off the dashboard on purpose; the log still mentions them.
EXCLUDE = {"Dag Heward-Mills 1999", "The Poimano- Dag Heward-Mills", "The Poimano"}

def upload_sheets(wb):
    """Tabs whose header row has a channel column and a main-video-link column."""
    out = []
    for ws in wb:
        head = [str(c or "").strip().lower() for c in next(ws.iter_rows(max_row=1, values_only=True), ())]
        if "channel" in head and any("main" in h and "link" in h for h in head):
            out.append((ws, head))
    return out


def live_sheet():
    try:
        sid = open(os.path.join(HERE, "data/live-sheet-id.txt")).read().strip()
    except OSError:
        return None
    path = os.path.join(HERE, "data/.live-sheet.xlsx")
    tmp = os.path.join(HERE, "data/.live-sheet.new.xlsx")  # openpyxl needs an .xlsx name
    try:
        urllib.request.urlretrieve(f"https://docs.google.com/spreadsheets/d/{sid}/export?format=xlsx", tmp)
        wb = openpyxl.load_workbook(tmp, data_only=True)
        os.replace(tmp, path)
    except Exception as e:
        # Not readable (e.g. the sheet's link sharing was turned off): use the last good copy, never
        # an older Downloads file, so a sharing change can't roll the dashboard back.
        if os.path.exists(tmp):
            os.remove(tmp)
        print(f"  !! LIVE SHEET NOT READABLE ({type(e).__name__}) - check its sharing is 'Anyone with the link'.")
        if os.path.exists(path):
            print("  using the last good copy of the live sheet")
            return path
        return None
    if not any(ws.max_row > 1 for ws, _ in upload_sheets(wb)):
        print("  live sheet has no upload rows yet; falling back to Downloads")
        return None
    return path


downloads = glob.glob(os.path.expanduser("~/Downloads/UPLOAD LOG*.xlsx"))
src = (sys.argv[1] if len(sys.argv) > 1 else None) or live_sheet() or (max(downloads, key=os.path.getmtime) if downloads else None)
if not src:  # on the server there is no Downloads folder: keep the last imported log
    print("no upload log available; keeping the previous data/grok-log.txt")
    sys.exit(0)
wb = openpyxl.load_workbook(src, data_only=True)


def when(v):
    """'2026-10-01 19:00' -> '1 Oct 19:00'; anything else ('Not logged', 'No Short') -> None."""
    try:
        d = datetime.strptime(str(v).strip()[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return f"{d.day} {d:%b %H:%M}"


def col(head, *words):
    return next((i for i, h in enumerate(head) if all(w in h for w in words)), None)


lines = []
for ws, head in upload_sheets(wb):
    c = dict(name=col(head, "channel"), main=col(head, "main", "link"), short=col(head, "short", "link"),
             mt=col(head, "main", "live"), st=col(head, "short", "live"), status=col(head, "status"))
    get = lambda r, k: r[c[k]] if c[k] is not None and c[k] < len(r) else None
    for r in ws.iter_rows(min_row=2, values_only=True):
        name, main, short, status = get(r, "name"), get(r, "main"), get(r, "short"), get(r, "status")
        if not name or name in EXCLUDE or (status and "Duplicate" in status):
            continue
        links = [main] if main else []
        if short and str(short).startswith("http"):
            links.append(f"Short {short}")
        if not links:
            continue
        m, s = when(get(r, "mt")), when(get(r, "st"))
        at = ", ".join(x for x in (m, s and f"Short {s}") if x)
        lines.append(f"{name}{f' ({at})' if at else ''}: {', '.join(links)}")

# Every channel, from the "All channels" tab (account, channel, channel link, …, status): a channel
# link puts it on the dashboard even before its first upload.
seen, channel_lines, phone_status, not_counted = {}, [], {}, []
if "All channels" in wb.sheetnames:
    ws = wb["All channels"]
    head = [str(x or "").strip().lower() for x in next(ws.iter_rows(max_row=1, values_only=True))]
    ci, li, si = col(head, "channel"), col(head, "link"), col(head, "status")
    # "Verified (custom thumbnails)": Grok's phone-verification status per channel
    vi = next((i for i, h in enumerate(head) if h.startswith("verified")), None)
    for r in ws.iter_rows(min_row=2, values_only=True):
        name, link = r[ci], r[li]
        if vi is not None and name and vi < len(r) and r[vi]:
            phone_status[str(name).strip()] = str(r[vi]).strip()
        if name and si is not None and r[si] in ("Skipped", "Channel removed"):
            not_counted.append(str(name).strip())  # Grok skipped it, or YouTube removed it: not shown, not counted
        if not name or not link or name in EXCLUDE or (si is not None and r[si] in ("Skipped", "Channel removed")):
            continue
        handle = re.search(r"youtube\.com/(@[\w.-]+|channel/[\w-]+)", str(link))
        if not handle:
            continue
        # Two different channels can share a name ("Stir It Up"): key the later one by its handle.
        key = name if name not in seen or seen[name] == handle.group(1) else f"{name} [{handle.group(1)}]"
        seen.setdefault(name, handle.group(1))
        channel_lines.append(f"{key}: https://www.youtube.com/{handle.group(1)}")

# "New Channels" tab (Grok, from 2026-12-30): date, channel name, old name, channel ID, handle, channel
# URL, Google account, category, status, notes. Only name + link are used (the Gmail column never leaves).
if "New Channels" in wb.sheetnames:
    ws = wb["New Channels"]
    head = [str(x or "").strip().lower() for x in next(ws.iter_rows(max_row=1, values_only=True))]
    ni = next((i for i, h in enumerate(head) if h == "channel name"), None)
    ui = next((i for i, h in enumerate(head) if h == "channel url"), None)
    si = next((i for i, h in enumerate(head) if h == "status"), None)
    have = " ".join(channel_lines).lower()
    for r in ws.iter_rows(min_row=2, values_only=True):
        if ni is None or ui is None or ni >= len(r) or ui >= len(r):
            break
        name, link = r[ni], r[ui]
        if not name or not link or (si is not None and si < len(r) and r[si] in ("Skipped", "Channel removed")):
            continue
        name = str(name).strip()
        handle = re.search(r"youtube\.com/(@[\w.-]+|channel/[\w-]+)", str(link))
        if not handle or handle.group(1).lower() in have:
            continue
        key = name if name not in seen else f"{name} [{handle.group(1)}]"
        seen.setdefault(name, handle.group(1))
        channel_lines.append(f"{key}: https://www.youtube.com/{handle.group(1)}")
        have += " " + handle.group(1).lower()

# Channels that are ours but not on Grok's sheet. Dag Heward-Mills Xtra is a network channel, not an
# official one (the user, 2026-12-20).
for name, url in [("Dag Heward-Mills Xtra", "https://www.youtube.com/@DagHeward-MillsXtra")]:
    if name not in seen and not any(url.split("/")[-1].lower() in l.lower() for l in channel_lines):
        seen[name] = url.split("/")[-1]
        channel_lines.append(f"{name}: {url}")

# Office channels tab: who manages which channels, from the "Account" column of "All channels".
# Gmail addresses never reach the website: ~/1000-channels/office-people.json (private, not on GitHub)
# turns each account into the person's name; an account without a name shows as "Account N".
office = {}
if "All channels" in wb.sheetnames:
    ws = wb["All channels"]
    head = [str(x or "").strip().lower() for x in next(ws.iter_rows(max_row=1, values_only=True))]
    ai, ci, si = col(head, "account"), col(head, "channel"), col(head, "status")
    for r in ws.iter_rows(min_row=2, values_only=True):
        if ai is None or ci is None or len(r) <= max(ai, ci) or not r[ai] or not r[ci]:
            continue
        if si is not None and si < len(r) and r[si] in ("Skipped", "Channel removed"):
            continue
        office.setdefault(str(r[ai]).strip().lower(), []).append(str(r[ci]).strip())
try:
    cfg = json.load(open(os.path.expanduser("~/1000-channels/office-people.json")))
except Exception:
    cfg = {}
people = {k.lower(): v for k, v in cfg.items() if "@" in k and isinstance(v, str)}
office_accts = {a.lower() for a in cfg.get("_office", [])}
# Only channels from accounts that are not the office's own: they leave the main dashboard (tiles,
# Newest, totals) and appear only on the Office channels tab, one group per account.
unknown = iter(range(1, 1000))
office_out = []
for acct in sorted(office):
    if acct not in office_accts:
        continue
    office_out.append({"name": people.get(acct) or "Unknown", "channels": office[acct]})
# several unnamed accounts: Unknown 1, Unknown 2, ...
if sum(p["name"] == "Unknown" for p in office_out) > 1:
    for p in office_out:
        if p["name"] == "Unknown":
            p["name"] = f"Unknown {next(unknown)}"
# Office people's own tabs in Grok's sheet ("Lincoln", "Natalie", ...): row 1 "Date of update", row 2 the
# header (Channel, Channel link, ...). The tab name is the person; their channels go to the Office
# channels tab only, and still count in every total. Channels without a link yet are listed by name.
for ws in wb:
    first = next(ws.iter_rows(max_row=1, values_only=True), ())
    if not first or str(first[0] or "").strip().lower() != "date of update":
        continue
    head = [str(x or "").strip().lower() for x in next(ws.iter_rows(min_row=2, max_row=2, values_only=True), ())]
    ci, li = col(head, "channel"), col(head, "link")
    if ci is None or li is None:
        continue
    names = []
    for r in ws.iter_rows(min_row=3, values_only=True):
        if len(r) <= ci or not r[ci]:
            continue
        name = str(r[ci]).strip()
        names.append(name)
        handle = re.search(r"youtube\.com/(@[\w.-]+|channel/[\w-]+)", str(r[li] or "") if li < len(r) else "")
        if handle and name not in seen:
            seen[name] = handle.group(1)
            channel_lines.append(f"{name}: https://www.youtube.com/{handle.group(1)}")
    if names:
        office_out.append({"name": ws.title.strip(), "channels": names})
json.dump(office_out, open(os.path.join(HERE, "data/office.json"), "w"), indent=1, ensure_ascii=False)

# Channels in other languages, from Grok's "Other languages" tab (channel, language, channel link, ...):
# they join the dashboard under "Other Languages" and count in every total.
other_langs = []
if "Other languages" in wb.sheetnames:
    ws = wb["Other languages"]
    head = [str(x or "").strip().lower() for x in next(ws.iter_rows(max_row=1, values_only=True))]
    ci, li = col(head, "channel"), col(head, "link")
    for r in ws.iter_rows(min_row=2, values_only=True):
        if ci is None or li is None or not r[ci] or not r[li]:
            continue
        handle = re.search(r"youtube\.com/(@[\w.-]+|channel/[\w-]+)", str(r[li]))
        name = str(r[ci]).strip()
        if handle and name not in seen:
            seen[name] = handle.group(1)
            channel_lines.append(f"{name}: https://www.youtube.com/{handle.group(1)}")
            other_langs.append(name)
json.dump(not_counted, open(os.path.join(HERE, "data/not-counted.json"), "w"), indent=1, ensure_ascii=False)
json.dump(other_langs, open(os.path.join(HERE, "data/other-languages.json"), "w"), indent=1, ensure_ascii=False)

# Channels the user says are not on hold, whatever the log's "Held or blocked" tab still says.
NOT_HELD = {"Many Are Called"}

# Held/blocked uploads, by channel, with a short reason for the tile.
REASONS = [(r"phone", "phone check"), (r"not created|renamed", "channel not created"),
           (r"account (unknown|unclear)", "owner account unknown"), (r"processing", "processing stuck")]
held = {}
for r in (wb["Held or blocked"].iter_rows(min_row=2, values_only=True) if "Held or blocked" in wb.sheetnames else []):
    name, reason = r[0], str(r[3] or "")
    if not name or name in EXCLUDE or name in NOT_HELD:
        continue
    why = next((label for pat, label in REASONS if re.search(pat, reason, re.I)), "on hold")
    held.setdefault(name, {})
    held[name][why] = held[name].get(why, 0) + 1

updated = next((r[1] for r in wb["Summary"].iter_rows(values_only=True) if r[0] == "Upload log, updated"), "") \
    if "Summary" in wb.sheetnames else datetime.now().strftime("%Y-%m-%d %H:%M (live sheet)")
if phone_status:
    json.dump(phone_status, open(os.path.join(HERE, "data/phone-status.json"), "w"), indent=1, ensure_ascii=False)
with open(os.path.join(HERE, "data/grok-log.txt"), "w") as f:
    f.write(f"# Generated by import-log.py from {os.path.basename(src)} (log updated {updated}). Do not edit.\n")
    if channel_lines:
        f.write(f"created: {len(channel_lines)}\n")
    f.write("\n".join(lines + channel_lines) + "\n")
with open(os.path.join(HERE, "data/held.json"), "w") as f:
    json.dump({"updated": updated, "channels": held}, f, indent=1)
print(f"{len(lines)} upload lines, {len(channel_lines)} channels, {len(held)} with held uploads <- {os.path.basename(src)} ({updated})")
