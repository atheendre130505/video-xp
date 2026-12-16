"""YouTube's recommendations, fetched fresh by the cloud job and replaced on every run (recs.json). The app filters them.

The app also asks public mirrors live, but those refuse a home that asks often; this always works, so it comes first.
For each starting video: the videos YouTube lists next to it on its page. Nothing is kept from one run to the next.
"""
import json, logging, random, re, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("recommend")
STARTS = 60               # starting videos per run, 20 recommendations each
MAX_RATED = 800           # ratings looked up per run (the service allows 100 a minute)
API = "https://www.youtube.com/youtubei/v1/next?prettyPrint=false"
CLIENT = {"clientName": "WEB", "clientVersion": "2.20251210.01.00", "hl": "en", "gl": "US"}


def _text(x):
    if not isinstance(x, dict):
        return ""
    return x.get("content") or x.get("simpleText") or "".join(r.get("text", "") for r in x.get("runs", []))


def _number(t):
    m = re.search(r"([\d.,]+)\s*([KMB]?)", t or "", re.I)
    return int(float(m[1].replace(",", "")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m[2].upper()]) if m else 0


def _seconds(t):
    p = (t or "").split(":")
    return sum(int(x) * 60 ** i for i, x in enumerate(reversed(p))) if len(p) > 1 and all(x.isdigit() for x in p) else 0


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


def next_to(vid):
    """[id, title, channel, seconds, views] of the videos YouTube recommends next to this one."""
    body = json.dumps({"context": {"client": CLIENT}, "videoId": vid}).encode()
    req = urllib.request.Request(API, body, {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    side = json.loads(urllib.request.urlopen(req, timeout=20).read())
    side = next(_find(side, "secondaryResults"), {})
    out = []
    for v in _find(side, "lockupViewModel"):              # today's layout
        if v.get("contentType") != "LOCKUP_CONTENT_TYPE_VIDEO":
            continue
        meta = v.get("metadata", {}).get("lockupMetadataViewModel", {})
        parts = [(_text(p.get("text")), p.get("accessibilityLabel") or "") for row in _find(meta, "metadataParts") for p in row]
        length = next((s for s in (_seconds(b.get("text")) for b in _find(v, "thumbnailBadgeViewModel")) if s), 0)
        out.append([v.get("contentId"), _text(meta.get("title")), parts[0][0] if parts else "", length,
                    _number(next((t for t, label in parts if "view" in t + label), ""))])
    for v in _find(side, "compactVideoRenderer"):         # the older one
        out.append([v.get("videoId"), _text(v.get("title")), _text(v.get("longBylineText")), _seconds(_text(v.get("lengthText"))),
                    _number(_text(v.get("viewCountText")))])
    return [r for r in out if r[0] and r[1] and r[3]]


def recommendations(seeds, watched=()):
    seeds = [x for x in seeds if x not in watched]
    start = list(watched) + random.sample(seeds, min(STARTS - len(watched), len(seeds)))

    def one(vid):
        try:
            time.sleep(random.random())
            return next_to(vid)
        except Exception as ex:
            log.warning("%s: %s", vid, str(ex)[:80])
            return []

    with ThreadPoolExecutor(4) as ex:
        lists = list(ex.map(one, start))
    found = {r[0]: r for rr in lists for r in rr if r[4] >= 10000 and r[3] > 180 and r[0] not in start}
    log.info("%d of %d starting videos answered, %d recommendations", sum(map(bool, lists)), len(start), len(found))
    return list(found.values())


def rated(rows):
    """Adds likes, dislikes (returnyoutubedislike.com's estimate) and views: [id, title, channel, seconds, likes, dislikes, views]."""
    t0 = time.time()

    def one(i_r):
        i, r = i_r
        time.sleep(max(0, t0 + i * 0.62 - time.time()))
        try:
            req = urllib.request.Request("https://returnyoutubedislikeapi.com/votes?videoId=" + r[0], headers={"User-Agent": "Mozilla/5.0"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read())
            return r[:4] + [d["likes"], d["dislikes"], max(d["viewCount"], r[4])]
        except Exception:
            return None

    random.shuffle(rows)
    with ThreadPoolExecutor(6) as ex:
        out = [r for r in ex.map(one, enumerate(rows[:MAX_RATED])) if r]
    log.info("%d of them rated", len(out))
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    for r in next_to("8G9pnE0bnfE"):
        print(r)
