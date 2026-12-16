# MEtube

A YouTube-style home page that shows only educational, well-made videos. It takes YouTube's own current recommendations, filters
them hard, and shows what's left. No videos are stored, no autoplay, no topics to pick.

**Open it:** https://atheendre130505.github.io/video-xp/
- **Laptop:** the "MEtube" Desktop shortcut (or `start.bat`) opens it as its own app window in Brave (no YouTube ads),
  without tabs or an address bar (`scripts/windows/`). Chrome / Edge only if Brave isn't installed.
- **Phone:** open the link in Brave (its shields block YouTube's ads). It's a plain web page, not an installed app,
  so every update arrives the next time it's opened.

## Browsing
- **Home:** the cloud job asks YouTube what it recommends next to 60 good videos (a built-in set of artful ones, and some you
  watched), about 1,000 videos, replaced on every run. The app takes a random part of them per batch and shows what these filters
  leave. When you've been through them all, it asks for more live.
  - 10,000+ views (beyond that, views don't matter) and longer than 3 minutes
  - at least **97%** of its votes are likes (`MIN_APPROVAL`)
  - educational: its channel is in `site/channels.txt`, or its title names a subject (`A_SUBJECT`) and isn't a music video, trailer,
    gameplay, comedy, politics, motivation, random lecture and so on (`NOT_EDUCATIONAL`); all in `site/index.html`
- Best rated first (likes per view break near-ties), at most 2 per channel. **→** brings a new batch (prepared in advance, so it's
  instant), **←** goes back (also the arrow keys, and the buttons under the videos). Watched videos, and those shown in the last
  3 days, don't come up again. Unfinished videos come first, under "Continue watching". Under each video: just its title.
- **`site/channels.txt`** is the list of trusted channels: those recommended by two or more people in "favourite YouTube channels"
  threads on Hacker News, published lists, and earlier picks. Add or delete lines freely.
- **Search** (Enter) shows YouTube's own results with 10,000+ views, those rated 97%+ first, without Shorts and live streams.
- Search, and more recommendations once the prepared ones run out, go through public services (Invidious and Piped instances, see
  `SOURCES` and `MIRROR`), because YouTube has no keyless way for a web page to ask. They refuse a home that asks too often.
- **Adult content is off** and there's no switch: titles, channels and searches with adult words are left out of home,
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

## The cloud job (GitHub Actions, hourly)
Reads what your devices watched and your queue from the relay, keeps them in the encrypted database, fetches YouTube's current
recommendations (`recommend.py`) with their ratings, and publishes the app with `recs.json` and `state.json` (your history and
queue). Recommendations aren't kept from run to run. Ratings come from
[Return YouTube Dislike](https://returnyoutubedislike.com) (dislikes are that project's estimates).

## Devices stay in step (no setup)
Every device announces what it is playing and where to a shared relay (ntfy.sh) and listens live for the others. Only one
video plays at a time: when another device starts, this one pauses. If both try at once, the laptop wins. The cloud reads the
relay hourly. The relay allows 250 messages a day from one home, so positions are sent on pause and every 10 minutes.

## Privacy
The relay and `state.json` hold what you watched, when and how far, and your queue (no name, no account). They are not
encrypted: someone who found the address in the page could read them. The full database lives encrypted (AES-256-GCM) on the
`data` branch. `subscriptions.txt` is public. The services that pass on search and recommendations see
the words you search for, the starting videos and your IP address.
