#!/usr/bin/env python3
"""
Spotify Language Playlist Builder
----------------------------------
Reads tracks from your Spotify library (or a specific playlist), detects the
language of each song using its lyrics, looks up each artist's genres, and
creates new playlists in your account grouped by (language, genre), with an
extra country split for African genres (Afrobeats, Amapiano, etc.) -- see
COUNTRY GROUPING below.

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
  have lyrics available anywhere, and those tracks are skipped (reported
  at the end).
- Genre is attached to ARTISTS in Spotify's API, not individual tracks, so
  a track's "genre" here is inherited from its artist's genre tags. Artists
  often have many genre tags (e.g. "pop", "dance pop", "post-teen pop") --
  by default the script uses the first tag Spotify lists, which is usually
  the most prominent, but you can change GENRE_BUCKETS below to normalize
  this into broader categories.
- Language detection on short lyric snippets is not 100% accurate,
  especially for songs that mix languages (fairly common in e.g. reggaeton,
  K-pop, Afrobeats). Treat results as "best guess." Korean, Japanese, and
  Devanagari-script Hindi are detected directly from their scripts, which
  sidesteps most of langdetect's confusion on mixed-language lyrics text.
  Romanized Hindi/Bollywood lyrics (very common in Latin script rather than
  Devanagari) get a targeted correction too, since langdetect otherwise
  tends to mistake them for Indonesian/Malay -- see ROMANIZED_HINDI_MARKERS
  below. Han-script text (Chinese/Kanji-heavy Japanese) also gets a sanity
  check: langdetect can misfire on Han text with an implausible guess (e.g.
  it confidently mis-tagged real Traditional Chinese lyrics as Korean, with
  zero Hangul characters present) -- Han-heavy text is corrected to Chinese
  unless it's already been identified as Japanese via kana or a kokuji
  (Japan-only kanji) match. The one case that's still genuinely ambiguous:
  short Kanji-only Japanese text with no kokuji characters and not enough
  text to trip the Han-heavy override, which can still land as Chinese.

LYRICS PROVIDERS
-----------------
Providers are tried in this order, per track, stopping at the first hit:
  1. LRCLIB (https://lrclib.net) -- free, keyless, no signup. In practice
     it has noticeably better coverage than lyrics.ovh for non-English
     catalogs (K-pop, Latin, Afrobeats, etc.), so it's tried first.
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
from collections import defaultdict

import requests
from dotenv import load_dotenv

try:
    import spotipy
    from spotipy.exceptions import SpotifyException
    from spotipy.oauth2 import SpotifyOAuth
except ImportError:
    sys.exit("Missing dependency. Run: pip install -r requirements.txt")

try:
    from langdetect import detect, DetectorFactory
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
LANGUAGE_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German",
    "it": "Italian", "pt": "Portuguese", "ko": "Korean", "ja": "Japanese",
    "zh-cn": "Chinese", "zh-tw": "Chinese", "hi": "Hindi", "ar": "Arabic", "ru": "Russian",
    "tr": "Turkish", "sv": "Swedish", "nl": "Dutch", "pl": "Polish",
    "id": "Indonesian", "tl": "Tagalog", "th": "Thai", "vi": "Vietnamese",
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
    return tracks[:limit]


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
    non-English catalogs than lyrics.ovh. Returns lyrics text or None.
    """
    try:
        resp = requests.get(
            "https://lrclib.net/api/get",
            params={"track_name": title, "artist_name": artist},
            timeout=timeout,
        )
        if resp.status_code == 200:
            data = resp.json()
            return data.get("plainLyrics") or data.get("syncedLyrics")
    except requests.RequestException:
        pass
    return None


def get_lyrics_musixmatch(title, artist, timeout=6):
    """
    Best-effort lyrics lookup via the Musixmatch API. Requires a free
    developer API key (https://developer.musixmatch.com) set as
    MUSIXMATCH_API_KEY in .env -- skipped entirely if that's not set.
    Musixmatch has one of the largest lyrics catalogs, especially for
    foreign-language/international music, so it's a useful second opinion
    when LRCLIB comes up empty. Its free tier only returns a partial
    (~30%) lyrics snippet rather than the full song, but that's still
    plenty of text for language detection.
    """
    if not MUSIXMATCH_API_KEY:
        return None
    try:
        resp = requests.get(
            "https://api.musixmatch.com/ws/1.1/matcher.lyrics.get",
            params={"q_track": title, "q_artist": artist, "apikey": MUSIXMATCH_API_KEY},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        body = resp.json().get("message", {}).get("body") or {}
        lyrics = (body.get("lyrics") or {}).get("lyrics_body")
        if not lyrics:
            return None
        # Strip Musixmatch's free-tier "not for commercial use" disclaimer
        # footer so it doesn't pollute the text handed to language detection.
        return lyrics.split("******* This Lyrics is NOT for Commercial use")[0].strip()
    except requests.RequestException:
        pass
    return None


def get_lyrics_ovh(title, artist, timeout=6):
    """
    Best-effort lyrics lookup via lyrics.ovh (free, keyless). Weakest
    non-English coverage of the providers tried, kept as a last resort.
    """
    try:
        url = f"https://api.lyrics.ovh/v1/{requests.utils.quote(artist)}/{requests.utils.quote(title)}"
        resp = requests.get(url, timeout=timeout)
        if resp.status_code == 200:
            data = resp.json()
            return data.get("lyrics")
    except requests.RequestException:
        pass
    return None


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
    Returns (lyrics_text, provider_name), or (None, None) if every
    provider came up empty.
    """
    for name, provider in LYRICS_PROVIDERS:
        lyrics = provider(title, artist, timeout=timeout)
        if lyrics:
            return lyrics, name
    return None, None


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


def detect_language(lyrics_text):
    """Returns an ISO 639-1-ish code, or None if detection fails."""
    if not lyrics_text or len(lyrics_text.strip()) < 20:
        return None

    # Strip lyrics.ovh/LRCLIB formatting artifacts before detecting
    cleaned = lyrics_text.replace("\r\n", " ").replace("\n", " ").strip()

    script_lang = _detect_by_script(cleaned)
    if script_lang:
        return script_lang

    try:
        lang_code = detect(cleaned)
    except Exception:
        return None

    if lang_code in HINDI_CONFUSABLE_CODES and _looks_like_romanized_hindi(cleaned):
        return "hi"

    if lang_code not in ("zh-cn", "zh-tw") and len(HAN_PATTERN.findall(cleaned)) >= 10:
        return "zh-cn"

    return lang_code


def build_groups(sp, tracks, verbose=True):
    """
    For each track: look up genre + detect language + (for African genres)
    country.
    Returns:
        groups: {(language_name, genre, country_or_None): [track, ...]}
            country is only ever set for artists whose genre tags matched
            GENRE_COUNTRY_MAP / GENERIC_AFRO_GENRE_KEYWORDS (see
            classify_country()) -- everything else groups exactly as
            before, with country=None.
        skipped: [track, ...]  (no lyrics found / detection failed)
        provider_counts: {provider_name: count}  (which provider supplied
            the lyrics that led to a successful detection -- lets you see
            how much LRCLIB/Musixmatch are actually helping vs. lyrics.ovh)
    """
    artist_ids = [t["artist_id"] for t in tracks if t["artist_id"]]
    genre_map = get_artist_genres(sp, artist_ids)

    groups = defaultdict(list)
    skipped = []
    provider_counts = defaultdict(int)

    for idx, t in enumerate(tracks, 1):
        if verbose:
            print(f"[{idx}/{len(tracks)}] {t['artist_name']} - {t['name']} ...", end=" ")

        lyrics, provider = get_lyrics(t["name"], t["artist_name"])
        lang_code = detect_language(lyrics)

        if not lang_code:
            skipped.append(t)
            if verbose:
                print("skipped (no lyrics / detection failed)")
            time.sleep(0.3)
            continue

        lang_name = LANGUAGE_NAMES.get(lang_code, lang_code)
        genres = genre_map.get(t["artist_id"], [])
        genre = genres[0] if genres else "Unclassified"
        country = classify_country(genres)

        groups[(lang_name, genre, country)].append(t)
        provider_counts[provider] += 1
        if verbose:
            suffix = f" [{country}]" if country else ""
            print(f"{lang_name} / {genre}{suffix} (via {provider})")

        time.sleep(0.3)  # be polite to the free lyrics APIs

    return groups, skipped, provider_counts


def create_playlists(sp, groups, dry_run=True, name_prefix=""):
    user_id = sp.current_user()["id"]

    for (lang_name, genre, country), group_tracks in groups.items():
        playlist_name = f"{name_prefix}{lang_name} - {genre.title()}"
        if country:
            playlist_name += f" - {country}"
        print(f"\n{'[DRY RUN] Would create' if dry_run else 'Creating'}: "
              f"'{playlist_name}' ({len(group_tracks)} tracks)")
        for t in group_tracks:
            print(f"   - {t['artist_name']} - {t['name']}")

        if dry_run:
            continue

        playlist = sp.user_playlist_create(
            user_id, playlist_name, public=False,
            description="Auto-generated by language/genre playlist builder"
        )
        uris = [t["uri"] for t in group_tracks]
        for i in range(0, len(uris), 100):
            sp.playlist_add_items(playlist["id"], uris[i:i + 100])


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
    args = parser.parse_args()

    sp = authenticate()

    if not MUSIXMATCH_API_KEY:
        print("Note: MUSIXMATCH_API_KEY not set -- skipping Musixmatch, using LRCLIB + lyrics.ovh only. "
              "Set MUSIXMATCH_API_KEY in .env for an extra foreign-language lyrics source.\n")

    print(f"Fetching tracks (source={args.source}, limit={args.limit})...")
    tracks = get_source_tracks(sp, args.source, args.playlist_id, args.limit)
    print(f"Found {len(tracks)} tracks. Detecting language + genre (this calls lyrics APIs per track, so it's slow)...\n")

    groups, skipped, provider_counts = build_groups(sp, tracks)

    print(f"\n{'='*50}")
    print(f"Grouped into {len(groups)} (language, genre) buckets.")
    print(f"Skipped {len(skipped)} tracks (no lyrics found or detection failed).")
    if args.lyrics_stats:
        print("Lyrics source breakdown:")
        for name, count in sorted(provider_counts.items(), key=lambda kv: -kv[1]):
            print(f"   {name}: {count}")
    print(f"{'='*50}")

    create_playlists(sp, groups, dry_run=args.dry_run, name_prefix=args.name_prefix)

    if args.dry_run:
        print("\nThis was a dry run -- no playlists were created. Re-run without --dry-run to create them.")


if __name__ == "__main__":
    main()
