# MEtube

A YouTube-style home page over a library of educational and artistic videos, without YouTube's clickbait, autoplay or
recommender. Nothing is learned from what you watch.

**Open it:** https://atheendre130505.github.io/video-xp/
- **Laptop:** the "MEtube" Desktop shortcut (or `start.bat`) opens it as its own app window in Brave (no YouTube ads),
  without tabs or an address bar (`scripts/windows/`). Chrome / Edge only if Brave isn't installed.
- **Phone:** open the link in Brave (its shields block YouTube's ads). It's a plain web page, not an installed app,
  so every update arrives the next time it's opened.

## Browsing
- **Home** shows 24 random videos from all domains mixed. **→** brings a new batch, **←** goes back through the ones you've
  had (also the arrow keys, and the buttons under the videos). Unfinished videos come first, under "Continue watching".
- A batch holds a few videos from the featured channels (`subscriptions.txt`, "| featured"), a few from the last 30 days, and
  the rest spread over the domains, at most one per channel. No video comes up twice until you've been through them all,
  and watched ones don't come up again. Shouting titles and sleep / ambience videos are kept off this page.
- Under each video: its title and topic. No channel, views or upload date.
- The chips on top narrow it to one domain (with its number of videos), if you want that.
- **Search** (Enter) shows YouTube's own results, 20 at a time, without Shorts and live streams. YouTube has no keyless
  search for web pages, so the words go through public services (two Invidious, one Piped instance, see `SOURCES` in
  `site/index.html`); if one is down the next is used, and if none answers the library is searched instead.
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
1. **Find videos** (yt-dlp page listings, no API key): channels in `subscriptions.txt` and `essentials.txt`, and topic
   searches. School / exam videos, trailers and product promos are dropped.
2. **Sort them into domains:** videos from topic searches and listed channels already have one. Every other video gets the
   domain of the 20 most similar ones, compared by a small language model (all-MiniLM-L6-v2) on title + channel. If that vote
   isn't clear it stays under "Not sorted yet".
3. **Publish** `library.json` (domains and counts), `mix.json` (a fresh random mix for the home page), `lib/<n>.json` (one per
   domain) and `state.json` (your history and queue).

## Devices stay in step (no setup)
Every device announces what it is playing and where to a shared relay (ntfy.sh) and listens live for the others. Only one
video plays at a time: when another device starts, this one pauses. If both try at once, the laptop wins. The cloud reads the
relay hourly.

## Privacy
The relay and `state.json` hold what you watched, when and how far, and your queue (no name, no account). They are not
encrypted: someone who found the address in the page could read them. The full database lives encrypted (AES-256-GCM) on the
`data` branch. `subscriptions.txt` is public. The search services see the words you search for and your IP address.
