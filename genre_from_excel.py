#!/usr/bin/env python3
"""Enrich an Excel file with genre/subgenre data from Spotify.

Input Excel must contain at least these columns:
- cancion
- artista

The script creates a new Excel with extra columns:
- genero_principal
- subgeneros
- spotify_artist_id
- spotify_artist_nombre
- coincidencia_confianza
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import requests

SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_SEARCH_URL = "https://api.spotify.com/v1/search"


@dataclass
class SpotifyArtistGenre:
    artist_id: str
    artist_name: str
    genres: list[str]
    confidence: str


class SpotifyGenreClient:
    def __init__(self, client_id: str, client_secret: str, timeout: int = 25):
        self.client_id = client_id
        self.client_secret = client_secret
        self.timeout = timeout
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._artist_cache: dict[str, SpotifyArtistGenre | None] = {}

    def _get_token(self) -> str:
        now = time.time()
        if self._token and now < self._token_expires_at - 30:
            return self._token

        raw = f"{self.client_id}:{self.client_secret}".encode("utf-8")
        encoded = base64.b64encode(raw).decode("utf-8")

        response = requests.post(
            SPOTIFY_TOKEN_URL,
            data={"grant_type": "client_credentials"},
            headers={"Authorization": f"Basic {encoded}"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()

        self._token = payload["access_token"]
        self._token_expires_at = now + int(payload.get("expires_in", 3600))
        return self._token

    def _request(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        token = self._get_token()
        response = requests.get(
            url,
            params=params,
            headers={"Authorization": f"Bearer {token}"},
            timeout=self.timeout,
        )

        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", "2"))
            time.sleep(retry_after)
            token = self._get_token()
            response = requests.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=self.timeout,
            )

        response.raise_for_status()
        return response.json()

    @staticmethod
    def _primary_genre(genres: list[str]) -> str | None:
        if not genres:
            return None
        return genres[0]

    def find_artist_genres(self, song: str, artist: str) -> SpotifyArtistGenre | None:
        key = f"{song.strip().lower()}::{artist.strip().lower()}"
        if key in self._artist_cache:
            return self._artist_cache[key]

        # First: search by track + artist for best precision.
        query = f'track:"{song}" artist:"{artist}"'
        payload = self._request(
            SPOTIFY_SEARCH_URL,
            {"q": query, "type": "track", "limit": 5},
        )
        items = payload.get("tracks", {}).get("items", [])

        if items:
            for track in items:
                artists = track.get("artists", [])
                if not artists:
                    continue
                main_artist = artists[0]
                genres = self._fetch_artist_genres(main_artist.get("id"))
                if genres is not None:
                    result = SpotifyArtistGenre(
                        artist_id=main_artist.get("id", ""),
                        artist_name=main_artist.get("name", ""),
                        genres=genres,
                        confidence="alta",
                    )
                    self._artist_cache[key] = result
                    return result

        # Fallback: search by artist only.
        artist_payload = self._request(
            SPOTIFY_SEARCH_URL,
            {"q": f'artist:"{artist}"', "type": "artist", "limit": 3},
        )
        artist_items = artist_payload.get("artists", {}).get("items", [])
        if artist_items:
            candidate = artist_items[0]
            genres = candidate.get("genres", [])
            result = SpotifyArtistGenre(
                artist_id=candidate.get("id", ""),
                artist_name=candidate.get("name", artist),
                genres=genres,
                confidence="media",
            )
            self._artist_cache[key] = result
            return result

        self._artist_cache[key] = None
        return None

    def _fetch_artist_genres(self, artist_id: str | None) -> list[str] | None:
        if not artist_id:
            return None
        payload = self._request(
            SPOTIFY_SEARCH_URL,
            {"q": f"id:{artist_id}", "type": "artist", "limit": 1},
        )
        items = payload.get("artists", {}).get("items", [])
        if not items:
            return None
        return items[0].get("genres", [])


def validate_columns(df: pd.DataFrame, song_col: str, artist_col: str) -> None:
    missing = [col for col in [song_col, artist_col] if col not in df.columns]
    if missing:
        raise ValueError(
            f"Faltan columnas requeridas en el Excel: {missing}. "
            f"Columnas disponibles: {list(df.columns)}"
        )


def enrich_dataframe(
    df: pd.DataFrame,
    client: SpotifyGenreClient,
    song_col: str,
    artist_col: str,
    sleep_seconds: float,
) -> pd.DataFrame:
    primary_genres: list[str | None] = []
    subgenres: list[str | None] = []
    artist_ids: list[str | None] = []
    artist_names: list[str | None] = []
    confidence_levels: list[str | None] = []

    total = len(df)
    for idx, row in df.iterrows():
        song = str(row.get(song_col, "")).strip()
        artist = str(row.get(artist_col, "")).strip()

        if not song or not artist:
            primary_genres.append(None)
            subgenres.append(None)
            artist_ids.append(None)
            artist_names.append(None)
            confidence_levels.append("sin_datos")
            continue

        try:
            match = client.find_artist_genres(song=song, artist=artist)
        except requests.RequestException as exc:
            print(
                f"[WARN] Error en fila {idx + 1} ({song} - {artist}): {exc}",
                file=sys.stderr,
            )
            match = None

        if match:
            primary_genres.append(client._primary_genre(match.genres))
            subgenres.append(", ".join(match.genres) if match.genres else None)
            artist_ids.append(match.artist_id)
            artist_names.append(match.artist_name)
            confidence_levels.append(match.confidence)
        else:
            primary_genres.append(None)
            subgenres.append(None)
            artist_ids.append(None)
            artist_names.append(None)
            confidence_levels.append("sin_coincidencia")

        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

        if (idx + 1) % 20 == 0 or idx + 1 == total:
            print(f"Procesadas {idx + 1}/{total} filas...")

    out = df.copy()
    out["genero_principal"] = primary_genres
    out["subgeneros"] = subgenres
    out["spotify_artist_id"] = artist_ids
    out["spotify_artist_nombre"] = artist_names
    out["coincidencia_confianza"] = confidence_levels
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Añade genero/subgenero a un Excel con canciones y artistas usando Spotify API."
    )
    parser.add_argument("input_excel", type=Path, help="Ruta del archivo Excel de entrada")
    parser.add_argument("output_excel", type=Path, help="Ruta del archivo Excel de salida")
    parser.add_argument(
        "--song-column",
        default="cancion",
        help="Nombre de la columna con el nombre de la canción (default: cancion)",
    )
    parser.add_argument(
        "--artist-column",
        default="artista",
        help="Nombre de la columna con el artista (default: artista)",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.1,
        help="Pausa entre requests en segundos para evitar rate limits (default: 0.1)",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    client_id = os.getenv("SPOTIFY_CLIENT_ID")
    client_secret = os.getenv("SPOTIFY_CLIENT_SECRET")

    if not client_id or not client_secret:
        print(
            "Error: Debes exportar SPOTIFY_CLIENT_ID y SPOTIFY_CLIENT_SECRET.",
            file=sys.stderr,
        )
        return 1

    if not args.input_excel.exists():
        print(f"Error: no existe el archivo {args.input_excel}", file=sys.stderr)
        return 1

    df = pd.read_excel(args.input_excel)
    validate_columns(df, args.song_column, args.artist_column)

    client = SpotifyGenreClient(client_id=client_id, client_secret=client_secret)
    enriched = enrich_dataframe(
        df=df,
        client=client,
        song_col=args.song_column,
        artist_col=args.artist_column,
        sleep_seconds=args.sleep,
    )

    args.output_excel.parent.mkdir(parents=True, exist_ok=True)
    enriched.to_excel(args.output_excel, index=False)
    print(f"Archivo generado: {args.output_excel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
