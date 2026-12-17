"""Videos of the channels in channels.txt picked afresh by the cloud job on every run (videos.json), with the start of each
one's description and YouTube's own "Up next" list for it (the same list youtube.com shows beside it), content-filtered.

Each run takes CHANNELS_PER_RUN channels: the ones you just added, some of your subscriptions, and others in turn; and from each a few
of its newest and a random few of its most viewed videos. No ratings, no view counts. No API key.
"""
import json, logging, random, re, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("videos")
DOC = Path(__file__).with_name("channels.txt")
CHANNELS_PER_RUN, SUBSCRIPTIONS_PER_RUN = 100, 25
NEWEST, POPULAR = 4, 7    # videos per channel
MAX_DESCRIBED = 900       # videos per run
MIN_SECONDS = 180         # no Shorts and clips
CLIENT = {"clientName": "WEB", "clientVersion": "2.20251210.01.00", "hl": "en", "gl": "US"}
# the app's filters, read from the app itself so there is one copy: adult content, and clickbait / not-for-home titles
_APP = (Path(__file__).parent / "site" / "index.html").read_text(encoding="utf-8")
def _jsre(name):
    m = re.search(r"^const " + name + r" = /(.*)/i;$", _APP, re.M)
    return re.compile(m[1], re.I)
ADULT, BAIT, NOT_FOR_HOME = _jsre("ADULT"), _jsre("BAIT"), _jsre("NOT_FOR_HOME")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
UP_NEXT = 12              # per video


def shouting(t):
    words = re.findall(r"[A-Za-z]{3,}", t)
    return len(words) >= 3 and sum(w.isupper() for w in words) / len(words) > 0.5


def ok(title, channel=""):
    """Passes the content filters: not adult, not clickbait, not a trailer / stream / reaction and the like."""
    t = f"{title} | {channel}"
    return not (ADULT.search(t) or BAIT.search(title) or NOT_FOR_HOME.search(title) or EMOJI.search(title) or shouting(title))


LINK = re.compile(r"(?:https?://)?(?:www\.|m\.)?(?:youtube\.com/|youtu\.be/)\S+", re.I)


def norm(link):
    link = re.sub(r"^(https?://)?(www\.|m\.)?", "https://www.", link, flags=re.I).replace("https://www.youtu.be/", "https://youtu.be/")
    return link.rstrip("/,;")


def channels(names=False):
    """The links in channels.txt, as [link, under "your subscriptions" / "added by you"?] (+ the note after it, with names)."""
    out, mine = {}, False
    for line in DOC.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("#"):
            if "=====" in line:
                mine = "added by you" in line or "your subscriptions" in line
            continue
        m = LINK.search(line)
        if m:
            out.setdefault(norm(m[0]), (mine, line[m.end():].strip()))
        elif line.strip():
            log.warning("channels.txt: no YouTube link in %r", line.strip()[:80])
    return [(k, m, n) if names else (k, m) for k, (m, n) in out.items()]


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
    return [r for r in out if r[0] and r[1] and r[3] >= MIN_SECONDS and ok(r[1], r[2])]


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
            pick[r[0]] = r[:4] + [cid]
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
    missing = [x for x in links if not (known.get(x) or [None])[0]][:250]      # ids of the rest, for the app's channel list
    def ident(link):
        try:
            time.sleep(random.random())
            return link, channel_id(link)
        except Exception:
            return link, None
    with ThreadPoolExecutor(4) as ex:
        for link, cid in ex.map(ident, missing):
            if cid:
                known[link] = [cid, (known.get(link) or [None, 0])[1]]
    return list(found.values()), known


NOISE = re.compile(r"https?://|www\.|\.com\b|@\w|#\w|(?:^|\s)/\s*\w|\b(?:subscrib\w*|patreon|merch\w*|sponsor\w*|instagram|twitter|tiktok|facebook|"
                   r"discord|linkedin|podcast\w*|spotify|newsletter|follow (?:me|us)|support\w*|fund\w*|grants?|made possible|donat\w*|"
                   r"affiliate|promo code|use code|discount|links?\b|business inquir\w*|contact|music (?:by|from)|thanks?\b|thank you|"
                   r"comments?|our sponsor|join (?:this|my|the|our)|buy |shop|store|chapters|timestamps|sources?|further reading|references|"
                   r"credits|filmed|edited|written by|produced by|narrated by|animation by|available on|listen|watch (?:more|next|the full)|"
                   r"playlist|channel|episode \d|part \d|full video|check out|click|book|course|free trial|app\b|apps|for free|get started|"
                   r"% off|subscription|premium|rights reserved|host:|presented by|foundation|this video is|experience \w+['’]s|sign up|visit|"
                   r"download|limited time|deal|offer|glasses|vpn|courtesy|narrat\w*|writer|illustrat\w*|director|producer|editor|footage|©)\b|[•►▶→]|^\W*\d{1,2}:\d{2}|\"[^\"]+,\" by|%\s*off", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“])")


def summary(text, limit=420):
    """The sentences at the start of a description that say what the video is about: links, sponsors, social handles,
    requests for support and chapter lists dropped. Empty if the creator wrote nothing else."""
    keep = []
    for para in re.split(r"\n\s*\n", (text or "").replace("\xa0", " ")):
        for line in para.splitlines():
            for sent in SENTENCE.split(line.strip(" -–—•*|")):
                sent = sent.strip()
                if sent and not NOISE.search(sent) and len(re.sub(r"[^A-Za-z]", "", sent)) >= 15:
                    keep.append(sent)
        if sum(map(len, keep)) > 200:                     # the first paragraph or two is enough
            break
    out = " ".join(keep)
    if len(out) > limit:                                  # end on a sentence when there is one
        cut = out[:limit]
        out = cut[:max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! ")) + 1] or cut.rsplit(" ", 1)[0] + "…"
    return out


def up_next(d):
    """YouTube's "Up next" for a video (from its `next` reply): [id, title, channel, seconds, channel id], filtered."""
    out = []
    for v in _find(next(_find(d, "secondaryResults"), {}), "lockupViewModel"):
        if v.get("contentType", "LOCKUP_CONTENT_TYPE_VIDEO") != "LOCKUP_CONTENT_TYPE_VIDEO":
            continue                                      # mixes and playlists
        meta = v.get("metadata", {}).get("lockupMetadataViewModel", {})
        name = next((_text(p.get("text")) for row in _find(meta.get("metadata", {}), "metadataParts") for p in row), "")
        cid = next((b["browseId"] for b in _find(meta, "browseEndpoint") if str(b.get("browseId", "")).startswith("UC")), "")
        length = next((s for s in (_seconds(b.get("text")) for b in _find(v, "thumbnailBadgeViewModel")) if s), 0)
        title = _text(meta.get("title"))
        if v.get("contentId") and title and length >= MIN_SECONDS and ok(title, name):
            out.append([v["contentId"], title, name, length, cid])
    return out[:UP_NEXT]


def described(rows):
    """(rows, more): rows = [id, title, channel, seconds, summary, channel id, up next], up next = indices into rows + more;
    more = [id, title, channel, seconds, channel id] of videos that are only in someone's Up next."""
    def one(r):
        try:
            time.sleep(random.random() * 0.5)
            d = _yt("next", videoId=r[0])
            text = next((x.get("content") for x in _find(d, "attributedDescription") if isinstance(x, dict) and x.get("content")), "")
            return r[:4] + [summary(text), r[4], up_next(d)]
        except Exception:
            return r[:4] + ["", r[4], []]

    random.shuffle(rows)
    with ThreadPoolExecutor(6) as ex:
        out = list(ex.map(one, rows[:MAX_DESCRIBED]))
    where = {r[0]: i for i, r in enumerate(out)}
    more = []
    for r in out:
        ids = []
        for u in r[6]:
            if u[0] not in where:
                where[u[0]] = len(out) + len(more)
                more.append(u)
            ids.append(where[u[0]])
        r[6] = ids
    log.info("%d videos, %d with a description, %d more only in Up next", len(out), sum(bool(r[4]) for r in out), len(more))
    return out, more
