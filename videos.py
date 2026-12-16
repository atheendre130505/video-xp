"""Videos of the channels in channels.txt, and of no others, picked afresh by the cloud job on every run (videos.json).

Each run takes CHANNELS_PER_RUN channels: the ones you just added, some of your subscriptions, and others in turn; and from each a few
of its newest and a random few of its most viewed videos. Likes and dislikes come along, the app filters. No API key.
"""
import json, logging, random, re, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("videos")
DOC = Path(__file__).with_name("channels.txt")
CHANNELS_PER_RUN, SUBSCRIPTIONS_PER_RUN = 80, 20
NEWEST, POPULAR = 4, 7    # videos per channel
MAX_RATED = 900           # ratings looked up per run (the service allows 100 a minute)
MIN_VIEWS, MIN_SECONDS = 10_000, 180
CLIENT = {"clientName": "WEB", "clientVersion": "2.20251210.01.00", "hl": "en", "gl": "US"}
LINK = re.compile(r"(?:https?://)?(?:www\.|m\.)?(?:youtube\.com/|youtu\.be/)\S+", re.I)


def channels():
    """The links in channels.txt, as [link, under "your subscriptions" / "added by you"?]."""
    out, mine = {}, False
    for line in DOC.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("#"):
            if "=====" in line:
                mine = "added by you" in line or "your subscriptions" in line
            continue
        m = LINK.search(line)
        if m:
            link = re.sub(r"^(https?://)?(www\.|m\.)?", "https://www.", m[0], flags=re.I).replace("https://www.youtu.be/", "https://youtu.be/")
            out.setdefault(link.rstrip("/,;"), mine)
        elif line.strip():
            log.warning("channels.txt: no YouTube link in %r", line.strip()[:80])
    return list(out.items())


def _get(url, body=None):
    head = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en", "Cookie": "SOCS=CAI"}
    if body is not None:
        body, head["Content-Type"] = json.dumps({"context": {"client": CLIENT}, **body}).encode(), "application/json"
    return urllib.request.urlopen(urllib.request.Request(url, body, head), timeout=20).read().decode("utf-8", "replace")


def _yt(endpoint, **body):
    return json.loads(_get(f"https://www.youtube.com/youtubei/v1/{endpoint}?prettyPrint=false", body))


def _find(x, key):
    """Every value of `key`, however deep (YouTube moves things around; the names stay)."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k == key:
                yield v
            else:
                yield from _find(v, key)
    elif isinstance(x, list):
        for v in x:
            yield from _find(v, key)


def _text(x):
    if not isinstance(x, dict):
        return ""
    return x.get("content") or x.get("simpleText") or "".join(r.get("text", "") for r in x.get("runs", []))


def _number(t):
    m = re.search(r"(\d[\d.,]*)\s*([KMB]?)", t or "", re.I)
    return int(float(m[1].replace(",", "").rstrip(".")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m[2].upper()]) if m else 0


def _seconds(t):
    p = (t or "").split(":")
    return sum(int(x) * 60 ** i for i, x in enumerate(reversed(p))) if len(p) > 1 and all(x.isdigit() for x in p) else 0


def channel_id(link):
    """UC... of a channel link, or of the channel of a video link; None if there is no such channel."""
    if "youtu.be/" in link or "watch?" in link or "/shorts/" in link or "/live/" in link:
        link = json.loads(_get("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(link, safe="")))["author_url"]
    m = re.search(r"/channel/(UC[\w-]{22})", link)
    if m:
        return m[1]
    link = re.match(r"https://www\.youtube\.com/(?:(?:c|user)/)?[^/?#]+", link)[0]      # without /videos, ?si=... and the like
    for b in _find(_yt("navigation/resolve_url", url=link), "browseEndpoint"):
        if str(b.get("browseId", "")).startswith("UC"):
            return b["browseId"]
    m = re.search(r'"externalId":"(UC[\w-]{22})"', _get(link))                         # a handle that forwards to another one
    return m and m[1]


def _playlist(pid, channel):
    """[id, title, channel, seconds, views] of a playlist, up to 100."""
    out = []
    for v in _find(_yt("browse", browseId="VL" + pid), "lockupViewModel"):
        meta = v.get("metadata", {}).get("lockupMetadataViewModel", {})
        parts = [(_text(p.get("text")), p.get("accessibilityLabel") or "") for row in _find(meta, "metadataParts") for p in row]
        length = next((s for s in (_seconds(b.get("text")) for b in _find(v, "thumbnailBadgeViewModel")) if s), 0)
        views = _number(next((t for t, label in parts if "view" in t + label), ""))
        name = next((t for t, label in parts if t and "view" not in t + label and "ago" not in t + label), "")
        out.append([v.get("contentId"), _text(meta.get("title")), name or channel, length, views])
    return [r for r in out if r[0] and r[1] and r[3] >= MIN_SECONDS and r[4] >= MIN_VIEWS]


def of_channel(cid, skip):
    """A few of its newest and some of its most viewed long videos (YouTube keeps a hidden playlist of each, without Shorts)."""
    pick, errors = {}, 0
    for kind, n in (("UULF", NEWEST), ("UULP", POPULAR)):
        try:
            rows = [r for r in _playlist(kind + cid[2:], cid) if r[0] not in skip and r[0] not in pick]
        except urllib.error.HTTPError as ex:              # 404: it has none of that kind
            errors += ex.code != 404
            continue
        for r in rows[:n] if kind == "UULF" else random.sample(rows, min(n, len(rows))):
            pick[r[0]] = r
    if errors == 2:
        raise RuntimeError("YouTube refused")
    return list(pick.values())


def collect(known, skip):
    """(videos, known): videos of this run's channels. known = link -> [channel id, when last used], kept between runs."""
    doc = channels()
    links = [x for x, _ in doc]
    first = not known
    new = [] if first else [x for x in links if x not in known]
    turn = lambda xs: sorted(xs, key=lambda x: (known.get(x) or [0, 0])[1] + random.random())        # longest ago first
    mine = turn([x for x, m in doc if m and x not in new])[:SUBSCRIPTIONS_PER_RUN]
    chosen = new + mine
    chosen += [x for x in (random.sample(links, len(links)) if first else turn(links)) if x not in chosen][:max(0, CHANNELS_PER_RUN - len(chosen))]
    known = {x: known.get(x) or [None, 0] for x in links if x in known or first}

    def one(link):
        try:
            time.sleep(random.random())
            cid = (known.get(link) or [None])[0] or channel_id(link)
            if not cid:
                log.warning("no such channel: %s", link)
                return link, None, []
            return link, cid, of_channel(cid, skip)
        except Exception as ex:
            log.warning("%s: %s", link, str(ex)[:80])
            return link, None, []

    found, ok = {}, 0
    with ThreadPoolExecutor(4) as ex:
        for link, cid, rows in ex.map(one, chosen):
            ok += bool(rows)
            known[link] = [cid or (known.get(link) or [None])[0], time.time()]
            found.update({r[0]: r for r in rows})
    log.info("%d channels in the doc (%d new), %d of %d used this time gave %d videos", len(links), len(new), ok, len(chosen), len(found))
    return list(found.values()), known


def rated(rows):
    """Adds likes, dislikes (returnyoutubedislike.com's estimate) and views: [id, title, channel, seconds, likes, dislikes, views]."""
    t0 = time.time()

    def one(i_r):
        i, r = i_r
        time.sleep(max(0, t0 + i * 0.62 - time.time()))
        try:
            d = json.loads(_get("https://returnyoutubedislikeapi.com/votes?videoId=" + r[0]))
            return r[:4] + [d["likes"], d["dislikes"], max(d["viewCount"], r[4])]
        except Exception:
            return None

    random.shuffle(rows)
    with ThreadPoolExecutor(6) as ex:
        out = [r for r in ex.map(one, enumerate(rows[:MAX_RATED])) if r]
    log.info("%d of them rated", len(out))
    return out
