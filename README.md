# MEtube

A YouTube-style home page with only exceptionally rated, educational and artful videos. No clickbait, no autoplay, no
recommender: nothing is learned from what you watch.

**Open it:** https://atheendre130505.github.io/video-xp/
- **Laptop:** the "MEtube" Desktop shortcut (or `start.bat`) opens it as its own app window in Brave (no YouTube ads),
  without tabs or an address bar (`scripts/windows/`). Chrome / Edge only if Brave isn't installed.
- **Phone:** open the link in Brave (its shields block YouTube's ads). It's a plain web page, not an installed app,
  so every update arrives the next time it's opened.

## Browsing
- Every video is either **Useful** or **Useless**; Home shows the useful ones.
- Useful means all of: its maker is in `approved.txt` (picked by hand: educational, well made, no AI narration, news or lecture
  dumps); it isn't a lecture, trailer or news item; it has 10,000+ views (beyond that, views don't matter); and it is
  exceptionally rated: at least 98.5% of its votes are likes and 12+ likes per 1,000 views.
- They are ranked by that rating, best first, 24 at a time. **→** brings the next batch, **←** goes back (also the arrow keys,
  and the buttons under the videos). At most 2 videos of one channel per batch; watched videos, and those shown in the last
  3 days, are left out. Unfinished videos come first, under "Continue watching".
- Under each video: just its title.
- **Useless** holds the rest, if you want to look.
- To change what gets in, edit `approved.txt` (who) and `essentials.txt` (whose channels are crawled), or `MIN_APPROVAL`,
  `MIN_LIKES`, `MIN_VIEWS` in `pipeline.py`.
- **Search** (Enter) shows YouTube's own results with 10,000+ views, the exceptionally rated ones first, without Shorts and live
  streams. YouTube has no keyless search for web pages, so the words go through public services (two Invidious, one Piped
  instance, see `SOURCES` in `site/index.html`); if one is down the next is used, and if none answers the useful videos are searched.
- **Adult content is off** and there's no switch: titles, channels and searches with adult words are left out of the library,
  search, queue and history (the list is `ADULT` in `site/index.html`), and YouTube doesn't play videos it marks 18+ on other
  sites. An adult video with an innocent title that YouTube hasn't marked can't be recognised.
- **+** on a video adds it to your **Queue** (reorder with ↑ ↓, remove with ✕, up to 250 videos).
- **History** lists everything you've watched by day, and how far you got.
- Queue and history are the same on all your devices.

## Watching
| | Laptop | Phone |
|---|---|---|
| show the buttons | move the mouse | tap |
| pause / play | click, Space, the middle button | the middle button |
| back to the videos | Back button, Esc, H, browser Back | Back |
| next in your queue | N | tap → Next in queue |
| captions (off until you turn them on) | C | tap → CC |
| full screen on / off | F | tap → ⛶ |

- Nothing plays by itself. When a video ends you see the next one in your queue, and it waits for you to press Play.
- Videos play at normal speed, resume where you left them on any device, and always fit the screen (no cropping).
- The buttons fade after 2 s (4 s on a phone) and stay while the video is paused.
- YouTube puts up its own title, pause button and "More videos" row for ~5 s after a video starts or resumes. No setting
  turns that off, so the strips are blacked out and our own pause button sits over YouTube's until it's gone.
- Leave the tab or app and the video pauses; come back and it carries on.
- **Ads:** sponsor reads inside a video are skipped automatically (SponsorBlock data). If YouTube plays its own ad, an "Ad"
  label appears and your tap reaches YouTube's Skip button. Brave blocks YouTube's own ads altogether.

## The cloud job (GitHub Actions, hourly; new videos at most every 6 h)
1. **Find videos** (yt-dlp page listings, no API key): the channels in `essentials.txt`, the approved ones in
   `subscriptions.txt`, and the other approved ones in turn.
2. **Rate them:** likes and (estimated) dislikes from [Return YouTube Dislike](https://returnyoutubedislike.com), 1,500 videos a
   run, again after 60 days. A video isn't listed until it has a rating.
3. **Publish** `library.json` (counts), `useful/<n>.json` (best rated first), `useless/<n>.json` and `state.json` (your history
   and queue).

## Devices stay in step (no setup)
Every device announces what it is playing and where to a shared relay (ntfy.sh) and listens live for the others. Only one
video plays at a time: when another device starts, this one pauses. If both try at once, the laptop wins. The cloud reads the
relay hourly. The relay allows 250 messages a day from one home, so positions are sent on pause and every 10 minutes.

## Privacy
The relay and `state.json` hold what you watched, when and how far, and your queue (no name, no account). They are not
encrypted: someone who found the address in the page could read them. The full database lives encrypted (AES-256-GCM) on the
`data` branch. `subscriptions.txt` is public. The search services see the words you search for and your IP address.
