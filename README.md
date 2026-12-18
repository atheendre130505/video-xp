# MEtube

A YouTube-style app. Home shows videos from a list of about 750 channels (`channels.txt`): your subscriptions, channels seriously
recommended in forums (for learning, and for enjoyment: stories, film, art, music, comedy), and whatever you add. Beside every
video is YouTube's own "Up next" list. Content filters apply everywhere: adult content, clickbait, made-for-views titles. No autoplay.

## Adding a channel
Paste its link on a new line in **[channels.txt](https://github.com/atheendre130505/video-xp/edit/main/channels.txt)** (also linked in the app's menu) and
commit. Links to the channel or to any of its videos work. Delete a line to remove a channel. It takes about 15 minutes.

**Open it:** https://atheendre130505.github.io/video-xp/
- **Laptop:** the "MEtube" Desktop shortcut (or `start.bat`) opens it as its own app window in Brave (no YouTube ads),
  without tabs or an address bar (`scripts/windows/`). Chrome / Edge only if Brave isn't installed.
- **Phone:** open the link in Brave (its shields block YouTube's ads). It's a plain web page, not an installed app,
  so every update arrives the next time it's opened.

## Browsing
- **Home:** on every run the cloud job takes about 100 channels of the list (the ones you just added, 25 of your subscriptions, the
  others in turn) and from each up to 4 of its newest and 7 of its most viewed videos, as thumbnails, with the start of each description:
  links, sponsor lines, social handles and credits taken out (`summary` in `videos.py`). Tap a summary to read all of it.
  Some creators write nothing else; those say "No description from the creator."
- Left out, on home and in Up next: videos under 3 minutes, adult ones, clickbait (`BAIT`: "you won't believe", reactions, pranks,
  shouting titles, emoji bait…), trailers, live streams, music videos, news and the like (`NOT_FOR_HOME`), all in `site/index.html`.
- Your taste counts: channels whose videos you watch through come up more often, ones you leave in the first minutes less, and
  channels you subscribed to more.
- **Channels:** tap a channel's name for its page (its videos in this round, Subscribe, and a link to it on YouTube).
  **Subscribe** adds it to `channels.txt` under "added by you" (the cloud job commits that); **Subscriptions** in the menu lists them.
- **Don't show this channel:** the ⊘ next to a channel's name (on hover, always on a phone), or the button on its page. Its videos
  disappear from home, Up next and search on all your devices, and the cloud job takes it out of `channels.txt`. **Subscriptions**
  lists the channels you don't see, with "Show again".
- Mixed, at most 2 per channel per page. **→** brings other ones (prepared in advance, so it's instant), **←** goes back (also the
  arrow keys, and the buttons under the videos). Watched videos, and those shown in the last 3 days, don't come up again.
  Unfinished videos come first, under "Continue watching".
- **Search** looks through the videos the app has: this round of your channels' videos (about 900), the videos in their Up next
  lists (several thousand), your history and your queue. A web page can't read YouTube's own search results. Every word must be in the title, the summary or the channel's name. YouTube isn't searched and nothing is sent anywhere.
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

- **Up next (U, or the button at the top left):** YouTube's own list beside this video, through the same filters, with the
  channel's Subscribe button. For a video picked from an Up next list, that list goes on.
- Nothing plays by itself. When a video ends you see the next one in your queue and Up next, and it waits for you to press Play.
- Videos play at normal speed, resume where you left them on any device, and always fit the screen (no cropping).
- The buttons fade after 2 s (4 s on a phone) and stay while the video is paused.
- YouTube puts up its own title, pause button and "More videos" row for ~5 s after a video starts or resumes. No setting
  turns that off, so the strips are blacked out and our own pause button sits over YouTube's until it's gone.
- Leave the tab or app and the video pauses; come back and it carries on.
- **Ads:** sponsor reads inside a video are skipped automatically (SponsorBlock data). If YouTube plays its own ad, an "Ad"
  label appears and your tap reaches YouTube's Skip button. Brave blocks YouTube's own ads altogether.

## The cloud job (GitHub Actions, hourly)
Reads what your devices watched and your queue from the relay, keeps them in the encrypted database, picks videos of
the channels in `channels.txt` (`videos.py`) with their descriptions, and publishes the app with `videos.json` and `state.json` (your
history and queue). The videos aren't kept from run to run. It also runs when `channels.txt` changes.

## Devices stay in step (no setup)
Every device announces what it is playing and where to a shared relay (ntfy.envs.net, a community-run ntfy server; ntfy.sh stopped accepting messages from web pages in December 2026) and listens live for the others. Only one
video plays at a time: when another device starts, this one pauses. If both try at once, the laptop wins. The cloud reads the
relay hourly. The relay allows 250 messages a day from one home, so positions are sent on pause and every 10 minutes.

## Privacy
The relay and `state.json` hold what you watched, when and how far, and your queue (no name, no account). They are not
encrypted: someone who found the address in the page could read them. The full database lives encrypted (AES-256-GCM) on the
`data` branch. `subscriptions.txt` is public.
