# Spotify Language Playlist Builder

Detects the language of songs in your Spotify library (or a chosen playlist)
and creates new playlists grouped by language (with a country split for
African genres like Afrobeats/Amapiano -- see below).

## How it works

Spotify's API doesn't expose a "language" field for tracks, so this tool:
1. Pulls your tracks (Liked Songs, or a specific playlist)
2. Looks up each track's lyrics, trying [LRCLIB](https://lrclib.net), then
   [Musixmatch](https://developer.musixmatch.com) (if you've set an API
   key), then lyrics.ovh as a last resort -- see "Lyrics coverage" below
3. Runs language detection on the lyrics
4. Groups tracks by (detected language, country) and creates a playlist per
   group -- country is only set for African genres (see "Country grouping"
   below)
5. Tracks with no vocals get split into two playlists instead of one --
   see "Instrumental vs. no lyrics found" below

## Setup

1. **Install dependencies** (Python 3.9+):
   ```
   pip install -r requirements.txt
   ```

2. **Create a Spotify Developer app** at
   https://developer.spotify.com/dashboard (you likely already did this):
   - Add redirect URI: `http://127.0.0.1:8888/callback`
   - Copy your Client ID and Client Secret

3. **Set your credentials**:
   ```
   cp .env.example .env
   ```
   Then edit `.env` and paste in your Client ID / Secret.

   Optionally, also add a free [Musixmatch API key](https://developer.musixmatch.com)
   as `MUSIXMATCH_API_KEY` -- see "Lyrics coverage" below for why this helps.

## Usage

Preview first (no playlists created, just prints what *would* happen):
```
python spotify_language_playlists.py --source saved --limit 100 --dry-run
```

The first run opens a browser window asking you to log in and approve the
app — that's normal OAuth, and it only happens once (token gets cached
locally in `.spotify_token_cache`).

Once you're happy with the preview, run it for real:
```
python spotify_language_playlists.py --source saved --limit 100
```

To pull from a specific playlist instead of your Liked Songs:
```
python spotify_language_playlists.py --source playlist --playlist-id <id>
```

(Playlist ID is the string in a Spotify playlist URL, e.g.
`open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M` -> ID is
`37i9dQZF1DXcBWIGoYBM5M`.)

**Safe to re-run.** Liked a bunch of new songs? Just run the script again --
it finds the playlists it made last time and adds only the new tracks to
them, so you never end up with duplicate "Spanish" playlists piling up. See
"Re-running / idempotency" below for how it tells "a playlist I made" apart
from "a playlist you happen to have with the same name."

## Options

| Flag | Description |
|---|---|
| `--source` | `saved` (Liked Songs) or `playlist` |
| `--playlist-id` | Required if `--source playlist` |
| `--limit` | Max tracks to process (default 100). Start small — the lyrics lookup is one request per track and is rate-limited to be polite. |
| `--dry-run` | Preview groupings without creating playlists |
| `--name-prefix` | Optional text prepended to every created playlist name |
| `--lyrics-stats` | Print a breakdown of which lyrics source (LRCLIB / Musixmatch / lyrics.ovh) supplied each successful match |
| `--skip-english` | Don't create a playlist for tracks detected as English (English-language African-genre tracks, e.g. Afrobeats, are kept) |

## Lyrics coverage

For each track, lyrics are looked up across three sources, in order,
stopping at the first hit:

1. **[LRCLIB](https://lrclib.net)** -- free, keyless, no signup. Tried
   first because it noticeably outperforms lyrics.ovh on non-English
   catalogs (K-pop, Latin, Afrobeats, etc.).
2. **[Musixmatch](https://developer.musixmatch.com)** -- optional, only
   used if you set `MUSIXMATCH_API_KEY` in `.env`. Musixmatch has one of
   the largest lyrics catalogs around and is particularly strong on
   foreign-language/international music, so it's a good second opinion
   when LRCLIB doesn't have a track. Its free tier only returns a partial
   (~30%) snippet rather than full lyrics, but that's still enough text
   for reliable language detection.
3. **lyrics.ovh** -- free, keyless, kept as a last-resort fallback. Has
   the weakest non-English coverage of the three.

Run with `--lyrics-stats` to see how many tracks each source actually
contributed on your library -- a good way to gauge how much LRCLIB and
Musixmatch are helping vs. lyrics.ovh alone.

## Country grouping (Afrobeats, Amapiano, etc.)

Genre alone doesn't distinguish, say, Nigerian Afrobeats from South African
Amapiano from Tanzanian Bongo Flava -- but Spotify's own genre tags are
often specific enough to imply a country on their own (`amapiano`/`gqom` ->
South Africa, `bongo flava` -> Tanzania, `nigerian pop` -> Nigeria, etc.).
`classify_country()` checks **all** of an artist's genre tags against a
lookup table and appends the country to the playlist name when it finds a
match, e.g. `English - Nigeria`.

- Tracks tagged with only a broad pan-African genre (plain `afrobeats`,
  `afropop`, `afro house`) land in an **"Other African"** bucket instead of
  a guessed country.
- Everything outside African genres is unaffected -- no country suffix,
  grouping stays by language alone.
- This is a genre-tag lookup, not an artist-nationality lookup, so it'll
  miss country for African artists whose Spotify tags are generic (just
  `pop`, etc.). If the "Other African"/uncovered bucket ends up large on
  your library, a fallback via an artist-nationality API (e.g.
  MusicBrainz) would be the natural next step -- not implemented here.

## Instrumental vs. no lyrics found

Tracks with no vocals can't have a language detected, but they're split
into two separate playlists rather than one catch-all:

- **"Instrumental"** -- a track lands here either because:
  - [LRCLIB](https://lrclib.net) explicitly tags the entry as having no
    vocals (`instrumental: true`), confirmed against real tracks like the
    Zelda "Song of Storms" and the "Miami Vice Theme"; or
  - lyrics text WAS found, but it turned out to be pure ad-lib/
    vocalization repetition with no real language content -- e.g. a real
    Glass Beams track ("Mahal") whose only transcribed "lyrics" were the
    word "Ooh" repeated 53 times, with no LRCLIB instrumental flag set on
    that particular entry. langdetect was 99.9997% confident this was
    Dutch, which is exactly the kind of confident-but-wrong answer this
    case is meant to catch instead.
- **"No Lyrics Found"** -- neither signal above fired: no provider found
  lyrics text at all, and there's no instrumental confirmation either.
  Could be a genuine coverage gap (obscure or regional track) or an
  instrumental track nothing happened to flag as such -- these aren't
  distinguishable from the data we have.

Only LRCLIB carries the explicit instrumental flag; Musixmatch and
lyrics.ovh have no equivalent, so the first signal above only ever comes
from LRCLIB. The vocalization-repetition signal works regardless of which
provider supplied the text.

## Re-running / idempotency

Re-running the script (e.g. weekly, or after liking new songs) doesn't
create duplicate playlists. Before creating a playlist, it checks whether
it already made one with that exact name and, if so, adds only the tracks
that aren't already in it -- so new Liked Songs land in the right existing
playlist instead of triggering a new one.

"A playlist I already made" is decided by an exact match on the
description this script sets (`Auto-generated by Spotify Language
Playlist Builder`), not just by name -- so a playlist *you* made yourself
that happens to share a name (e.g. your own hand-picked "Spanish"
playlist) is left completely alone. The script creates its own
same-named playlist alongside yours rather than touching it.

**Duplicate songs are prevented too**, at two points: once when reading
your source tracks (a playlist, unlike Liked Songs, can contain the same
song more than once) and again right before writing to a playlist,
regardless of whether that playlist is brand new or already existed. A
song can't end up added to the same playlist twice, whether that's from
duplicate source data or from running the script multiple times.

## Known limitations

- **Lyrics coverage is still incomplete.** Even across three providers,
  some tracks -- especially very obscure ones -- won't have lyrics
  anywhere and land in "No Lyrics Found" (see above).
- **Genre is not currently used for grouping/naming.** Spotify's
  per-artist genre tags come back empty often enough in practice that
  grouping by genre mostly just produced an "Unclassified" catch-all, so
  it was removed. Genre tags are still fetched internally to power country
  classification (above), just not surfaced as their own playlist
  dimension.
- **Language detection isn't perfect**, especially on short lyric snippets
  or songs that mix languages.
- **Processing is slow by design** — it waits briefly between lyrics
  lookups to avoid hammering the free APIs. Expect roughly 1-2 tracks per
  second.
