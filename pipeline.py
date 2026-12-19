"""Cloud job (GitHub Actions): keeps your history, queue, kept videos and shelf, plans the forty videos of each day (videos.py)
and publishes the app. No API keys.

    python pipeline.py --data DATA_DIR --site SITE_DIR

DATA_DIR is a checkout of the repo's `data` branch:
    videoxp.db.enc      the database, encrypted (crypto_box) with VXP_PASSPHRASE
Your devices post what you watched (video id, title, position), keep, queue, and your shelf changes to a keyless relay (RELAY);
each run reads what's new there. The relay keeps messages 12 hours and the workflow runs hourly.
SITE_DIR receives the GitHub Pages site:
    index.html, icon.png                    the app
    today.json                              the programme: forty videos for each day, a week ahead
    archive.json                            everything (up to 1,500 a channel) the shelf channels published
    channels.json                           the channels in channels.txt: [channel id, name, on the shelf?]
    catalog.json                            three examples of every channel that isn't on the shelf
    state.json                              your history, queue, kept videos and shelf changes (read by all devices)
Changing the shelf in the app changes channels.txt; the workflow commits it.
"""
import argparse, datetime, glob, json, logging, os, re, shutil, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("pipeline")

HISTORY_MAX = 1000        # watched videos published to your devices
RELAY = "https://ntfy.envs.net/vxp-6a706fa3aaeeab939c2b3a5e"     # same as in site/index.html
HOME = datetime.timezone(datetime.timedelta(hours=5, minutes=30))     # your day starts at midnight in India
QUEUE_MAX = 250           # same as in site/index.html (the list must fit in one 4 KB relay message)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--site", required=True)
    a = ap.parse_args()
    data, site = Path(a.data), Path(a.site)
    pw = os.environ["VXP_PASSPHRASE"]
    work = Path(tempfile.mkdtemp())
    os.environ["VXP_DB"] = str(work / "videoxp.db")

    import crypto_box
    enc = data / "videoxp.db.enc"
    if enc.exists():
        crypto_box.decrypt_file(enc, work / "videoxp.db", pw)
        log.info("database decrypted (%.1f MB)", (work / "videoxp.db").stat().st_size / 1e6)
    import db
    db.init()

    processed = ingest_events(data, pw)
    ingest_relay()
    export_site(site)

    db.vacuum()
    crypto_box.encrypt_file(work / "videoxp.db", enc, pw)
    for f in processed:
        f.unlink()
    log.info("encrypted database written (%.1f MB)", enc.stat().st_size / 1e6)


# ---------------- what you watched, from your devices ----------------
def ingest_events(data, pw):
    import crypto_box, db
    files = sorted(glob.glob(str(data / "events" / "*.json")))
    n = 0
    for f in files:
        try:
            batch = json.loads(crypto_box.decrypt(Path(f).read_bytes(), pw)).get("events", [])
        except Exception as ex:
            log.warning("can't read %s (%s); skipping", f, ex)
            continue
        db.add_events(batch)
        n += len(batch)
    log.info("ingested %d events from %d uploads", n, len(files))
    return [Path(f) for f in files]


def ingest_relay():
    """What your devices posted since the last run (watched to X s, your queue)."""
    import db
    since = db.kv_get("relay_since") or "12h"
    if db.kv_get("relay_url") != RELAY:                       # a new relay: its message ids are its own
        since = "12h"
        db.kv_set("relay_url", RELAY)
    try:
        with urllib.request.urlopen(f"{RELAY}/json?poll=1&since={since}", timeout=30) as r:
            lines = r.read().decode("utf-8").splitlines()
    except Exception as ex:
        log.warning("relay not reachable (%s); next run will catch up", ex)
        return
    n, last, queue = 0, None, None
    subs = json.loads(db.kv_get("subs") or "{}")              # channel id -> {name, on, ts}: newest wins
    hidden = json.loads(db.kv_get("hidden") or "{}")          # channels you chose not to see, the same way
    kept = json.loads(db.kv_get("kept") or "{}")              # video id -> {on, ts, t, c, d, ch}
    for line in lines:
        try:
            m = json.loads(line)
            if m.get("event") != "message":
                continue
            last = m["id"]
            body = json.loads(m["message"])
            q = body.get("queue")                             # your whole queue, newest edit wins
            if isinstance(q, dict) and isinstance(q.get("ids"), list) and (not queue or q["ts"] > queue["ts"]):
                queue = {"ts": float(q["ts"]), "ids": [v for v in q["ids"] if isinstance(v, str)][:QUEUE_MAX]}
            sub = body.get("sub")
            if isinstance(sub, dict) and re.fullmatch(r"UC[\w-]{22}", str(sub.get("id"))) and float(sub.get("ts", 0)) > subs.get(sub["id"], {}).get("ts", 0):
                subs[sub["id"]] = {"name": str(sub.get("name", ""))[:100], "on": bool(sub.get("on")), "ts": float(sub["ts"]), "done": False}
            hide = body.get("hide")
            if isinstance(hide, dict) and re.fullmatch(r"UC[\w-]{22}", str(hide.get("id"))) and float(hide.get("ts", 0)) > hidden.get(hide["id"], {}).get("ts", 0):
                hidden[hide["id"]] = {"name": str(hide.get("name", ""))[:100], "on": bool(hide.get("on")), "was": bool(hide.get("was")), "ts": float(hide["ts"])}
                if hide.get("on"):                            # not seeing it = out of channels.txt too
                    subs[hide["id"]] = {"name": hidden[hide["id"]]["name"], "on": False, "ts": float(hide["ts"]), "done": False}
            for k in body.get("keep") or []:
                if re.fullmatch(r"[\w-]{11}", str(k.get("id"))) and float(k.get("ts", 0)) > kept.get(k["id"], {}).get("ts", 0):
                    kept[k["id"]] = {"on": bool(k.get("on")), "ts": float(k["ts"]), "t": str(k.get("t") or "")[:200], "c": str(k.get("c") or "")[:100],
                                     "d": k.get("d") or 0, "ch": str(k.get("ch") or "")[:24]}
            events = [e for e in body.get("events", []) if isinstance(e, dict) and e.get("id")]
        except Exception:
            continue
        db.add_events(events)
        # remember the titles of what you watched, for your history
        for e in events:
            if e.get("t"):
                db.add_candidates("", [{"id": e["id"], "title": e["t"], "channel": e.get("c"), "duration": e.get("duration")}], "watched")
        n += len(events)
    if queue and queue["ts"] > json.loads(db.kv_get("queue") or '{"ts":0}')["ts"]:
        db.kv_set("queue", json.dumps(queue))
    db.kv_set("subs", json.dumps(subs))
    db.kv_set("hidden", json.dumps(hidden))
    db.kv_set("kept", json.dumps(kept))
    if last:
        db.kv_set("relay_since", last)
    log.info("relay: %d events from %d messages", n, len(lines))


# ---------------- what the app downloads ----------------
def export_site(site):
    import db
    site.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "icon.png"):
        shutil.copy(ROOT / "site" / name, site / name)
    gen = int(time.time())

    # state for all your devices: everything you watched (newest first) and your queue
    hist = {}
    for e in db.events():                                     # oldest first -> the latest report wins
        h = hist.setdefault(e["video_id"], {"x": 0})
        h["ts"], h["pos"] = e["ts"], e["pos"] or h.get("pos") or 0
        h["x"] = 0 if e["liked"] is None else 1               # rated in an earlier version: done with, not "unfinished"
    info = {r["id"]: r for r in db.q("""SELECT id, title, channel, duration FROM videos
                                        WHERE id IN (SELECT DISTINCT video_id FROM events)""")}
    history = [{"id": v, "t": info[v]["title"], "c": info[v]["channel"], "d": info[v]["duration"], **h}
               for v, h in sorted(hist.items(), key=lambda kv: -(kv[1]["ts"] or 0)) if v in info][:HISTORY_MAX]
    queue = json.loads(db.kv_get("queue") or '{"ts":0,"ids":[]}')
    import videos
    get = lambda key: json.loads(db.kv_get(key) or "{}")
    known, subs, hidden = get("channels"), get("subs"), get("hidden")
    apply_subs(subs, hidden, known, videos)
    db.kv_set("subs", json.dumps(subs))

    def publish(name, **data):
        (site / name).write_text(json.dumps({"generated": gen, **data}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    publish("state.json", history=history, queue=queue, hidden=hidden, kept=get("kept"),
            subs={k: {"on": v["on"], "ts": v["ts"], "name": v["name"]} for k, v in subs.items()})
    log.info("history: %d videos, queue: %d, kept: %d", len(history), len(queue["ids"]), sum(k["on"] for k in get("kept").values()))

    # everything below is kept in the database too, so when YouTube refuses, the last state is published again
    known = videos.identify(known)
    doc = [(known[link], name, mine) for link, mine, name in videos.channels(names=True) if link in known]
    shelf = list(dict.fromkeys(c for c, _, mine in doc if mine))
    others = list(dict.fromkeys(c for c, _, mine in doc if not mine and c not in shelf))
    arc = videos.archive(get("archive"), shelf)
    for c, name, _ in doc:                                    # your own note in channels.txt names it
        if name and c in arc:
            arc[c]["name"] = name
    plan = videos.programme(get("programme"), arc, {h["id"] for h in history}, datetime.datetime.now(HOME).date())
    cat = videos.catalogue(get("catalogue"), others)
    for key, value in (("channels", known), ("archive", arc), ("programme", plan), ("catalogue", cat)):
        db.kv_set(key, json.dumps(value, ensure_ascii=False))

    yesterday = str(datetime.datetime.now(HOME).date() - datetime.timedelta(1))
    names = {c: name or arc.get(c, {}).get("name") or (cat[c][2] if c in cat else "") for c, name, _ in doc}
    publish("today.json", days={d: rows for d, rows in plan["days"].items() if d >= yesterday})
    publish("archive.json", channels={c: a["rows"] for c, a in arc.items()})
    publish("channels.json", channels=[[c, names[c], True] for c in shelf] + [[c, names[c], False] for c in others])
    publish("catalog.json", channels={c: v[1] for c, v in cat.items()})


BACK = "# ===== taken off your shelf ====="


def apply_subs(subs, hidden, known, videos):
    """Shelf changes from the app -> channels.txt: on = under "added by you"; off = back to the catalogue; dropped = its line taken out."""
    doc = videos.DOC.read_text(encoding="utf-8-sig")
    lines, changed = doc.splitlines(), 0
    ids = {link: v[0] if isinstance(v, list) else v for link, v in known.items()}
    def cid_of(line):
        m = videos.LINK.search(line)
        if not m:
            return None
        link = videos.norm(m[0])
        return re.search(r"UC[\w-]{22}", link)[0] if re.search(r"/channel/UC[\w-]{22}", link) else ids.get(link)
    for cid, s in subs.items():
        if s.get("done"):
            continue
        here = [i for i, l in enumerate(lines) if not l.startswith("#") and cid_of(l) == cid]
        mine_at = next((i for i, l in enumerate(lines) if l.startswith("# =====") and "added by you" in l), None)
        end_mine = next((i for i, l in enumerate(lines) if i > (mine_at or 0) and l.startswith("# =====") and "added by you" not in l and "your subscriptions" not in l), len(lines))
        if s["on"]:
            if any(mine_at is not None and mine_at < i < end_mine for i in here):
                s["done"] = True
                continue
            for i in reversed(here):                          # in a lower section: move it up
                del lines[i]
            if mine_at is None:
                lines[0:0] = ["# ===== added by you =====", ""]
                mine_at = 0
            lines.insert(mine_at + 1, f"https://www.youtube.com/channel/{cid}   {s['name']}".rstrip())
        else:
            for i in reversed(here):
                del lines[i]
            if not hidden.get(cid, {}).get("on"):
                if BACK not in lines:
                    lines += ["", BACK]
                lines.insert(lines.index(BACK) + 1, f"https://www.youtube.com/channel/{cid}   {s['name']}".rstrip())
        s["done"] = True
        changed += 1
    if changed:
        videos.DOC.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log.info("channels.txt: %d subscription changes from the app", changed)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
