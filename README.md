# AutoLyrics

AutoLyrics est une application web auto-hébergée qui recherche et ajoute des paroles à une bibliothèque musicale. Elle compare les informations des morceaux avec plusieurs catalogues, vérifie les correspondances, écrit les paroles dans les métadonnées audio et contrôle le résultat.

[![CI](https://github.com/GenesysJ/AutoLyrics/actions/workflows/ci.yml/badge.svg)](https://github.com/GenesysJ/AutoLyrics/actions/workflows/ci.yml)

## Fonctionnalités

- Import de fichiers audio, de dossiers et d'archives ZIP ou TAR.
- Recherche auprès de **LRCLIB**, **LyricsDB** et **Lyrics.ovh**.
- Complétion des métadonnées manquantes avec **MusicBrainz**.
- Comparaison du titre, de l'artiste, de l'album et de la durée pour limiter les mauvaises correspondances.
- Prise en charge des paroles synchronisées lorsque le format audio le permet.
- Vérification des tags après chaque écriture et restauration du fichier en cas d'échec.
- Détection des doublons, conservation des fichiers sans résultat et téléchargement d'une archive complète.
- Historique des traitements conservé dans SQLite, même après un redémarrage.
- Interface en français et en anglais, avec thèmes clair et sombre.
- Authentification HTTP Basic activable pour une installation sur le réseau.

## Installation rapide avec Docker

Prérequis : Docker et Docker Compose.

```bash
git clone https://github.com/GenesysJ/AutoLyrics.git
cd AutoLyrics
cp .env.example .env
docker compose up -d --build
```

Ouvre [http://localhost:8000](http://localhost:8000).

Pour consulter les logs :

```bash
docker compose logs -f autolyrics
```

Pour arrêter le service :

```bash
docker compose down
```

Les données sont stockées dans le volume Docker `autolyrics-data` par défaut. Ne supprime pas ce volume lors d'une simple mise à jour.

## Installation sur un NAS

AutoLyrics fonctionne dans un conteneur Docker et peut utiliser un dossier persistant du NAS.

1. Copie `.env.example` vers `.env`.
2. Choisis un dossier permanent pour les données, par exemple `/volume1/docker/autolyrics` sur Synology ou `/srv/docker/autolyrics` sur un système Linux.
3. Dans `.env`, indique ce chemin avec `AUTOLYRICS_DATA_PATH`.
4. Le conteneur tourne sans privilèges avec l'UID/GID **10001**. Pour un dossier monté depuis le NAS, donne-lui les droits d'écriture pour cet utilisateur (ou adapte les permissions depuis l'interface du NAS).
5. Configure un identifiant et un mot de passe avant de rendre l'interface accessible depuis le réseau.

Exemple de configuration :

```dotenv
AUTOLYRICS_BIND_ADDRESS=127.0.0.1
AUTOLYRICS_PORT=8000
AUTOLYRICS_DATA_PATH=/volume1/docker/autolyrics
AUTOLYRICS_USERNAME=mon-utilisateur
AUTOLYRICS_PASSWORD=un-mot-de-passe-long-et-unique
```

Le mot de passe doit contenir au moins 12 caractères. L'adresse `127.0.0.1` limite l'accès à la machine hôte : c'est le réglage recommandé avec un reverse proxy. Pour un accès direct depuis le réseau local, utilise `0.0.0.0` et garde l'authentification activée. Pour un accès depuis Internet, passe par un reverse proxy configuré en HTTPS ; n'expose pas directement le port de l'application.

L'application conserve les rapports et les archives pendant **30 jours**, avec un maximum de **100 traitements** par défaut. Ces limites sont réglables avec `JOB_RETENTION_DAYS` et `MAX_STORED_JOBS`. Les traitements en cours au moment d'un redémarrage sont marqués comme interrompus ; leurs fichiers restent dans l'archive de travail et peuvent être renvoyés pour relancer le traitement.

### Sauvegarde et mise à jour

Arrête le conteneur avant de sauvegarder le dossier de données afin de conserver une copie cohérente des bases SQLite :

```bash
docker compose down
```

Sauvegarde ensuite le dossier défini par `AUTOLYRICS_DATA_PATH`, puis redémarre avec :

```bash
docker compose up -d --build
```

Ne lance pas plusieurs instances AutoLyrics sur le même dossier de données.

## Formats pris en charge

AutoLyrics reconnaît notamment MP3, WAV, AIFF, FLAC, M4A, MP4, OGG, Opus, WMA, ASF, APE, MPC, WavPack, OptimFROG, Speex et True Audio. La possibilité d'enregistrer des paroles synchronisées dépend du format et de ses métadonnées.

Les archives ZIP et TAR sont prises en charge, y compris `.tar.gz`, `.tgz`, `.tar.bz2`, `.tbz2`, `.tar.xz` et `.txz`. Les archives RAR et 7z ne sont pas extraites.

## Confidentialité

Les fichiers audio sont traités par ton instance AutoLyrics et ne sont pas transmis aux catalogues externes. Pour rechercher les paroles et compléter les tags, l'application envoie uniquement les informations du morceau nécessaires à la recherche : titre, artiste, album, durée et ISRC lorsqu'il est disponible.

AutoLyrics ne possède pas de compte utilisateur. L'authentification HTTP Basic est facultative et peut être activée avec `AUTOLYRICS_USERNAME` et `AUTOLYRICS_PASSWORD`.

## Développement

Python 3.12 ou une version plus récente est nécessaire.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"

ruff check .
ruff format --check .
mypy autolyrics
pytest --cov=autolyrics --cov-report=term-missing
node --check autolyrics/web/static/app.js
```

Sous Windows PowerShell, active l'environnement avec `.venv\\Scripts\\Activate.ps1`.

La CI exécute automatiquement les contrôles de qualité et les tests sous Python 3.12 et 3.13, puis vérifie la construction de l'image Docker.
