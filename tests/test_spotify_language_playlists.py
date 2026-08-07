import unittest

import requests
from spotipy.exceptions import SpotifyException

from spotify_language_playlists import get_artist_genres


class FakeSpotify:
    def __init__(self):
        self.calls = []

    def artists(self, artist_ids):
        self.calls.append(list(artist_ids))
        if len(artist_ids) > 25:
            raise requests.exceptions.HTTPError("403 Forbidden")
        return {
            "artists": [
                {"id": artist_id, "genres": ["rock"]}
                for artist_id in artist_ids
            ]
        }


class GetArtistGenresTests(unittest.TestCase):
    def test_retries_with_smaller_batches_when_spotify_rejects_a_request(self):
        sp = FakeSpotify()

        artist_ids = [f"artist-{i}" for i in range(30)]
        genres = get_artist_genres(sp, artist_ids)

        self.assertEqual(genres["artist-0"], ["rock"])
        self.assertEqual(len(genres), 30)
        self.assertGreaterEqual(len(sp.calls), 2)
        self.assertTrue(any(len(call) <= 25 for call in sp.calls))
        self.assertTrue(any(len(call) < 30 for call in sp.calls))

    def test_retries_with_smaller_batches_when_spotipy_returns_a_403_exception(self):
        class Spotipy403FakeSpotify(FakeSpotify):
            def artists(self, artist_ids):
                self.calls.append(list(artist_ids))
                if len(artist_ids) > 25:
                    raise SpotifyException(403, -1, "Forbidden")
                return {
                    "artists": [{"id": artist_id, "genres": ["rock"]} for artist_id in artist_ids]
                }

        sp = Spotipy403FakeSpotify()
        artist_ids = [f"artist-{i}" for i in range(30)]

        genres = get_artist_genres(sp, artist_ids)

        self.assertEqual(len(genres), 30)
        self.assertTrue(any(len(call) <= 25 for call in sp.calls))

    def test_returns_empty_genre_map_when_spotify_artist_lookup_always_fails(self):
        class AlwaysFailingSpotify:
            def artists(self, artist_ids):
                raise SpotifyException(403, -1, "Forbidden")

        genres = get_artist_genres(AlwaysFailingSpotify(), ["artist-1", "artist-2"])

        self.assertEqual(genres, {})


if __name__ == "__main__":
    unittest.main()
