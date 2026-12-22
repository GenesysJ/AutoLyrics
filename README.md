# AutoLyrics

AutoLyrics est une application web auto-hébergée qui ajoute des paroles aux fichiers audio de ta bibliothèque musicale. Elle recherche les paroles dans plusieurs catalogues, vérifie que le morceau correspond bien, puis enregistre les paroles dans les métadonnées du fichier.

## Fonctionnalités

- Import de fichiers audio, de dossiers et d'archives ZIP ou TAR.
- Recherche de paroles avec [LRCLIB](https://lrclib.net/), [LyricsDB](https://github.com/kollold/lyricsdb) et [Lyrics.ovh](https://github.com/NTag/lyrics.ovh).
- Complétion des métadonnées manquantes avec [MusicBrainz](https://musicbrainz.org/).
- Comparaison du titre, de l'artiste, de l'album et de la durée pour limiter les mauvaises correspondances.
- Enregistrement et vérification des paroles dans les tags audio. En cas d'échec, le fichier original est restauré.
- Détection des doublons et conservation des fichiers pour lesquels aucune parole n'a été trouvée.
- Interface disponible en français et en anglais, avec un thème clair ou sombre.

## Installation avec Docker

Il faut avoir [Docker](https://docs.docker.com/get-docker/) et Docker Compose installés.

```bash
git clone https://github.com/GenesysJ/AutoLyrics.git
cd AutoLyrics
docker compose up --build
```

Ouvre ensuite [http://localhost:8000](http://localhost:8000) dans ton navigateur.

Pour arrêter l'application :

```bash
docker compose down
```

Les données sont conservées dans le volume Docker `autolyrics-data`. Pour supprimer également ce volume et toutes les données qu'il contient :

```bash
docker compose down -v
```

## Installation sans Docker

Il faut Python 3.12 ou une version plus récente.

```bash
git clone https://github.com/GenesysJ/AutoLyrics.git
cd AutoLyrics
python -m venv .venv
```

Active ensuite l'environnement virtuel :

```bash
# Linux / macOS
source .venv/bin/activate

# Windows PowerShell
.venv\\Scripts\\Activate.ps1
```

Installe et lance AutoLyrics :

```bash
python -m pip install -e .
python -m autolyrics
```

Ouvre [http://localhost:8000](http://localhost:8000).

## Formats pris en charge

AutoLyrics reconnaît notamment les formats MP3, WAV, AIFF, FLAC, M4A, MP4, OGG, Opus, WMA, ASF, APE, MPC, WavPack, OptimFROG, Speex et True Audio. L'écriture des paroles dépend des possibilités de métadonnées de chaque format.

Les archives ZIP et TAR sont prises en charge, y compris les variantes compressées `.tar.gz`, `.tgz`, `.tar.bz2`, `.tbz2`, `.tar.xz` et `.txz`. Les archives RAR et 7z ne sont pas extraites.

## Confidentialité

Les fichiers audio sont traités par l'instance AutoLyrics que tu héberges. Pour rechercher les paroles et les métadonnées, seuls les renseignements sur le morceau (titre, artiste, album, durée et ISRC lorsqu'il est disponible) sont envoyés aux services concernés ; le contenu audio n'est pas transmis à ces catalogues.

L'application ne possède pas de système de connexion. Par défaut, Docker la rend accessible uniquement depuis la machine locale. Ne l'expose pas directement sur Internet sans ajouter une protection adaptée.

## Licence

La licence déclarée dans le projet est **GPL-3.0-or-later** (voir `pyproject.toml`).
