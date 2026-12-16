"""Cloud job (GitHub Actions): keeps your history and queue, fetches YouTube's current recommendations (recommend.py) and
publishes the app. No videos are kept: the recommendations are replaced on every run. No API keys.

    python pipeline.py --data DATA_DIR --site SITE_DIR

DATA_DIR is a checkout of the repo's `data` branch:
    videoxp.db.enc      the database, encrypted (crypto_box) with VXP_PASSPHRASE
Your devices post what you watched (video id, title, position) and your queue to a keyless relay (RELAY);
each run reads what's new there. The relay keeps messages 12 hours and the workflow runs hourly.
SITE_DIR receives the GitHub Pages site:
    index.html, channels.txt, icon.png      the app
    recs.json                               YouTube's recommendations of this run, with their ratings; the app filters them
    state.json                              your history and queue (read by all devices)
"""
import argparse, glob, json, logging, os, re, shutil, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("pipeline")

HISTORY_MAX = 1000        # watched videos published to your devices
RELAY = "https://ntfy.sh/vxp-6a706fa3aaeeab939c2b3a5e"     # same as in site/index.html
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
    try:
        with urllib.request.urlopen(f"{RELAY}/json?poll=1&since={since}", timeout=30) as r:
            lines = r.read().decode("utf-8").splitlines()
    except Exception as ex:
        log.warning("relay not reachable (%s); next run will catch up", ex)
        return
    n, last, queue = 0, None, None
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
    if last:
        db.kv_set("relay_since", last)
    log.info("relay: %d events from %d messages", n, len(lines))


# ---------------- what the app downloads ----------------
def export_site(site):
    import db
    site.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "channels.txt", "icon.png"):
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
    (site / "state.json").write_text(json.dumps({"generated": gen, "history": history, "queue": queue},
                                                separators=(",", ":")), encoding="utf-8")
    log.info("history: %d videos, queue: %d", len(history), len(queue["ids"]))

    # start from the app's built-in good videos, and what you watched at least half of lately
    import recommend
    seeds = re.search(r'const SEEDS = "([^"]+)"', (ROOT / "site" / "index.html").read_text(encoding="utf-8"))[1].split()
    watched = [h["id"] for h in history[:60] if h["d"] and (h["pos"] or 0) > h["d"] / 2][:12]
    seen = {h["id"] for h in history}
    recs = [r for r in recommend.rated(recommend.recommendations(seeds, watched)) if r[0] not in seen]
    if len(recs) < 50:                                        # YouTube refused this time: keep showing the last ones
        try:
            recs = json.loads(urllib.request.urlopen(f"{SITE_URL}/recs.json", timeout=30).read())["rows"]
            log.warning("too few recommendations, keeping the %d published before", len(recs))
        except Exception as ex:
            log.warning("no recommendations this run (%s)", ex)
    (site / "recs.json").write_text(json.dumps({"generated": gen, "rows": recs}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
