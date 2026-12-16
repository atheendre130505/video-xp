"""Cloud pipeline (GitHub Actions): what you watched in -> crawl -> rate -> library out. No API keys.

    python pipeline.py --data DATA_DIR --site SITE_DIR [--quick]

DATA_DIR is a checkout of the repo's `data` branch:
    videoxp.db.enc      the whole database, encrypted (crypto_box) with VXP_PASSPHRASE
Your devices post what you watched (video id, position) and your queue to a keyless relay (RELAY);
each run reads what's new there. The relay keeps messages 12 hours and the workflow runs hourly.

A video is either useful or useless. Useful = all of these, everything else is useless:
    1. its maker is in approved.txt (picked by hand: educational, well made; no AI narration, news, lecture dumps)
    2. it isn't a lecture, trailer, news item or the like (NOT_FOR_HOME)
    3. at least MIN_VIEWS views; beyond that the view count plays no part
    4. an exceptional rating: MIN_APPROVAL of its votes are likes and MIN_LIKES likes per 1000 views
Ratings come from returnyoutubedislike.com (likes, and dislikes as that project estimates them).

SITE_DIR receives the GitHub Pages site:
    index.html          the app
    library.json        how many videos there are, and the files they are in
    useful/<n>.json     the useful ones, best rating first, CHUNK per file
    useless/<n>.json    the rest, most viewed first
    state.json          your history and queue (read by all devices)
--quick: skip the big crawl (it runs at most every FULL_CRAWL_HOURS).
"""
import argparse, glob, json, logging, os, re, shutil, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("pipeline")

MIN_VIEWS = 10_000
MIN_APPROVAL = 0.985      # likes / (likes + dislikes); the middle approved video has 0.982
MIN_LIKES = 12            # likes per 1000 views: keeps out adverts and passively watched videos; the middle approved one has 24
RATE_PER_RUN = 1500       # rating lookups per run (3000 when started by hand): the service allows 100 a minute, 10,000 a day
RATE_AGAIN_DAYS = 60      # ratings are looked up again after this long
CHUNK = 400
# not for the home page even from an approved maker
NOT_FOR_HOME = re.compile(r"\b(lectures?|lesson \d+|full course|crash course|webinar|seminar|symposium|panel discussion|keynote|commencement|"
                          r"q ?& ?a|ama|live ?stream\w*|\(?live\)?$|premiere|trailer|teaser|announcement|behind the scenes|bloopers|audiobook|"
                          r"podcast clips?|channel update|update video|merch|giveaway|earnings|stocks? to buy|breaking news|news update|"
                          r"press conference|town hall|sleep|asmr|10 hours?|patreon|subscribers?)\b", re.I)
HISTORY_MAX = 1000        # watched videos published to your devices
APPROVED_PER_RUN = 40     # other approved channels listed per run, longest ago first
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
    rate(3000 if os.environ.get("VXP_FULL") else RATE_PER_RUN)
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

    ok = approved()
    n = 0
    for url in fetcher.subscriptions():
        name = db.kv_get("subname:" + url.rstrip("/"))        # known once the channel has been listed
        if name and name not in ok:
            continue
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

    # approved channels that are in neither list (first found by a topic search, in earlier versions)
    last = {r["query"]: r["ts"] for r in db.q("SELECT query, ts FROM searches WHERE topic='expand'")}
    urls = {}
    for r in db.q("SELECT channel, channel_url FROM videos WHERE source IN ('seed', 'expand') AND channel_url IS NOT NULL GROUP BY channel"):
        if r["channel"] in ok:
            urls[r["channel_url"].rstrip("/")] = r["channel"]
    n = 0
    for url in sorted(urls, key=lambda u: last.get(u, 0))[:APPROVED_PER_RUN]:
        if not go():
            break
        n += fetcher.crawl_channel(url, None, "expand", latest=100, popular=150)
        time.sleep(1)
    log.info("other approved channels: %d videos listed", n)
    if fetcher.blocked:
        log.warning("YouTube refused listings from this server this run; using the videos we have")


# ---------------- useful or useless ----------------
def approved():
    return {x.strip() for x in (ROOT / "approved.txt").read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")}


def candidate(r, ok):
    """Gates 1 and 2: an approved maker, and not a lecture / trailer / news item / school lesson / shouting title."""
    import fetcher
    t = r["title"]
    return r["channel"] in ok and not (NOT_FOR_HOME.search(t) or fetcher.CURRICULUM.search(t) or fetcher.clickbait(t) or fetcher.promo(r))


def rate(budget):
    """Look up likes / dislikes of approved makers' videos: never rated first, every channel getting its turn."""
    import urllib.error, urllib.request
    from concurrent.futures import ThreadPoolExecutor
    import db
    ok = approved()
    old = time.time() - RATE_AGAIN_DAYS * 86400
    todo = [r["id"] for r in db.q("""
        SELECT v.id, v.channel, v.title, v.duration, r.ts, ROW_NUMBER() OVER (PARTITION BY v.channel, r.ts IS NULL ORDER BY v.views DESC) AS turn
        FROM videos v LEFT JOIN ratings r ON r.id = v.id
        WHERE v.embeddable=1 AND v.title IS NOT NULL AND v.views >= ? AND (r.ts IS NULL OR r.ts < ?)
          AND v.source NOT IN ('hist_channel', 'channel', 'watched')
        ORDER BY r.ts IS NOT NULL, turn""", (MIN_VIEWS, old)) if candidate(r, ok)]
    stop = []

    def one(i_vid):
        i, vid = i_vid
        time.sleep(max(0, t0 + i * 0.62 - time.time()))       # 100 a minute at most
        if stop:
            return
        try:
            req = urllib.request.Request(f"https://returnyoutubedislikeapi.com/votes?videoId={vid}", headers={"User-Agent": "Mozilla/5.0"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read())
            return vid, int(d.get("likes") or 0), int(d.get("dislikes") or 0), int(d.get("viewCount") or 0), time.time()
        except urllib.error.HTTPError as ex:
            if ex.code == 429:
                stop.append(1)                                # over the limit: carry on next run
            elif ex.code in (400, 404):
                return vid, 0, 0, 0, time.time()
        except Exception:
            pass

    t0 = time.time()
    with ThreadPoolExecutor(6) as ex:
        got = [r for r in ex.map(one, enumerate(todo[:budget])) if r]
    with db.conn() as c:
        c.executemany("INSERT OR REPLACE INTO ratings VALUES (?,?,?,?,?)", got)
    log.info("rated %d videos%s, %d still waiting", len(got), " (limit reached)" if stop else "", len(todo) - len(got))


def rating(likes, dislikes, views):
    """(passes the bar?, score to rank by). Approval counts most, likes per view second; the number of views not at all."""
    approval = (likes + 0.97 * 50) / (likes + dislikes + 50)  # few votes: pulled toward ordinary
    per_1000 = 1000 * likes / views
    return approval >= MIN_APPROVAL and per_1000 >= MIN_LIKES, 100 * approval + min(per_1000, 60) / 60


# ---------------- what the app downloads ----------------
def export_site(site):
    import db, fetcher
    rows = db.q("""SELECT v.id, v.title, v.channel, v.duration, v.views, v.upload_date, r.likes, r.dislikes, r.views AS rviews
                   FROM videos v LEFT JOIN ratings r ON r.id = v.id
                   WHERE v.embeddable=1 AND v.enriched != -1 AND v.title IS NOT NULL AND v.views >= ?
                   AND v.source NOT IN ('hist_channel', 'channel', 'watched')   -- your old YouTube history / your searches: not library
                   AND v.id NOT IN (SELECT video_id FROM history)""", (MIN_VIEWS,))
    n_all, adult = len(rows), adult_filter()
    rows = [r for r in rows if not fetcher.promo(r) and not adult(r)]
    log.info("%d videos with %d+ views, %d of them left out (adult or promo)", n_all, MIN_VIEWS, n_all - len(rows))

    ok = approved()
    useful, useless, waiting = [], [], 0
    for r in rows:
        if not candidate(r, ok):
            useless.append(r)
        elif not r["likes"]:
            waiting += 1                                      # not rated yet, or its likes are hidden
        else:
            passes, r["score"] = rating(r["likes"], r["dislikes"], max(r["views"], r["rviews"] or 0))
            (useful if passes else useless).append(r)
    useful.sort(key=lambda r: -r["score"])
    useless.sort(key=lambda r: -r["views"])

    site.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "icon.png"):
        shutil.copy(ROOT / "site" / name, site / name)
    gen = int(time.time())
    dump = lambda name, x: (site / name).write_text(json.dumps(x, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    lib = {"generated": gen, "waiting": waiting, "cols": ["id", "title", "channel", "duration"]}
    for name, rr in (("useful", useful), ("useless", useless)):
        (site / name).mkdir(exist_ok=True)
        files = []
        for i in range(0, len(rr), CHUNK):
            files.append(f"{name}/{i // CHUNK}.json")
            dump(files[-1], [[r["id"], r["title"], r["channel"], r["duration"]] for r in rr[i:i + CHUNK]])
        lib[name] = {"count": len(rr), "files": files}
    dump("library.json", lib)
    log.info("useful %d (from %d makers), useless %d, waiting for a rating %d", len(useful), len({r["channel"] for r in useful}), len(useless), waiting)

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


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
