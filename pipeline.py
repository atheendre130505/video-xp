"""Cloud job (GitHub Actions): keeps your history and queue, picks videos of the channels in channels.txt (videos.py) and
publishes the app. No videos are kept: they are picked afresh on every run. No API keys.

    python pipeline.py --data DATA_DIR --site SITE_DIR

DATA_DIR is a checkout of the repo's `data` branch:
    videoxp.db.enc      the database, encrypted (crypto_box) with VXP_PASSPHRASE
Your devices post what you watched (video id, title, position) and your queue to a keyless relay (RELAY);
each run reads what's new there. The relay keeps messages 12 hours and the workflow runs hourly.
SITE_DIR receives the GitHub Pages site:
    index.html, icon.png                    the app
    videos.json                             this run's videos, with the start of their descriptions and their Up next
    channels.json                           the channels in channels.txt: [channel id, name, subscribed?]
    state.json                              your history, queue and subscriptions (read by all devices)
Subscribing in the app adds the channel to channels.txt ("added by you"), unsubscribing takes it out; the workflow commits it.
"""
import argparse, glob, json, logging, os, re, shutil, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("pipeline")

HISTORY_MAX = 1000        # watched videos published to your devices
RELAY = "https://ntfy.envs.net/vxp-6a706fa3aaeeab939c2b3a5e"     # same as in site/index.html
SITE_URL = "https://atheendre130505.github.io/video-xp"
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
                hidden[hide["id"]] = {"name": str(hide.get("name", ""))[:100], "on": bool(hide.get("on")), "ts": float(hide["ts"])}
                if hide.get("on"):                            # not seeing it = out of channels.txt too
                    subs[hide["id"]] = {"name": hidden[hide["id"]]["name"], "on": False, "ts": float(hide["ts"]), "done": False}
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
    known = json.loads(db.kv_get("channels") or "{}")
    subs = json.loads(db.kv_get("subs") or "{}")
    apply_subs(subs, known, videos)
    db.kv_set("subs", json.dumps(subs))
    (site / "state.json").write_text(json.dumps({"generated": gen, "history": history, "queue": queue,
                                                 "subs": {k: {"on": v["on"], "ts": v["ts"]} for k, v in subs.items()},
                                                 "hidden": json.loads(db.kv_get("hidden") or "{}")},
                                                separators=(",", ":")), encoding="utf-8")
    log.info("history: %d videos, queue: %d", len(history), len(queue["ids"]))

    found, known = videos.collect(known, {h["id"] for h in history})
    rows, more = videos.described(found)
    if len(rows) >= 50:
        db.kv_set("channels", json.dumps(known))
    else:                                                     # YouTube refused this time: keep showing the last ones
        try:
            old = json.loads(urllib.request.urlopen(f"{SITE_URL}/videos.json", timeout=30).read())
            rows, more = old["rows"], old.get("more", [])
            log.warning("too few videos, keeping the %d published before", len(rows))
        except Exception as ex:
            log.warning("no videos this run (%s)", ex)
    (site / "videos.json").write_text(json.dumps({"generated": gen, "rows": rows, "more": more}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    chans = [[known[link][0], name, mine] for link, mine, name in videos.channels(names=True) if (known.get(link) or [None])[0]]
    (site / "channels.json").write_text(json.dumps({"generated": gen, "channels": chans}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    log.info("channels.json: %d channels", len(chans))


def apply_subs(subs, known, videos):
    """Subscribe / unsubscribe from the app -> channels.txt: added under "added by you", or its line taken out."""
    doc = videos.DOC.read_text(encoding="utf-8-sig")
    lines, changed = doc.splitlines(), 0
    ids = {link: (v or [None])[0] for link, v in known.items()}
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
        s["done"] = True
        changed += 1
    if changed:
        videos.DOC.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log.info("channels.txt: %d subscription changes from the app", changed)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
