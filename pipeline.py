"""Cloud pipeline (GitHub Actions): what you watched in -> crawl -> sort into domains -> library out. No API keys.

    python pipeline.py --data DATA_DIR --site SITE_DIR [--quick]

DATA_DIR is a checkout of the repo's `data` branch:
    videoxp.db.enc      the whole database, encrypted (crypto_box) with VXP_PASSPHRASE
Your devices post what you watched (video id, position) and your queue to a keyless relay (RELAY);
each run reads what's new there. The relay keeps messages 12 hours and the workflow runs hourly.
SITE_DIR receives the GitHub Pages site:
    index.html          the app
    library.json        how many videos there are, in total and per domain
    mix.json            a random mix over all domains: what the home page starts from
    lib/<n>.json        every video of one domain, most viewed first (loaded when needed)
    state.json          your history and queue (read by all devices)

There is no recommender: nothing is learned from what you watch.
--quick: skip the big crawl (it runs at most every FULL_CRAWL_HOURS).
"""
import argparse, glob, json, logging, os, random, re, shutil, sys, tempfile, time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("pipeline")

SOURCE_ONLY_TOPICS = {"Personal Growth"}
KNN = 20                  # topic sorting: how many similar known videos vote
KNN_MIN_SHARE = 0.65      # … the winning topic needs this share of the vote
KNN_MIN_SIM = 0.45        # … and at least one really similar known video; otherwise the video stays unsorted
UNSORTED = "_unsorted"
MIX_PER_DOMAIN = 16       # home page mix: random videos per domain …
MIX_FEATURED = 40         # … + from the featured channels (subscriptions.txt "| featured")
MIX_NEW = 80              # … + uploads of the last 30 days
HISTORY_MAX = 1000        # watched videos published to your devices
SEARCHES_PER_RUN = 29     # category searches per full run (one per topic); their queries rotate
CRAWL_MINUTES = 25        # crawling stops after this long
RELAY = "https://ntfy.sh/vxp-6a706fa3aaeeab939c2b3a5e"     # same as in site/index.html
FULL_CRAWL_HOURS = 6
QUEUE_MAX = 250           # same as in site/index.html (the list must fit in one 4 KB relay message)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--site", required=True)
    ap.add_argument("--quick", action="store_true")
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
    full_due = time.time() - float(db.kv_get("last_full_crawl", 0)) > FULL_CRAWL_HOURS * 3600 - 600
    quick = (a.quick or not full_due) and not os.environ.get("VXP_FULL")    # manual runs always crawl fully
    try:
        crawl(quick)
        if not quick:
            db.kv_set("last_full_crawl", time.time())
    except Exception:
        log.exception("crawl failed; continuing with the videos we have")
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
    import urllib.request, db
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
        # watched from a YouTube search: not in the library, so keep its title for your history
        for e in events:
            if e.get("t"):
                db.add_candidates("", [{"id": e["id"], "title": e["t"], "channel": e.get("c"), "duration": e.get("duration")}], "watched")
        n += len(events)
    if queue and queue["ts"] > json.loads(db.kv_get("queue") or '{"ts":0}')["ts"]:
        db.kv_set("queue", json.dumps(queue))
    if last:
        db.kv_set("relay_since", last)
    log.info("relay: %d events from %d messages", n, len(lines))


# ---------------- crawling (yt-dlp page listings) ----------------
def crawl(quick):
    import db, fetcher
    if quick:
        return
    deadline = time.time() + CRAWL_MINUTES * 60
    go = lambda: not fetcher.blocked and time.time() < deadline

    n = 0
    for url in fetcher.subscriptions():
        if not go():
            break
        n += fetcher.crawl_channel(url)
        time.sleep(1)
    log.info("subscriptions: %d videos listed", n)

    n = 0
    for url, topic in fetcher.essentials():
        if not go():
            break
        n += fetcher.crawl_channel(url, topic, "essential", latest=100, popular=150)
        time.sleep(1)
    log.info("essentials: %d videos listed", n)

    cats = list(fetcher.CATEGORIES)
    start = int(db.kv_get("cat_rotate", 0))
    for i in range(SEARCHES_PER_RUN):
        if not go():
            break
        cat = cats[(start + i) % len(cats)]
        qs = fetcher.CATEGORIES[cat]
        qi = int(db.kv_get("cat_q:" + cat, 0))
        fetcher.search(qs[qi % len(qs)], cat)
        db.kv_set("cat_q:" + cat, qi + 1)
    db.kv_set("cat_rotate", (start + SEARCHES_PER_RUN) % len(cats))
    if fetcher.blocked:
        log.warning("YouTube refused listings from this server this run; using the videos we have")


# ---------------- what the app downloads ----------------
def export_site(site):
    import numpy as np
    import db, embed, fetcher
    rows = db.q("""SELECT id, topic, source, title, channel, channel_url, duration, views, upload_date FROM videos
                   WHERE embeddable=1 AND enriched != -1 AND title IS NOT NULL
                   AND source NOT IN ('hist_channel', 'channel', 'watched')   -- from your old YouTube history / your searches: not library
                   AND id NOT IN (SELECT video_id FROM history)""")
    n_all = len(rows)
    rows = [r for r in rows if not fetcher.promo(r) and not fetcher.CURRICULUM.search(r["title"] or "")]   # no promos / school lessons
    log.info("left out %d promo / trailer videos", n_all - len(rows))
    adult, n_all = adult_filter(), len(rows)
    rows = [r for r in rows if not adult(r)]
    log.info("left out %d adult videos", n_all - len(rows))
    emb = embed.embeddings([(r["id"], embed.text_of(r)) for r in rows])
    E = np.stack([emb[r["id"]] for r in rows]).astype(np.float32)

    # must-watch channels: topic as listed in essentials.txt now (so relabelling a channel there applies to its old videos)
    ess = {url.rstrip("/"): topic for url, topic in fetcher.essentials()}
    for r in rows:
        if r["source"] == "essential" and (r["channel_url"] or "").rstrip("/") in ess:
            r["topic"] = ess[r["channel_url"].rstrip("/")]
    # subscriptions pinned to a topic in subscriptions.txt ("@handle | Personal Growth")
    pinned = fetcher.pinned_topics()
    for r in rows:
        if r["channel"] in pinned:
            r["topic"] = pinned[r["channel"]]
    # one topic per video. Videos from topic searches / must-watch channels / pinned subscriptions keep theirs.
    # Every other video is sorted by its 20 most similar videos whose topic is known (similarity-weighted vote).
    # If the vote is split or nothing similar is known, the video stays under "Not sorted yet":
    # better that than the wrong topic.
    cats = list(fetcher.CATEGORIES)
    En = E / (np.linalg.norm(E, axis=1, keepdims=True) + 1e-9)
    lab = [i for i, r in enumerate(rows) if r["topic"] in fetcher.CATEGORIES and r["topic"] not in SOURCE_ONLY_TOPICS]
    unl = [i for i, r in enumerate(rows) if r["topic"] not in fetcher.CATEGORIES]
    lab_cat = np.array([cats.index(rows[i]["topic"]) for i in lab])
    L = En[lab]
    k = min(KNN, len(lab))
    featured_names = fetcher.featured_channels()           # featured podcasts/talks: never dropped, best guess wins
    for s0 in range(0, len(unl), 2000):
        chunk = unl[s0:s0 + 2000]
        S_ = En[chunk] @ L.T
        top = np.argpartition(-S_, k - 1, axis=1)[:, :k]
        for j, i in enumerate(chunk):
            nb = top[j]
            sims = S_[j, nb]
            votes = np.zeros(len(cats))
            np.add.at(votes, lab_cat[nb], np.maximum(sims, 0))
            best = int(votes.argmax())
            share = votes[best] / (votes.sum() or 1)
            sure = share >= KNN_MIN_SHARE and sims.max() >= KNN_MIN_SIM
            rows[i]["topic"] = cats[best] if sure or rows[i]["channel"] in featured_names else UNSORTED
    n_un = sum(r["topic"] == UNSORTED for r in rows)
    log.info("topics: %d known, %d sorted by vote, %d left unsorted",
             len(lab), len(unl) - n_un, n_un)

    site.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "icon.png"):
        shutil.copy(ROOT / "site" / name, site / name)
    gen = int(time.time())
    export_library(site, gen, cats, rows, featured_names)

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


def adult_filter():
    """The app's own list of adult words (const ADULT in site/index.html), so the library and the app can't disagree."""
    m = re.search(r"^const ADULT = /(.+)/i;$", (ROOT / "site" / "index.html").read_text(encoding="utf-8"), re.M)
    if not m:
        raise RuntimeError("const ADULT not found in site/index.html: refusing to publish an unfiltered library")
    rx = re.compile(m.group(1), re.I)
    return lambda r: bool(rx.search(f"{r['title'] or ''} | {r['channel'] or ''}"))


def age_days(d):
    """Age from the (approximate) upload date, or None."""
    try:
        return max(0, int((time.time() - time.mktime(time.strptime(str(d), "%Y%m%d"))) // 86400))
    except ValueError:
        return None


def export_library(site, gen, cats, rows, featured):
    """Everything you can watch: one file per domain, the counts, and a random mix for the home page."""
    import fetcher
    lib = site / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    # home = 0 keeps shouting titles and sleep / ambience videos off the home page (search still finds them)
    pack = lambda r: [r["id"], r["title"], r["channel"], r["duration"], r["views"], age_days(r["upload_date"]),
                      0 if fetcher.clickbait(r["title"]) or fetcher.filler(r) else 1]
    groups = defaultdict(list)
    for r in sorted(rows, key=lambda r: -(r["views"] or 0)):
        groups[r["topic"]].append(pack(r))
    dump = lambda name, x: (site / name).write_text(json.dumps(x, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    domains, mix, rest = [], [], []
    for n, (key, name) in enumerate([(c, c) for c in cats if groups[c]] + [(UNSORTED, "Not sorted yet")]):
        if not groups[key]:
            continue
        dump(f"lib/{n}.json", groups[key])
        domains.append({"name": name, "count": len(groups[key]), "file": f"lib/{n}.json"})
        if key != UNSORTED:
            good = [v + [name] for v in groups[key] if v[6]]
            random.shuffle(good)
            mix += good[:MIX_PER_DOMAIN]
            rest += good[MIX_PER_DOMAIN:]
    random.shuffle(rest)
    mix += [v for v in rest if v[2] in featured][:MIX_FEATURED]
    mix += [v for v in rest if v[2] not in featured and v[5] is not None and v[5] <= 30][:MIX_NEW]
    total = sum(d["count"] for d in domains)
    cols = ["id", "title", "channel", "duration", "views", "age", "home"]
    dump("library.json", {"generated": gen, "total": total, "cols": cols, "featured": sorted(featured), "domains": domains})
    dump("mix.json", mix)
    log.info("library: %d videos, mix of %d | %s", total, len(mix), ", ".join(f"{d['name']} {d['count']}" for d in domains))


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
