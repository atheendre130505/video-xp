# MEtube

A small personal cinema on top of YouTube. It shows the channels you subscribed to and no others: forty videos a day, then it's
done. No recommendations, nothing learned from what you watch, nothing beside or after a video, no autoplay.

**Open it:** https://atheendre130505.github.io/video-xp/
- **Laptop:** the "MEtube" Desktop shortcut (or `start.bat`) opens it as its own app window in Brave (no YouTube ads),
  without tabs or an address bar (`scripts/windows/`). Chrome / Edge only if Brave isn't installed.
- **Phone:** open the link in Brave (its shields block YouTube's ads). It's a plain web page, not an installed app,
  so every update arrives the next time it's opened.

## Browsing
- **Today:** forty videos, each from a different subscribed channel. The channels simply take turns (one you just added goes first);
  half the time it's one of the channel's ten newest videos, otherwise any of them. There is no refresh: the next ones come
  tomorrow. Below them, up to three videos you haven't finished. It isn't a limit: everything below is open all day.
- **Subscriptions:** your channels. Tap one for everything it has made (up to its newest 1,500 videos), **Unsubscribe** to take its
  videos out of Today and search at once. They're the channels under "added by you" and "your subscriptions" in `channels.txt`.
- **Catalogue** (Subscriptions → Find channels): the other channels of `channels.txt`, recommended in forums or picked, each with three
  of its videos and a **Subscribe** button. They show up nowhere else. **Drop** (also ⊘ next to a channel's name) takes a channel out
  of the catalogue too; dropped ones are listed under Subscriptions and can be taken back.
- **Library:** your queue, and the videos you kept. When a video ends the app asks one thing: keep it, done, or drop the channel.
- **Search** covers all videos of your subscriptions, your library and your history; every word must be in the title or the channel's
  name. For anything else, find it on YouTube and **paste its link** in the search box: it goes into your queue.
- Changes to your subscriptions go into [channels.txt](https://github.com/atheendre130505/video-xp/edit/main/channels.txt) with the next cloud run; you can
  also edit that file yourself (paste a channel's or a video's link on a new line).
- Left out everywhere: videos under 3 minutes, clickbait titles (`BAIT`), trailers, live streams, music videos, news and the like
  (`NOT_FOR_HOME`), both in `site/index.html`.
- **Sexual content is off** and there's no switch: titles, channels and searches with sexual words are left out of home,
  search, queue and history (the list is `ADULT` in `site/index.html`). Other 18+ labels (graphic, uncensored, explicit:
  `MATURE`) are left out only for channels you don't subscribe to. IShowSpeed, Kai Cenat, AMP and Fanum
  (`SEXUAL_ONLY`) get the sexual filter and nothing else. YouTube doesn't play videos it marks 18+ on other
  sites. An adult video with an innocent title that YouTube hasn't marked can't be recognised.
- **+** on a video adds it to your **Queue** (reorder with ↑ ↓, remove with ✕, up to 250 videos).
- **History** lists everything you've watched by day, and how far you got.
- Subscriptions, library, queue and history are the same on all your devices.

## Watching
| | Laptop | Phone |
|---|---|---|
| show the buttons | move the mouse | tap |
| pause / play | click, Space, the middle button | the middle button |
| back to the videos | Back button, Esc, H, browser Back | Back |
| next in your queue | N | tap → Next in queue |
| captions (off until you turn them on) | C | tap → CC |
| full screen on / off | F | tap → ⛶ |

- Nothing plays by itself, and nothing is suggested when a video ends.
- Videos play at normal speed, resume where you left them on any device, and always fit the screen (no cropping).
- The buttons fade after 2 s (4 s on a phone) and stay while the video is paused.
- YouTube puts up its own title, pause button and "More videos" row for ~5 s after a video starts or resumes. No setting
  turns that off, so the strips are blacked out and our own pause button sits over YouTube's until it's gone.
- Leave the tab or app and the video pauses; come back and it carries on.
- **Ads:** sponsor reads inside a video are skipped automatically (SponsorBlock data). If YouTube plays its own ad, an "Ad"
  label appears and your tap reaches YouTube's Skip button. Brave blocks YouTube's own ads altogether.

## The cloud job (GitHub Actions, hourly)
Reads what your devices did from the relay, keeps it in the encrypted database, tops up the list of videos of your subscribed
channels, plans the forty of each day a week ahead (so a late run doesn't matter), and publishes the app with `today.json`,
`archive.json`, `channels.json`, `catalog.json` and `state.json` (`pipeline.py`, `videos.py`). It also runs when `channels.txt` changes.

## Devices stay in step (no setup)
Every device announces what it is playing and where to a shared relay (ntfy.envs.net, a community-run ntfy server; ntfy.sh stopped accepting messages from web pages in December 2026) and listens live for the others. Only one
video plays at a time: when another device starts, this one pauses. If both try at once, the laptop wins. The cloud reads the
relay hourly. The relay allows 250 messages a day from one home, so positions are sent on pause and every 10 minutes.

## Privacy
The relay and `state.json` hold what you watched, when and how far, your queue, the videos you kept and your subscriptions (no name, no account). They are not
encrypted: someone who found the address in the page could read them. The full database lives encrypted (AES-256-GCM) on the
`data` branch. `channels.txt` is public.
