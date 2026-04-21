# Spotify géneros desde Excel

Script en Python para leer un Excel con canciones + artistas y crear otro Excel con columnas de género/subgénero usando la API de Spotify.

## Requisitos

1. Python 3.10+
2. Credenciales de Spotify (Client Credentials flow)
   - `SPOTIFY_CLIENT_ID`
   - `SPOTIFY_CLIENT_SECRET`

Instalación:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Formato del Excel de entrada

Por defecto espera columnas:

- `cancion`
- `artista`

Puedes cambiar los nombres con flags CLI.

## Uso

```bash
export SPOTIFY_CLIENT_ID="tu_client_id"
export SPOTIFY_CLIENT_SECRET="tu_client_secret"

python genre_from_excel.py canciones.xlsx canciones_con_genero.xlsx
```

Si las columnas tienen otros nombres:

```bash
python genre_from_excel.py in.xlsx out.xlsx --song-column "song_name" --artist-column "artist_name"
```

## Columnas añadidas al Excel de salida

- `genero_principal`
- `subgeneros`
- `spotify_artist_id`
- `spotify_artist_nombre`
- `coincidencia_confianza` (`alta`, `media`, `sin_coincidencia`, `sin_datos`)

## Notas

- El género se toma de los géneros del artista devueltos por Spotify.
- Para canciones colaborativas, se prioriza el primer artista del track devuelto por la búsqueda.
- Si Spotify no encuentra coincidencia, se deja vacío el género.
