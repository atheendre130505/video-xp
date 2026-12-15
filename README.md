# Video XP

A library of educational and artistic videos, sorted into domains, without YouTube's clickbait and autoplay.
**You choose** what to watch and line videos up in a **queue**; nothing plays by itself. Saying **good** or
**not good** teaches it which videos to list first.

**Open it:** https://atheendre130505.github.io/video-xp/
- **Laptop:** the "Video XP" Desktop shortcut (or `start.bat`) opens it as its own app window in Brave (no YouTube ads),
  without tabs or an address bar (`scripts/windows/`). Chrome / Edge only if Brave isn't installed.
- **Phone:** open the link in Brave (its shields block YouTube's ads). It's a plain web page, not an installed app,
  so every update arrives the next time it's opened.

## Choosing
- It opens on the library: the total number of videos, what you haven't finished, and every domain with its count.
- Open a domain to browse it (best for you, newest, most viewed, shortest or longest first), or search all titles and channels.
- **+ Queue** on any video adds it to your queue. In the queue: ↑ ↓ to reorder, ✕ to remove, ▶ to play. It's the same
  queue on all your devices (the newest edit wins, up to 250 videos).
- When a video ends or you rate it, you see the next one in your queue and it waits for you to press Play.
- "Not sorted yet" holds videos whose domain the sorter wasn't sure about; they are searchable too.

## Watching
| | Desktop | Phone |
|---|---|---|
| good / not good | G / B (or move the mouse → 👍 👎) | tap → 👍 👎 |
| pause | click, Space | tap |
| full screen on / off | F | tap → ⛶ |
| captions on / off | C | tap → CC |
| back to the library | H, browser Back | tap → Library, Back |
| next in your queue | N | tap → Next in queue |

- Nothing asks you to rate. The buttons stay hidden until you tap (phone) or move the mouse (laptop), and fade 2 s later.
- Only the video and its captions show. YouTube puts up its own title, pause button and "More videos" row for ~5 s
  after a video starts or resumes; those strips are blacked out (the button blurred) until it's gone.
- 👍 / 👎 asks to confirm first (Enter / tap "Yes"), with **Already seen** (S) as a third choice: a video you watched
  elsewhere is never shown again but says nothing about your taste. Esc or a tap on the video cancels.
- A video always resumes from the furthest point it reached, on any device.
- Every video plays at 1.2×, captions on by default (checked every 2 s and put back if YouTube drops them),
  and always fits the screen (black bars rather than cropping). Nothing is clipped, so captions are always fully
  visible (a few videos place their own captions at the top of the picture; YouTube doesn't let a page move them).
  There is no speed control and no skipping ahead or back.
- Anything you reacted to is never shown again (it stays in the database for learning).
- **Ads:** sponsor reads inside a video are skipped automatically (SponsorBlock data). If YouTube plays its own ad,
  an "Ad" label appears and your tap reaches YouTube's Skip button. Trailers and product promos are kept out of
  the library. Opening the site in Brave blocks YouTube's own ads altogether.
- Leave the tab or app and the video pauses; come back to the same open video and it carries on.
- Paused or finished, the screen goes black (a faint ❚❚ when paused): YouTube's own title, "More videos", replay
  button and logo never show.
- Close the app mid-video and it's under "Continue watching" next time, on any synced device.

## What's in it
Your subscriptions, the must-watch channels in `essentials.txt`, and channels found by topic searches. Each domain lists
its best matches first: chance you'll call it good (the model) + closeness to your taste + expected completion +
a small lift for newer videos. The cloud job writes `library.json` (domains and counts) and `lib/<n>.json` (one per domain).

## How it learns (GitHub Actions, every 6 h and shortly after you react)
1. **Candidates** (yt-dlp page listings, no API key): channels in `subscriptions.txt` and `essentials.txt`,
   searches across 16 categories, and more like what you called good. School/exam videos are dropped;
   shouting titles are kept out of the essential and explore slots.
2. **NLP model:** every title+channel is embedded with all-MiniLM-L6-v2 (a small pretrained language model),
   so "Japanese joinery" sits near "Swiss watchmaking" without shared tags.
3. **Taste vector:** the average direction of what you called good, pushed away from not good and rushed-and-abandoned videos.
   Ranking uses closeness to it.
4. **Deep model:** an MLP on the embedding + video numbers + your reactions per channel, trained on your
   reactions once there are 20+. Before that, a simple prior (subscriptions, essentials, popularity).

Not used: watch time as a goal, your old YouTube history (only to avoid repeats), transcripts/descriptions
(they need per-video requests that YouTube blocks from cloud servers).

## Devices stay in step (no setup)
Every device announces what it is doing (playing / paused, which video, where) to a shared relay (ntfy.sh)
and listens live for the others. Only one video plays at a time: when another device starts, this one pauses
and the video shows under "Continue watching" at the same spot. If both try to play at once, the laptop wins. The cloud reads the relay hourly, retrains, and publishes `state.json` (every video you rated,
unfinished videos, your queue).

## Privacy
The relay and `state.json` hold video ids, positions and your queue only (no name, no account), but they are not
encrypted: someone who found the relay address in the page could see which videos you rated or queued.
The full database lives encrypted (AES-256-GCM) on the `data` branch. `subscriptions.txt` is public.
