#!/usr/bin/env python3
"""
Spotify Language Playlist Builder
----------------------------------
Reads tracks from your Spotify library (or a specific playlist), detects the
language of each song using its lyrics, and creates new playlists in your
account grouped by language, with an extra country split for African genres
(Afrobeats, Amapiano, etc.) -- see COUNTRY GROUPING below. Tracks with no
vocals to detect a language from are split into two playlists rather than
lumped together: "Instrumental" for tracks LRCLIB confirms have no lyrics,
and "No Lyrics Found" for tracks we simply couldn't find lyrics for (a
coverage gap, not a confirmed instrumental) -- see INSTRUMENTAL VS. NOT
FOUND below.

Safe to re-run any time (e.g. after liking new songs): playlists this
script created before are found and topped up with just the new tracks,
never duplicated -- see RE-RUNNING / IDEMPOTENCY below.

SETUP
-----
1. pip install -r requirements.txt
2. Copy .env.example to .env and fill in your Spotify Client ID / Secret
   (from https://developer.spotify.com/dashboard).
3. Run:  python spotify_language_playlists.py --source saved --dry-run
   Remove --dry-run once you're happy with the preview to actually create
   playlists.

LIMITATIONS (please read)
--------------------------
- Spotify's API does not expose a "language" field for tracks. This script
  works around that by fetching lyrics and running language detection on
  the text. It tries multiple lyrics providers in order, per track, until
  one returns something (see LYRICS PROVIDERS below). Coverage is still
  incomplete -- instrumental tracks, obscure songs, and some catalogs won't
  have lyrics available anywhere, and those tracks go into the
  "Instrumental" or "No Lyrics Found" playlist (see below) instead of
  being silently dropped.
- Genre is NOT currently used for grouping/naming (it was, but was removed
  -- see build_groups()'s docstring for why: Spotify's per-artist genre
  tags come back empty often enough in practice that it mostly just
  produced an "Unclassified" catch-all). Artist genre tags are still
  fetched and used internally for the African-country classification
  below, just not surfaced as their own playlist dimension anymore.

COUNTRY GROUPING (Afrobeats, Amapiano, etc.)
---------------------------------------------
Spotify's own genre tags for African music are often specific enough to
imply a country on their own (e.g. "amapiano"/"gqom" -> South Africa,
"bongo flava" -> Tanzania, "nigerian pop" -> Nigeria), so classify_country()
scans ALL of an artist's genre tags against GENRE_COUNTRY_MAP and appends a
country to the playlist name/grouping when it finds a match. Tracks tagged
with only a broad pan-African genre (plain "afrobeats", "afropop", "afro
house") land in an "Other African" bucket instead of a specific country.
Everything else (the vast majority of your library) is unaffected --
country stays unset and grouping is just by language. This is a genre-tag
lookup, not an artist-nationality lookup, so it'll miss country for African
artists whose Spotify tags are generic or empty; if that "Other African"/
uncovered bucket turns out large in practice, a fallback via an artist-
nationality API (e.g. MusicBrainz) would be the next step -- not
implemented here.

INSTRUMENTAL VS. NOT FOUND
----------------------------
Tracks with no vocals can't have a language detected, but "definitely
instrumental" and "we couldn't find the lyrics" are different situations
and get different playlists. There are two independent ways a track ends
up classified instrumental in build_groups():
  1. LRCLIB tags entries it knows have no vocals with `instrumental: true`
     (confirmed empirically against tracks like "Song of Storms" and the
     "Miami Vice Theme" -- both come back with null lyrics and
     instrumental=true). get_lyrics() surfaces this as its third return
     value.
  2. Lyrics text IS found, but it's just ad-lib/vocalization repetition
     with no real language content (e.g. a real Glass Beams track whose
     only transcribed "lyrics" were the word "Ooh" repeated 53 times, with
     no LRCLIB instrumental flag set on that entry). Confirmed empirically:
     langdetect was 99.9997% confident this was Dutch. There's no real
     signal to detect a language from either way, so this counts as
     instrumental too -- see _has_enough_lexical_variety().
A track only falls to "No Lyrics Found" if NEITHER signal fires: no
provider found lyrics text at all, and there's no instrumental
confirmation either (a genuine coverage gap, or an instrumental track
nothing happened to flag as such). LRCLIB is the only provider with an
explicit instrumental flag; Musixmatch and lyrics.ovh have no equivalent,
so signal #1 above only ever comes from LRCLIB.
- Language detection on short lyric snippets is not 100% accurate,
  especially for songs that mix languages (fairly common in e.g. reggaeton,
  K-pop, Afrobeats). Treat results as "best guess." Korean, Japanese, and
  Devanagari-script Hindi are detected directly from their scripts, which
  sidesteps most of langdetect's confusion on mixed-language lyrics text.
  Romanized Hindi/Bollywood lyrics (very common in Latin script rather than
  Devanagari) get a targeted correction too, since langdetect otherwise
  tends to mistake them for Indonesian/Malay -- see ROMANIZED_HINDI_MARKERS
  below. Romanized Japanese (romaji) lyrics get the same treatment -- some
  lyrics sources provide J-pop lyrics transliterated to Latin script with
  no kana at all, which langdetect tends to mistake for Somali/Swahili
  (observed on a real Fujii Kaze track) -- see ROMANIZED_JAPANESE_MARKERS
  below. Han-script text (Chinese/Kanji-heavy Japanese) also gets a sanity
  check: langdetect can misfire on Han text with an implausible guess (e.g.
  it confidently mis-tagged real Traditional Chinese lyrics as Korean, with
  zero Hangul characters present) -- Han-heavy text is corrected to Chinese
  unless it's already been identified as Japanese via kana or a kokuji
  (Japan-only kanji) match. The one case that's still genuinely ambiguous:
  short Kanji-only Japanese text with no kokuji characters and not enough
  text to trip the Han-heavy override, which can still land as Chinese.
- Lyrics sources are crowdsourced/community-editable and occasionally
  contain garbage or mismatched entries for a track (observed: a bogus
  LRCLIB entry for a real song that was just a repeated gibberish phrase).
  langdetect on nonsense text tends to produce a near-tied, low-confidence
  guess rather than a clear winner, so detect_language() requires the top
  candidate to beat the runner-up by LANGDETECT_MIN_MARGIN; near-ties are
  treated as undetectable (skipped) instead of returning an arbitrary
  language. This is margin-based rather than a flat confidence cutoff so
  it doesn't reject legitimately mixed-language lyrics (Afrobeats English/
  Pidgin, reggaeton Spanish/English, etc.), which usually still have a
  clear leader even at a modest absolute score.
- The margin check above catches low-confidence garbage, but some lyrics
  entries are high-confidence garbage instead: real (non-mismatched)
  LRCLIB entries whose only transcribed content is ad-lib/vocalization
  repetition, e.g. "Ooh" repeated dozens of times with no other words.
  langdetect can be extremely confident on that kind of text (observed: a
  real Glass Beams track scored 99.9997% "Dutch" on 53 repetitions of the
  single word "ooh") since there's a clear statistical winner even though
  there's no real language content. _has_enough_lexical_variety() guards
  the langdetect path by requiring at least 4 distinct words once a text
  has 15+ words; text this repetitive is treated as instrumental (see
  INSTRUMENTAL VS. NOT FOUND above) rather than a confident wrong answer.
  Doesn't affect script-based detection (kana/Hangul/Devanagari), which is
  a real signal regardless of repetition.

RE-RUNNING / IDEMPOTENCY
--------------------------
Re-running this script (e.g. weekly, or right after liking a batch of new
songs) does NOT create duplicate playlists. create_playlists() looks for a
playlist it already made with the target name and, if found, adds only the
tracks that aren't already in it -- new Liked Songs land in the right
existing playlist, and tracks already there are never re-added.

"A playlist it already made" is decided by an exact description match
(PLAYLIST_DESCRIPTION), not just by name, fetched from the single-playlist
endpoint (GET /playlists/{id}) rather than the playlist-list endpoint --
Spotify's own docs note the list endpoint only reliably returns
`description` for "modified, verified playlists," so trusting it there
would silently miss real matches. This also means a playlist YOU made
yourself with a name that happens to collide (e.g. your own "Spanish"
playlist) is left alone -- the script creates its own same-named playlist
alongside it rather than adding tracks to yours or overwriting its
description.

Duplicate songs are also prevented at two layers: get_source_tracks()
dedupes by track ID up front (a playlist source, unlike Liked Songs, can
legitimately contain the same track more than once), and _upsert_playlist()
dedupes by URI again right at the write boundary before creating/updating
a playlist, regardless of what its caller passes in. Combined with the
existing-track check above, a song can't end up duplicated within a
playlist either from source data or from re-running the script.

LYRICS PROVIDERS
-----------------
Providers are tried in this order, per track, stopping at the first hit:
  1. LRCLIB (https://lrclib.net) -- free, keyless, no signup. In practice
     it has noticeably better coverage than lyrics.ovh for non-English
     catalogs (K-pop, Latin, Afrobeats, etc.), so it's tried first. It's a
     crowdsourced database with multiple submissions per track sometimes,
     occasionally including a bad/placeholder entry, so get_lyrics_lrclib()
     takes a majority vote across all of a track's submissions rather than
     trusting a single "best match" result -- see its docstring.
  2. Musixmatch (https://developer.musixmatch.com) -- optional, requires a
     free API key set as MUSIXMATCH_API_KEY in .env. Musixmatch has one of
     the largest lyrics catalogs and is particularly strong on foreign-
     language/international music, which is why it's included as a second
     opinion. Its free tier only returns a partial (~30%) lyrics snippet
     rather than the full song -- that's a Musixmatch API limitation, not
     a bug here, but it's still enough text for language detection to work
     reliably. Skipped automatically if no API key is configured.
  3. lyrics.ovh -- free, keyless, last resort. Weakest non-English coverage
     of the three, kept only as a final fallback.
Run with --lyrics-stats to see how many tracks each provider contributed,
which is a good way to see how much LRCLIB/Musixmatch actually help vs.
lyrics.ovh alone on your specific library.
"""

import argparse
import os
import re
import sys
import time
from collections import Counter, defaultdict

import requests
from dotenv import load_dotenv

try:
    import spotipy
    from spotipy.exceptions import SpotifyException
    from spotipy.oauth2 import SpotifyOAuth
except ImportError:
    sys.exit("Missing dependency. Run: pip install -r requirements.txt")

try:
    from langdetect import detect_langs, DetectorFactory
    DetectorFactory.seed = 0  # deterministic results
except ImportError:
    sys.exit("Missing dependency. Run: pip install -r requirements.txt")

load_dotenv()

CLIENT_ID = os.getenv("SPOTIPY_CLIENT_ID")
CLIENT_SECRET = os.getenv("SPOTIPY_CLIENT_SECRET")
REDIRECT_URI = os.getenv("SPOTIPY_REDIRECT_URI", "http://127.0.0.1:8888/callback")
MUSIXMATCH_API_KEY = os.getenv("MUSIXMATCH_API_KEY")

SCOPES = "user-library-read playlist-read-private playlist-modify-public playlist-modify-private"

# Map ISO 639-1 codes returned by langdetect to human-readable names.
# Covers all 55 languages langdetect can return (not just the common ones)
# -- an unmapped code falls back to showing the raw ISO code in playlist
# names (e.g. "ta - ..." instead of "Tamil - ..."), which is what tipped us
# off that Tamil/Punjabi tracks were being detected correctly but displayed
# as bare codes because they were missing from this map.
LANGUAGE_NAMES = {
    "af": "Afrikaans", "ar": "Arabic", "bg": "Bulgarian", "bn": "Bengali",
    "ca": "Catalan", "cs": "Czech", "cy": "Welsh", "da": "Danish",
    "de": "German", "el": "Greek", "en": "English", "es": "Spanish",
    "et": "Estonian", "fa": "Persian", "fi": "Finnish", "fr": "French",
    "gu": "Gujarati", "he": "Hebrew", "hi": "Hindi", "hr": "Croatian",
    "hu": "Hungarian", "id": "Indonesian", "it": "Italian", "ja": "Japanese",
    "kn": "Kannada", "ko": "Korean", "lt": "Lithuanian", "lv": "Latvian",
    "mk": "Macedonian", "ml": "Malayalam", "mr": "Marathi", "ne": "Nepali",
    "nl": "Dutch", "no": "Norwegian", "pa": "Punjabi", "pl": "Polish",
    "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sk": "Slovak",
    "sl": "Slovenian", "so": "Somali", "sq": "Albanian", "sv": "Swedish",
    "sw": "Swahili", "ta": "Tamil", "te": "Telugu", "th": "Thai",
    "tl": "Tagalog", "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu",
    "vi": "Vietnamese", "zh-cn": "Chinese", "zh-tw": "Chinese",
}

# Substrings of Spotify artist genre tags that name (or strongly imply) a
# country. Checked against ALL of an artist's genre tags, not just the
# first, since Spotify's African-music tags are often specific enough to
# carry country info on their own (e.g. "amapiano" -> South Africa) without
# needing a separate lookup against an artist-nationality API. Order
# matters: more specific substrings are listed first so e.g. "south
# african" is checked before a bare "african" would ever be added.
GENRE_COUNTRY_MAP = [
    # Nationality-adjective tags Spotify attaches directly to genre names.
    ("nigerian", "Nigeria"), ("naija", "Nigeria"),
    ("ghanaian", "Ghana"),
    ("south african", "South Africa"),
    ("kenyan", "Kenya"),
    ("tanzanian", "Tanzania"),
    ("congolese", "DR Congo"),
    ("cameroonian", "Cameroon"),
    ("senegalese", "Senegal"),
    ("angolan", "Angola"),
    ("ivorian", "Ivory Coast"),
    # Named genres/scenes tied to one country even without a nationality
    # adjective in the tag.
    ("amapiano", "South Africa"), ("gqom", "South Africa"), ("kwaito", "South Africa"),
    ("bongo flava", "Tanzania"),
    ("gengetone", "Kenya"),
    ("azonto", "Ghana"), ("hiplife", "Ghana"), ("highlife", "Ghana"),
    ("alte", "Nigeria"),
    ("coupe-decale", "Ivory Coast"), ("coupé-décalé", "Ivory Coast"), ("zouglou", "Ivory Coast"),
    ("soukous", "DR Congo"), ("rumba congolaise", "DR Congo"),
    ("makossa", "Cameroon"), ("bikutsi", "Cameroon"),
    ("mbalax", "Senegal"),
    ("kuduro", "Angola"), ("kizomba", "Angola"),
]

# Broad, pan-African genre tags that indicate African music but don't name
# a specific country on their own. Tracks tagged with only these fall into
# an "Other African" bucket rather than being left out of country grouping
# entirely.
GENERIC_AFRO_GENRE_KEYWORDS = ("afrobeats", "afrobeat", "afropop", "afro pop", "afro house")


def classify_country(genres):
    """
    Best-effort country for an artist based on ALL of their Spotify genre
    tags (not just the first). Returns a country name, "Other African" for
    recognized-but-unspecific African genres, or None if nothing matched.
    """
    tags = [g.lower() for g in genres]
    for tag in tags:
        for keyword, country in GENRE_COUNTRY_MAP:
            if keyword in tag:
                return country
    for tag in tags:
        if any(keyword in tag for keyword in GENERIC_AFRO_GENRE_KEYWORDS):
            return "Other African"
    return None


def authenticate():
    if not CLIENT_ID or not CLIENT_SECRET:
        sys.exit(
            "Missing SPOTIPY_CLIENT_ID / SPOTIPY_CLIENT_SECRET.\n"
            "Copy .env.example to .env and fill in your credentials."
        )
    auth_manager = SpotifyOAuth(
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        redirect_uri=REDIRECT_URI,
        scope=SCOPES,
        cache_path=".spotify_token_cache",
    )
    return spotipy.Spotify(auth_manager=auth_manager)


def get_source_tracks(sp, source, playlist_id=None, limit=200):
    """Return a list of dicts: {id, name, artist_name, artist_id, uri}."""
    tracks = []
    if source == "saved":
        results = sp.current_user_saved_tracks(limit=50)
        while results and len(tracks) < limit:
            for item in results["items"]:
                t = item["track"]
                if not t:
                    continue
                tracks.append({
                    "id": t["id"],
                    "uri": t["uri"],
                    "name": t["name"],
                    "artist_name": t["artists"][0]["name"],
                    "artist_id": t["artists"][0]["id"],
                })
            results = sp.next(results) if results["next"] else None
    elif source == "playlist":
        if not playlist_id:
            sys.exit("--playlist-id is required when --source playlist is used.")
        results = sp.playlist_items(playlist_id, limit=100)
        while results and len(tracks) < limit:
            for item in results["items"]:
                t = item.get("track")
                if not t:
                    continue
                tracks.append({
                    "id": t["id"],
                    "uri": t["uri"],
                    "name": t["name"],
                    "artist_name": t["artists"][0]["name"],
                    "artist_id": t["artists"][0]["id"],
                })
            results = sp.next(results) if results["next"] else None
    else:
        sys.exit(f"Unknown source: {source}")

    # A playlist (unlike Liked Songs) can contain the same track more than
    # once, so dedupe by Spotify track ID -- avoids redundant lyrics
    # lookups and, more importantly, avoids ever queuing the same song to
    # be added to a playlist twice.
    seen_ids = set()
    deduped = []
    for t in tracks:
        if t["id"] in seen_ids:
            continue
        seen_ids.add(t["id"])
        deduped.append(t)

    return deduped[:limit]


def should_retry_artist_request(exc):
    """Return True when Spotify rejects an artist batch request and a retry is worth trying."""
    if isinstance(exc, requests.exceptions.HTTPError):
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        if status_code == 403:
            return True
        message = str(exc).lower()
        if "403" in message or "forbidden" in message:
            return True
    if isinstance(exc, SpotifyException):
        status_code = getattr(exc, "http_status", None)
        if status_code == 403:
            return True
        message = str(exc).lower()
        if "403" in message or "forbidden" in message:
            return True
    message = str(exc).lower()
    return "403" in message or "forbidden" in message


def get_artist_genres(sp, artist_ids):
    """Batch-fetch genres for a set of artist IDs. Returns {artist_id: [genres]}."""
    genres = {}
    ids = list(dict.fromkeys(artist_ids))  # dedupe, preserve order

    def fetch_batch(batch, batch_size):
        if not batch:
            return
        try:
            resp = sp.artists(batch)
        except Exception as exc:
            if not should_retry_artist_request(exc):
                print(f"Spotify artist lookup failed for batch of {len(batch)} IDs; skipping genre lookup for this batch.")
                return
            if batch_size <= 1:
                print(f"Spotify artist lookup failed for batch of {len(batch)} IDs; skipping genre lookup for this batch.")
                return
            print(f"Spotify rejected artist lookup batch ({len(batch)} IDs); retrying in smaller chunks...")
            midpoint = len(batch) // 2
            next_size = max(1, batch_size // 2)
            fetch_batch(batch[:midpoint], next_size)
            fetch_batch(batch[midpoint:], next_size)
            return

        for artist in resp.get("artists", []):
            if not isinstance(artist, dict):
                continue
            artist_id = artist.get("id")
            if artist_id:
                genres[artist_id] = artist.get("genres", [])

    fetch_batch(ids, 50)
    return genres


def get_lyrics_lrclib(title, artist, timeout=6):
    """
    Best-effort lyrics lookup via LRCLIB (https://lrclib.net) -- free,
    keyless, no signup required. Has noticeably better coverage of
    non-English catalogs than lyrics.ovh. Returns (lyrics_text_or_None,
    is_instrumental).

    Uses the /search endpoint (which can return many crowdsourced entries
    for the same track) and takes the most common lyrics text among them,
    rather than /get's single "best match", which turned out to sometimes
    land on a bad entry: observed a real track with 20 LRCLIB submissions,
    14 with the correct ~3500-character lyrics and 6 with a 16-word
    repeated-gibberish placeholder -- /get returned the placeholder.
    Majority vote picks the real lyrics without needing to guess which
    individual entry is trustworthy. Falls back to /get if search comes up
    empty (e.g. very obscure tracks that only have one exact-match entry).

    LRCLIB entries carry an `instrumental: true` flag for tracks it knows
    have no vocals (confirmed empirically: video game/film themes like
    "Song of Storms" and "Miami Vice Theme" come back with plainLyrics/
    syncedLyrics both null and instrumental=true). When no candidate has
    actual lyrics text but at least one is flagged instrumental, we report
    that as a confirmed "no vocals to detect a language from", distinct
    from simply not finding the track anywhere.
    """
    try:
        resp = requests.get(
            "https://lrclib.net/api/search",
            params={"track_name": title, "artist_name": artist},
            timeout=timeout,
        )
        if resp.status_code == 200:
            results = resp.json()
            texts = [
                r.get("plainLyrics") or r.get("syncedLyrics")
                for r in results
            ]
            texts = [t for t in texts if t]
            if texts:
                return Counter(texts).most_common(1)[0][0], False
            if results and any(r.get("instrumental") for r in results):
                return None, True
    except requests.RequestException:
        pass

    try:
        resp = requests.get(
            "https://lrclib.net/api/get",
            params={"track_name": title, "artist_name": artist},
            timeout=timeout,
        )
        if resp.status_code == 200:
            data = resp.json()
            lyrics = data.get("plainLyrics") or data.get("syncedLyrics")
            if lyrics:
                return lyrics, False
            if data.get("instrumental"):
                return None, True
    except requests.RequestException:
        pass
    return None, False


def get_lyrics_musixmatch(title, artist, timeout=6):
    """
    Best-effort lyrics lookup via the Musixmatch API. Requires a free
    developer API key (https://developer.musixmatch.com) set as
    MUSIXMATCH_API_KEY in .env -- skipped entirely if that's not set.
    Musixmatch has one of the largest lyrics catalogs, especially for
    foreign-language/international music, so it's a useful second opinion
    when LRCLIB comes up empty. Its free tier only returns a partial
    (~30%) lyrics snippet rather than the full song, but that's still
    plenty of text for language detection. Returns (lyrics_text_or_None,
    is_instrumental) for a uniform provider interface -- Musixmatch has no
    instrumental flag, so is_instrumental is always False here.
    """
    if not MUSIXMATCH_API_KEY:
        return None, False
    try:
        resp = requests.get(
            "https://api.musixmatch.com/ws/1.1/matcher.lyrics.get",
            params={"q_track": title, "q_artist": artist, "apikey": MUSIXMATCH_API_KEY},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None, False
        body = resp.json().get("message", {}).get("body") or {}
        lyrics = (body.get("lyrics") or {}).get("lyrics_body")
        if not lyrics:
            return None, False
        # Strip Musixmatch's free-tier "not for commercial use" disclaimer
        # footer so it doesn't pollute the text handed to language detection.
        return lyrics.split("******* This Lyrics is NOT for Commercial use")[0].strip(), False
    except requests.RequestException:
        pass
    return None, False


def get_lyrics_ovh(title, artist, timeout=6):
    """
    Best-effort lyrics lookup via lyrics.ovh (free, keyless). Weakest
    non-English coverage of the providers tried, kept as a last resort.
    Returns (lyrics_text_or_None, is_instrumental) for a uniform provider
    interface -- lyrics.ovh has no instrumental flag, so is_instrumental
    is always False here.
    """
    try:
        url = f"https://api.lyrics.ovh/v1/{requests.utils.quote(artist)}/{requests.utils.quote(title)}"
        resp = requests.get(url, timeout=timeout)
        if resp.status_code == 200:
            data = resp.json()
            return data.get("lyrics"), False
    except requests.RequestException:
        pass
    return None, False


# Tried in order, per track, stopping at the first non-empty result. LRCLIB
# and Musixmatch go first because they have meaningfully better foreign-
# language coverage than lyrics.ovh -- see the module docstring.
LYRICS_PROVIDERS = [
    ("lrclib", get_lyrics_lrclib),
    ("musixmatch", get_lyrics_musixmatch),
    ("lyrics.ovh", get_lyrics_ovh),
]


def get_lyrics(title, artist, timeout=6):
    """
    Looks up lyrics across LYRICS_PROVIDERS in order.
    Returns (lyrics_text, provider_name, is_instrumental):
      - lyrics found: (text, provider_name, False)
      - confirmed instrumental (no provider found lyrics, but LRCLIB
        flagged the track instrumental=true): (None, None, True)
      - genuinely unknown (no provider found lyrics, no instrumental
        signal either -- could be a coverage gap or an untagged
        instrumental): (None, None, False)
    """
    confirmed_instrumental = False
    for name, provider in LYRICS_PROVIDERS:
        lyrics, instrumental = provider(title, artist, timeout=timeout)
        if lyrics:
            return lyrics, name, False
        if instrumental:
            confirmed_instrumental = True
    return None, None, confirmed_instrumental


# Scripts that belong to exactly one language in our supported set. When
# lyrics contain enough characters from one of these, we trust that
# directly instead of running langdetect -- which can get thrown off by
# mixed-language noise some lyrics sources bundle in (e.g. Chinese/
# Vietnamese translation credit lines mixed into Japanese lyrics).
# Hiragana/Katakana get a much lower threshold than Devanagari/Hangul: kana
# is exclusive to Japanese (Chinese never uses it), so even a couple of
# characters is a reliable signal, and real sung Japanese almost always has
# *some* kana from grammatical particles/verb endings even in kanji-dense
# lyrics -- so a low threshold here also reduces how often we fall through
# to the Kanji-only ambiguity below.
SCRIPT_LANGUAGE_RANGES = [
    ("hi", re.compile(r"[ऀ-ॿ]"), 5),                    # Devanagari
    ("ko", re.compile(r"[가-힣ᄀ-ᇿ㄰-㆏]"), 5),  # Hangul
    ("ja", re.compile(r"[぀-ゟ゠-ヿ]"), 2),        # Hiragana/Katakana
]

# Kokuji: kanji coined in Japan that were never adopted into Chinese. Kanji
# in general are shared between Japanese and Chinese and give no signal on
# their own, but these are Japan-exclusive, so they're a reliable (if rare)
# Japanese signal even in the small minority of lyrics with literally zero
# kana (e.g. a title-only hook, or a Musixmatch snippet that gets cut off
# before any kana appears).
JAPANESE_ONLY_KANJI = set("働込匂枠峠畑辻凪雫榊躾颪籾杢梺")

# CJK Unified Ideographs -- used to sanity-check langdetect's guess on Han
# text. langdetect's n-gram model can misfire outright on Han-heavy text
# (observed: real Traditional Chinese song lyrics with zero Hangul
# characters confidently mis-tagged "ko"), since nothing in its features
# actually requires Hangul to be present for a Korean guess. Once kana/
# Hangul/kokuji have already been ruled out (by _detect_by_script above),
# a Han-heavy text can only plausibly be Chinese, so we override langdetect
# rather than trust an unsupported guess.
HAN_PATTERN = re.compile(r"[一-鿿㐀-䶿]")

# Common function words in romanized Hindi/Urdu lyrics (Bollywood lyrics are
# very often transliterated into Latin script rather than Devanagari).
# langdetect works from Latin-script character/word statistics and tends to
# mistake this for Indonesian/Malay/Tagalog/Swahili, so we use this word
# list as a tie-breaker override for those specific langdetect outputs.
ROMANIZED_HINDI_MARKERS = {
    "hai", "hain", "hoon", "tum", "tumhe", "tumhara", "tumhari", "mujhe",
    "mujhko", "nahi", "nahin", "kya", "tera", "teri", "tere", "mera",
    "meri", "mere", "dil", "pyar", "pyaar", "hum", "humein", "kahan",
    "kaise", "kyun", "kyu", "sakta", "sakte", "sakti", "raha", "rahi",
    "rahe", "karna", "karo", "accha", "achha", "bahut", "zindagi", "ishq",
    "mohabbat", "yaar", "jaan", "chahiye", "chahta", "chahti", "aaj",
    "yeh", "woh", "iska", "uska", "dilon", "wajood",
}
HINDI_CONFUSABLE_CODES = {"id", "tl", "so", "sw"}

# Common words/particles in romanized Japanese (romaji) lyrics -- some
# lyrics sources (LRCLIB included) provide J-pop lyrics transliterated to
# Latin script rather than kana/kanji, which the script-based check above
# can't catch since there's no kana present at all. langdetect has no
# concept of "romaji" (it isn't one of its 55 languages) and tends to
# mistake it for Somali/Swahili/Indonesian/Tagalog -- observed: a real
# Fujii Kaze track ("Shinunoga E-Wa") scored so:0.86 on lyrics that were
# straightforward romaji ("watashi", "anata", "shinu no ga ii wa", etc.).
ROMANIZED_JAPANESE_MARKERS = {
    "watashi", "anata", "kimi", "boku", "ore", "kanojo", "kare",
    "arigatou", "sayonara", "konnichiwa", "ohayou",
    "desu", "deshita", "masu", "mashita", "shimasu",
    "suru", "shita", "shinu", "kirai", "suki", "daisuki",
    "koto", "kore", "sore", "kono", "sono", "ano", "dare", "doko",
    "itsu", "naze", "dou", "nande",
    "nai", "iru", "aru", "hontou", "zutto", "itsumo",
    "kimochi", "kokoro", "yume", "namida", "egao", "kirei",
    "yori", "kara", "made", "dake", "demo", "kedo", "kawaru", "kureru",
}
JAPANESE_CONFUSABLE_CODES = {"so", "sw", "id", "tl"}

# Minimum probability gap langdetect's top candidate must have over the
# runner-up to be trusted. Genuinely mixed-language lyrics (Afrobeats
# English/Pidgin, reggaeton Spanish/English, etc.) still usually have a
# clear leader -- e.g. a real Burna Boy track scored en:0.57 vs so:0.29, a
# healthy margin despite a modest top score. A near-tie between top
# candidates, on the other hand, is what garbage/mismatched lyrics text
# looks like (observed: a bad crowdsourced LRCLIB entry scored id:0.43 vs
# ro:0.43 -- statistical noise, not a real signal), so those are treated as
# undetectable rather than picking an arbitrary "winner".
LANGDETECT_MIN_MARGIN = 0.15


def _detect_by_script(text):
    for lang_code, pattern, threshold in SCRIPT_LANGUAGE_RANGES:
        if len(pattern.findall(text)) >= threshold:
            return lang_code
    if any(ch in JAPANESE_ONLY_KANJI for ch in text):
        return "ja"
    return None


def _looks_like_romanized_hindi(text):
    words = re.findall(r"[a-zA-Z']+", text.lower())
    hits = sum(1 for w in words if w in ROMANIZED_HINDI_MARKERS)
    return hits >= 3


def _looks_like_romanized_japanese(text):
    words = re.findall(r"[a-zA-Z']+", text.lower())
    hits = sum(1 for w in words if w in ROMANIZED_JAPANESE_MARKERS)
    return hits >= 3


def _has_enough_lexical_variety(text):
    """
    Guards against lyrics sources whose only transcribed content is
    ad-lib/vocalization repetition (e.g. "Ooh" repeated dozens of times,
    with no LRCLIB instrumental flag set to catch it via that route
    either) -- langdetect can be extremely confident on this kind of text
    despite there being zero real language signal (observed: a real Glass
    Beams track scored 99.9997% "Dutch" on 53 repetitions of the single
    word "ooh"). Only guards the Latin-script langdetect path below;
    script-based detection (kana/Hangul/Devanagari) isn't affected by
    this, since those scripts are a real signal regardless of repetition.
    Short snippets are let through untouched -- there just isn't enough
    text yet to tell "vocalization loop" apart from "legitimately short".
    """
    words = re.findall(r"[a-zA-Z']+", text.lower())
    if len(words) < 15:
        return True
    return len(set(words)) >= 4


def _detect_langdetect(text):
    """Returns langdetect's top language code, or None if it's an unreliable near-tie."""
    try:
        candidates = detect_langs(text)
    except Exception:
        return None
    if not candidates:
        return None
    top = candidates[0]
    if len(candidates) > 1 and (top.prob - candidates[1].prob) < LANGDETECT_MIN_MARGIN:
        return None
    return top.lang


def detect_language(lyrics_text):
    """Returns an ISO 639-1-ish code, or None if detection fails."""
    if not lyrics_text or len(lyrics_text.strip()) < 20:
        return None

    # Strip lyrics.ovh/LRCLIB formatting artifacts before detecting
    cleaned = lyrics_text.replace("\r\n", " ").replace("\n", " ").strip()

    script_lang = _detect_by_script(cleaned)
    if script_lang:
        return script_lang

    if not _has_enough_lexical_variety(cleaned):
        return None

    lang_code = _detect_langdetect(cleaned)
    if lang_code is None:
        return None

    if lang_code in HINDI_CONFUSABLE_CODES and _looks_like_romanized_hindi(cleaned):
        return "hi"

    if lang_code in JAPANESE_CONFUSABLE_CODES and _looks_like_romanized_japanese(cleaned):
        return "ja"

    if lang_code not in ("zh-cn", "zh-tw") and len(HAN_PATTERN.findall(cleaned)) >= 10:
        return "zh-cn"

    return lang_code


def build_groups(sp, tracks, verbose=True):
    """
    For each track: look up genre + detect language + (for African genres)
    country.
    Returns:
        groups: {(language_name, country_or_None): [track, ...]}
            country is only ever set for artists whose genre tags matched
            GENRE_COUNTRY_MAP / GENERIC_AFRO_GENRE_KEYWORDS (see
            classify_country()) -- everything else groups exactly by
            language, with country=None.

            NOTE: genre is deliberately NOT part of the grouping right now.
            Spotify's per-artist genre tags are unreliable enough in
            practice (many artists come back with an empty genres list --
            observed even on well-known artists, likely tied to Spotify's
            Nov 2024 API changes restricting genre data) that grouping by
            genre mostly just produced an "Unclassified" catch-all bucket.
            Re-add it once genre data proves reliable enough to be worth
            a dimension of its own.
        skipped: [track, ...]  (lyrics not found anywhere, and no signal
            that the track is instrumental either -- a genuine coverage
            gap. Not dropped: main() puts these into their own "No Lyrics
            Found" playlist so they're still visible/actionable)
        instrumental: [track, ...]  (either LRCLIB explicitly flagged the
            track instrumental=true, or lyrics text was found but turned
            out to be ad-lib/vocalization repetition with no real language
            content -- see _has_enough_lexical_variety(). Both cases mean
            "no real language to group by", distinct from `skipped`'s
            "couldn't find out either way". Goes into its own
            "Instrumental" playlist.)
        provider_counts: {provider_name: count}  (which provider supplied
            the lyrics that led to a successful detection -- lets you see
            how much LRCLIB/Musixmatch are actually helping vs. lyrics.ovh)
    """
    artist_ids = [t["artist_id"] for t in tracks if t["artist_id"]]
    genre_map = get_artist_genres(sp, artist_ids)

    groups = defaultdict(list)
    skipped = []
    instrumental = []
    provider_counts = defaultdict(int)

    for idx, t in enumerate(tracks, 1):
        if verbose:
            print(f"[{idx}/{len(tracks)}] {t['artist_name']} - {t['name']} ...", end=" ")

        lyrics, provider, is_instrumental = get_lyrics(t["name"], t["artist_name"])
        lang_code = detect_language(lyrics)

        if not lang_code:
            # Lyrics text that exists but is just ad-lib/vocalization
            # repetition (e.g. "Ooh" x53, with no LRCLIB instrumental flag
            # set) is effectively the same situation as a confirmed
            # instrumental -- there's no real language content to group
            # by, whichever way LRCLIB happened to tag it.
            if not is_instrumental and lyrics and not _has_enough_lexical_variety(lyrics):
                is_instrumental = True

            if is_instrumental:
                instrumental.append(t)
                if verbose:
                    print("instrumental (confirmed / no real lyrics content)")
            else:
                skipped.append(t)
                if verbose:
                    print("skipped (no lyrics found / detection failed)")
            time.sleep(0.3)
            continue

        lang_name = LANGUAGE_NAMES.get(lang_code, lang_code)
        genres = genre_map.get(t["artist_id"], [])
        country = classify_country(genres)

        groups[(lang_name, country)].append(t)
        provider_counts[provider] += 1
        if verbose:
            suffix = f" [{country}]" if country else ""
            print(f"{lang_name}{suffix} (via {provider})")

        time.sleep(0.3)  # be polite to the free lyrics APIs

    return groups, skipped, instrumental, provider_counts


PLAYLIST_DESCRIPTION = "Auto-generated by Spotify Language Playlist Builder"


def _list_own_playlists_by_name(sp, user_id):
    """
    {playlist_name: [playlist_id, ...]} for every playlist owned by the
    current user. Multiple IDs per name are possible (the user could have
    their own unrelated playlist with the same name as one we'd create) --
    _find_own_playlist below disambiguates those via the description
    marker.
    """
    by_name = defaultdict(list)
    results = sp.current_user_playlists(limit=50)
    while results:
        for p in results["items"]:
            if p.get("owner", {}).get("id") == user_id:
                by_name[p["name"]].append(p["id"])
        results = sp.next(results) if results["next"] else None
    return by_name


def _find_own_playlist(sp, own_playlists_by_name, playlist_name):
    """
    Returns the ID of the playlist THIS SCRIPT previously created with
    this exact name, or None if there isn't one (either no playlist with
    that name exists, or one exists but isn't ours -- e.g. the user's own
    "Spanish" playlist that has nothing to do with this tool).

    Identification is via description, not just name: Spotify's playlist-
    list endpoint doesn't reliably return `description` (only populated
    for "modified, verified playlists" per Spotify's own docs), so for any
    name match we fetch that single playlist's description directly, which
    IS reliable, and only treat it as ours if it carries our marker.
    """
    for playlist_id in own_playlists_by_name.get(playlist_name, []):
        detail = sp.playlist(playlist_id, fields="description")
        if detail.get("description") == PLAYLIST_DESCRIPTION:
            return playlist_id
    return None


def _get_playlist_track_uris(sp, playlist_id):
    uris = set()
    results = sp.playlist_items(playlist_id, fields="items.track.uri,next")
    while results:
        for item in results["items"]:
            track = item.get("track")
            if track and track.get("uri"):
                uris.add(track["uri"])
        results = sp.next(results) if results["next"] else None
    return uris


def _upsert_playlist(sp, user_id, playlist_name, group_tracks, dry_run, existing_playlist_id):
    """
    Creates the playlist if we haven't before, or adds only the tracks
    it's missing if we have -- so re-running the script (e.g. after adding
    new Liked Songs) doesn't create duplicate playlists, and doesn't
    re-add tracks that are already there.

    Also dedupes group_tracks by URI up front. get_source_tracks() already
    dedupes its output, but this is the actual write boundary, so it's the
    right place to guarantee "never add the same song twice to a playlist"
    holds regardless of what the caller passes in.
    """
    seen_uris = set()
    deduped_tracks = []
    for t in group_tracks:
        if t["uri"] in seen_uris:
            continue
        seen_uris.add(t["uri"])
        deduped_tracks.append(t)
    group_tracks = deduped_tracks

    if existing_playlist_id:
        existing_uris = _get_playlist_track_uris(sp, existing_playlist_id)
        new_tracks = [t for t in group_tracks if t["uri"] not in existing_uris]
        already_present = len(group_tracks) - len(new_tracks)

        action = "[DRY RUN] Would update" if dry_run else "Updating"
        suffix = f" ({already_present} already in playlist)" if already_present else ""
        print(f"\n{action} existing playlist '{playlist_name}': "
              f"adding {len(new_tracks)} new track(s){suffix}")
        for t in new_tracks:
            print(f"   + {t['artist_name']} - {t['name']}")

        if dry_run or not new_tracks:
            return

        uris = [t["uri"] for t in new_tracks]
        for i in range(0, len(uris), 100):
            sp.playlist_add_items(existing_playlist_id, uris[i:i + 100])
        return

    print(f"\n{'[DRY RUN] Would create' if dry_run else 'Creating'}: "
          f"'{playlist_name}' ({len(group_tracks)} tracks)")
    for t in group_tracks:
        print(f"   - {t['artist_name']} - {t['name']}")

    if dry_run:
        return

    playlist = sp.user_playlist_create(
        user_id, playlist_name, public=False, description=PLAYLIST_DESCRIPTION,
    )
    uris = [t["uri"] for t in group_tracks]
    for i in range(0, len(uris), 100):
        sp.playlist_add_items(playlist["id"], uris[i:i + 100])


def create_playlists(sp, groups, skipped=None, instrumental=None, dry_run=True, name_prefix=""):
    user_id = sp.current_user()["id"]
    own_playlists_by_name = _list_own_playlists_by_name(sp, user_id)

    def upsert(playlist_name, group_tracks):
        existing_id = _find_own_playlist(sp, own_playlists_by_name, playlist_name)
        _upsert_playlist(sp, user_id, playlist_name, group_tracks, dry_run, existing_id)

    for (lang_name, country), group_tracks in groups.items():
        playlist_name = f"{name_prefix}{lang_name}"
        if country:
            playlist_name += f" - {country}"
        upsert(playlist_name, group_tracks)

    if instrumental:
        upsert(f"{name_prefix}Instrumental", instrumental)

    if skipped:
        upsert(f"{name_prefix}No Lyrics Found", skipped)


def main():
    parser = argparse.ArgumentParser(description="Build Spotify playlists grouped by song language + genre.")
    parser.add_argument("--source", choices=["saved", "playlist"], default="saved",
                         help="Pull from your Liked Songs or a specific playlist.")
    parser.add_argument("--playlist-id", help="Playlist ID (required if --source playlist).")
    parser.add_argument("--limit", type=int, default=100, help="Max number of tracks to process.")
    parser.add_argument("--dry-run", action="store_true", help="Preview groups without creating playlists.")
    parser.add_argument("--name-prefix", default="", help="Optional prefix for created playlist names.")
    parser.add_argument("--lyrics-stats", action="store_true",
                         help="Print a breakdown of which lyrics provider (LRCLIB / Musixmatch / lyrics.ovh) "
                              "supplied the winning result for each successfully-detected track.")
    parser.add_argument("--skip-english", action="store_true",
                         help="Don't create a playlist for tracks detected as English. "
                              "English-language African-genre tracks (e.g. Afrobeats) are kept.")
    args = parser.parse_args()

    sp = authenticate()

    if not MUSIXMATCH_API_KEY:
        print("Note: MUSIXMATCH_API_KEY not set -- skipping Musixmatch, using LRCLIB + lyrics.ovh only. "
              "Set MUSIXMATCH_API_KEY in .env for an extra foreign-language lyrics source.\n")

    print(f"Fetching tracks (source={args.source}, limit={args.limit})...")
    tracks = get_source_tracks(sp, args.source, args.playlist_id, args.limit)
    print(f"Found {len(tracks)} tracks. Detecting language + genre (this calls lyrics APIs per track, so it's slow)...\n")

    groups, skipped, instrumental, provider_counts = build_groups(sp, tracks)

    if args.skip_english:
        # Keep English tracks that got an African country classification
        # (e.g. English/Pidgin Afrobeats) -- --skip-english is meant to
        # filter out generic English-language music, not African genres
        # that happen to be sung in English.
        def _is_skippable_english(key):
            lang_name, country = key
            return lang_name == "English" and country is None

        english_count = sum(len(v) for k, v in groups.items() if _is_skippable_english(k))
        groups = {k: v for k, v in groups.items() if not _is_skippable_english(k)}
        if english_count:
            print(f"--skip-english: excluding {english_count} English track(s) from playlist creation "
                  f"(African-genre English tracks are kept).")

    print(f"\n{'='*50}")
    print(f"Grouped into {len(groups)} language buckets.")
    print(f"{len(instrumental)} tracks are confirmed instrumental -- "
          f"going into their own 'Instrumental' playlist.")
    print(f"{len(skipped)} tracks had no lyrics found / failed detection -- "
          f"going into their own 'No Lyrics Found' playlist.")
    if args.lyrics_stats:
        print("Lyrics source breakdown:")
        for name, count in sorted(provider_counts.items(), key=lambda kv: -kv[1]):
            print(f"   {name}: {count}")
    print(f"{'='*50}")

    create_playlists(sp, groups, skipped=skipped, instrumental=instrumental,
                      dry_run=args.dry_run, name_prefix=args.name_prefix)

    if args.dry_run:
        print("\nThis was a dry run -- no playlists were created. Re-run without --dry-run to create them.")


if __name__ == "__main__":
    main()
