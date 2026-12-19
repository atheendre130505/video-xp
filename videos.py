"""Your shelf (the channels under "added by you" and "your subscriptions" in channels.txt) and the catalogue (all the others).

archive()    the long videos the shelf channels published, for search and the channels' pages
programme()  forty of them for each day, channels simply taking turns: nothing is learned from what you watch
catalogue()  three videos of every other channel, to decide whether it belongs on the shelf
No ratings, no view counts. No API key.
"""
import datetime, hashlib, json, logging, random, re, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("videos")
DOC = Path(__file__).with_name("channels.txt")
PER_DAY, DAYS_AHEAD = 40, 7     # the days ahead are ready early, so a late cloud run doesn't matter
ARCHIVE_PAGES = 15        # of 100 videos, newest first: at most this much per channel
CATALOGUE_PER_RUN = 60    # channels whose three examples are renewed on a run (ones without any: all of them)
MIN_SECONDS = 180         # no Shorts and clips
CLIENT = {"clientName": "WEB", "clientVersion": "2.20251210.01.00", "hl": "en", "gl": "US"}
# the app's filters, read from the app itself so there is one copy: adult content, and clickbait / not-for-home titles
_APP = (Path(__file__).parent / "site" / "index.html").read_text(encoding="utf-8")
def _jsre(name):
    m = re.search(r"^const " + name + r" = /(.*)/i;$", _APP, re.M)
    return re.compile(m[1], re.I)
ADULT, MATURE, BAIT, NOT_FOR_HOME = _jsre("ADULT"), _jsre("MATURE"), _jsre("BAIT"), _jsre("NOT_FOR_HOME")
SEXUAL_ONLY = _jsre("SEXUAL_ONLY")      # channel ids where nothing but ADULT applies
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")

RULES = hashlib.md5((ADULT.pattern + MATURE.pattern + BAIT.pattern + NOT_FOR_HOME.pattern + SEXUAL_ONLY.pattern + "caps 1/4, subscriptions unfiltered").encode()).hexdigest()[:8]      # changed: channels are read again


def shouting(t):
    words = re.findall(r"[A-Za-z]{3,}", t)
    return len(words) >= 3 and sum(w.isupper() for w in words) / len(words) > 0.5


def ok(title, channel="", caps=False, shelf=False, sexual_only=False):
    """Passes the content filters: subscriptions always do, except the SEXUAL_ONLY channels, which must not be sexual. Others
    must not be adult, clickbait, a trailer / stream / reaction and the like."""
    t = f"{title} | {channel}"
    if sexual_only:
        return not ADULT.search(t)
    if shelf:
        return True
    return not (ADULT.search(t) or MATURE.search(t) or BAIT.search(title) or NOT_FOR_HOME.search(title) or EMOJI.search(title) or (shouting(title) and not caps))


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


def _rows(page, channel, shelf=False, sexual_only=False):
    """[id, title, seconds, channel name] of the long videos on a page of a playlist that pass the filters."""
    out, all_ = [], list(_find(page, "lockupViewModel"))
    titles = [_text(v.get("metadata", {}).get("lockupMetadataViewModel", {}).get("title")) for v in all_]
    caps = sum(map(shouting, titles)) > len(titles) / 4        # it often writes titles in capitals: a style, not bait
    for v in all_:
        meta = v.get("metadata", {}).get("lockupMetadataViewModel", {})
        parts = [(_text(p.get("text")), p.get("accessibilityLabel") or "") for row in _find(meta, "metadataParts") for p in row]
        length = next((x for x in (_seconds(b.get("text")) for b in _find(v, "thumbnailBadgeViewModel")) if x), 0)
        name = next((t for t, label in parts if t and "view" not in t + label and "ago" not in t + label), channel)
        title = _text(meta.get("title"))
        if v.get("contentId") and title and length >= MIN_SECONDS and ok(title, name, caps, shelf, sexual_only):
            out.append([v["contentId"], title, length, name])
    return out


def _token(x):
    """What to ask for to get the next 100."""
    return next((c["token"] for c in _all(x, "continuationCommand") if c.get("token")), None)


def _all(x, key):
    """Like _find, but also looks inside what it found (YouTube nests a continuationCommand in a continuationCommand)."""
    for v in _find(x, key):
        if isinstance(v, dict):
            yield v
            yield from _all(v, key)


def _published(cid, pages):
    """Newest first. YouTube keeps a hidden playlist of every channel's long videos, without Shorts."""
    d = _yt("browse", browseId="VLUULF" + cid[2:])
    free = bool(SEXUAL_ONLY.match(cid))
    out, token = _rows(d, "", True, free), _token(d)
    while token and pages > 1:
        pages -= 1
        try:
            d = _yt("browse", continuation=token)
        except Exception as ex:
            log.warning("%s: stopped early (%s)", cid, str(ex)[:60])
            break
        out += _rows(d, "", True, free)
        token = _token(d)
    return out


def _each(f, xs, threads=4):
    """f of each, None where YouTube said no."""
    def one(x):
        try:
            time.sleep(random.random())
            return f(x)
        except Exception as ex:
            log.warning("%s: %s", x, str(ex)[:80])
    with ThreadPoolExecutor(threads) as ex:
        return list(zip(xs, ex.map(one, xs)))


def identify(known):
    """known: link -> channel id, kept between runs; looks up the new ones."""
    links = [x for x, _ in channels()]
    known = {x: known[x][0] if isinstance(known[x], list) else known[x] for x in links if known.get(x)}     # (was [id, time])
    known = {x: c for x, c in known.items() if c}
    for link, cid in _each(channel_id, [x for x in links if x not in known]):
        if cid:
            known[link] = cid
        else:
            log.warning("no such channel: %s", link)
    return known


def archive(old, shelf):
    """channel id -> {name, rules, rows: [id, title, seconds]}, newest first. A channel new to the shelf, or last read with other
    filters, is read whole; the others are topped up."""
    out = {c: old[c] for c in shelf if c in old}
    for cid, rows in _each(lambda c: _published(c, 1 if old.get(c, {}).get("rules") == RULES else ARCHIVE_PAGES), shelf):
        if not rows:
            continue
        had = out.get(cid, {}).get("rows", [])
        fresh = {r[0] for r in rows}
        out[cid] = {"name": max({r[3] for r in rows}, key=[r[3] for r in rows].count), "rules": RULES,
                    "rows": ([r[:3] for r in rows] + [r for r in had if r[0] not in fresh])[:ARCHIVE_PAGES * 100]}
    log.info("shelf: %d of %d channels, %d videos", len(out), len(shelf), sum(len(a["rows"]) for a in out.values()))
    return out


PLAN = 3                  # raise it to plan the days ahead again


def programme(plan, arc, watched, today):
    """{days, shelf}: days = date -> PER_DAY videos [id, title, channel, seconds, about, channel id] of as many shelf channels: those that waited longest.
    When the subscriptions change, today and tomorrow only lose what you unsubscribed from (others fill in), the days after are
    planned again: channels that were never on go first, mixed, so many added at once don't fill whole days."""
    tomorrow = str(today + datetime.timedelta(1))
    planned = {d: rows for d, rows in plan.get("days", {}).items() if d >= str(today - datetime.timedelta(400))}
    changed = set(plan.get("shelf", [])) != set(arc) or plan.get("v") != PLAN
    if changed:
        planned = {d: [r for r in rows if d < str(today) or r[5] in arc] for d, rows in planned.items() if d <= tomorrow}
    shown = watched | {r[0] for rows in planned.values() for r in rows}
    made = []
    for n in range(DAYS_AHEAD):
        day = str(today + datetime.timedelta(n))
        rows = planned.setdefault(day, [])
        last = {}
        for d in sorted(planned):
            for r in planned[d]:
                last[r[5]] = d
        turn = sorted(arc, key=lambda c: (last.get(c, ""), random.random()))
        for cid in turn:
            if len(rows) >= PER_DAY:
                break
            if cid in {r[5] for r in rows}:
                continue
            pool = [r for r in arc[cid]["rows"] if r[0] not in shown]
            if not pool:
                continue
            r = random.choice(pool[:10] if random.random() < 0.5 else pool)      # half the time a recent one, else any
            shown.add(r[0])
            rows.append([r[0], r[1], arc[cid]["name"], r[2], "", cid])
            made.append(rows[-1])
    for r, text in zip(made, [t for _, t in _each(about, [r[0] for r in made])]):
        r[4] = text or ""
    log.info("programme: %d days ahead, %d videos added", sum(d >= str(today) for d in planned), len(made))
    return {"days": planned, "shelf": sorted(arc), "v": PLAN}


def catalogue(old, others):
    """channel id -> [when, three of its better known videos [id, title, seconds]]."""
    out = {c: old[c] for c in others if c in old}
    todo = [c for c in others if c not in out] + sorted(out, key=lambda c: out[c][0])[:CATALOGUE_PER_RUN]
    for cid, rows in _each(lambda c: _rows(_yt("browse", browseId="VLUULP" + c[2:]), ""), todo, 6):
        if rows:
            out[cid] = [int(time.time()), [r[:3] for r in random.sample(rows[:20], min(3, len(rows)))], rows[0][3]]
    log.info("catalogue: %d of %d channels", len(out), len(others))
    return out


NOISE = re.compile(r"https?://|www\.|\.com\b|@\w|#\w|(?:^|\s)/\s*\w|\b(?:subscrib\w*|patreon|merch\w*|sponsor\w*|instagram|twitter|tiktok|facebook|"
                   r"discord|linkedin|podcast\w*|spotify|newsletter|follow (?:me|us)|support\w*|fund\w*|grants?|made possible|donat\w*|"
                   r"affiliate|promo code|use code|discount|links?\b|\w*inquir\w*|e-?mail|contact|music (?:by|from)|thanks?\b|thank you|"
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


def about(vid):
    """The start of a video's description."""
    d = _yt("next", videoId=vid)
    return summary(next((x.get("content") for x in _find(d, "attributedDescription") if isinstance(x, dict) and x.get("content")), ""))
