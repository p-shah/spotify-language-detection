# Spotify Language Playlist Builder

Detects the language of songs in your Spotify library (or a chosen playlist)
and creates new playlists grouped by language + genre.

## How it works

Spotify's API doesn't expose a "language" field for tracks, so this tool:
1. Pulls your tracks (Liked Songs, or a specific playlist)
2. Looks up each track's lyrics, trying [LRCLIB](https://lrclib.net), then
   [Musixmatch](https://developer.musixmatch.com) (if you've set an API
   key), then lyrics.ovh as a last resort -- see "Lyrics coverage" below
3. Runs language detection on the lyrics
4. Looks up each artist's genre tags via Spotify
5. Groups tracks by (detected language, genre) and creates a playlist per group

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

## Options

| Flag | Description |
|---|---|
| `--source` | `saved` (Liked Songs) or `playlist` |
| `--playlist-id` | Required if `--source playlist` |
| `--limit` | Max tracks to process (default 100). Start small — the lyrics lookup is one request per track and is rate-limited to be polite. |
| `--dry-run` | Preview groupings without creating playlists |
| `--name-prefix` | Optional text prepended to every created playlist name |
| `--lyrics-stats` | Print a breakdown of which lyrics source (LRCLIB / Musixmatch / lyrics.ovh) supplied each successful match |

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

## Known limitations

- **Lyrics coverage is still incomplete.** Even across three providers,
  some tracks -- especially very obscure or instrumental ones -- won't
  have lyrics anywhere. Those are skipped and reported at the end.
- **Genre is per-artist, not per-track.** Spotify only tags genres at the
  artist level, and artists often carry many tags. The script uses the
  first (usually most prominent) tag. You can edit `build_groups()` in the
  script to change this logic, e.g. to normalize into broader buckets.
- **Language detection isn't perfect**, especially on short lyric snippets
  or songs that mix languages.
- **Processing is slow by design** — it waits briefly between lyrics
  lookups to avoid hammering the free APIs. Expect roughly 1-2 tracks per
  second.
