# AutoLyrics

AutoLyrics est une application web auto-hébergée qui recherche des paroles, les vérifie puis les ajoute aux métadonnées des fichiers audio. Elle est conçue pour tourner dans Docker, notamment sur un NAS.

[![CI](https://github.com/GenesysJ/AutoLyrics/actions/workflows/ci.yml/badge.svg)](https://github.com/GenesysJ/AutoLyrics/actions/workflows/ci.yml)

## Fonctionnalités

- Comptes personnels avec mots de passe hachés en **Argon2id**.
- Plusieurs utilisateurs peuvent utiliser l'application en même temps.
- Historique et progression conservés après une déconnexion ou un redémarrage.
- Fichiers et traitements isolés par compte.
- Recherche de paroles auprès de LRCLIB, LyricsDB et Lyrics.ovh.
- Complétion des métadonnées avec MusicBrainz.
- Vérification des correspondances et des tags après chaque écriture.
- Restauration du fichier en cas d'échec d'écriture.
- Import de fichiers audio, dossiers et archives ZIP ou TAR.
- Téléchargement d'un ZIP contenant tous les fichiers envoyés.
- Suppression automatique des données de traitement après **10 jours**.
- Interface en français et en anglais, avec thèmes clair et sombre.

## Démarrage avec Docker

Prérequis : Docker et Docker Compose.

```bash
git clone https://github.com/GenesysJ/AutoLyrics.git
cd AutoLyrics
cp .env.example .env
docker compose up -d --build
```

Ouvre ensuite [http://localhost:8000](http://localhost:8000) depuis la machine qui héberge AutoLyrics. Crée ton compte depuis la page de connexion.

## Image Docker publiée (GHCR)

Les images sont publiées sur [GitHub Container Registry](https://github.com/GenesysJ/AutoLyrics/pkgs/container/autolyrics). Après avoir configuré ton fichier `.env`, tu peux utiliser l'image publiée au lieu de reconstruire localement :

```bash
docker compose pull
docker compose up -d --no-build
```

Pour épingler une version précise, définis `AUTOLYRICS_IMAGE_TAG=1.2.3` dans `.env`. Les instructions de publication sont dans [RELEASING.md](RELEASING.md).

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
2. Crée un dossier persistant, par exemple `/volume1/docker/autolyrics` sur Synology ou `/srv/docker/autolyrics` sur Linux.
3. Renseigne ce chemin dans `AUTOLYRICS_DATA_PATH`.
4. Le conteneur fonctionne sans privilèges avec l'UID/GID **10001**. Le dossier doit donc être accessible en lecture et écriture par cet utilisateur. Sur un NAS Linux, tu peux par exemple créer le dossier puis lui attribuer cet UID/GID depuis l'interface d'administration ou le terminal.
5. Démarre le conteneur avec `docker compose up -d --build`.

Exemple de configuration NAS :

```dotenv
AUTOLYRICS_BIND_ADDRESS=127.0.0.1
AUTOLYRICS_PORT=8000
AUTOLYRICS_DATA_PATH=/volume1/docker/autolyrics
COOKIE_SECURE=true
ALLOW_REGISTRATION=true
JOB_RETENTION_DAYS=10
MAX_CONCURRENT_JOBS=2
```

### Accès réseau et HTTPS

Par défaut, le port est lié à `127.0.0.1` : l'application n'est pas directement exposée sur le réseau. Pour y accéder depuis tes appareils, utilise de préférence le reverse proxy du NAS avec HTTPS et conserve `COOKIE_SECURE=true`.

Les cookies de session sont alors transmis uniquement sur HTTPS. Pour un test local sur `localhost`, les navigateurs modernes acceptent généralement les cookies sécurisés. N'utilise `COOKIE_SECURE=false` que dans un réseau local de confiance sans HTTPS : les cookies pourraient alors être interceptés sur le réseau.

Le port de l'application ne doit pas être exposé directement sur Internet. Utilise un reverse proxy HTTPS et les protections réseau de ton NAS.

### Comptes

Chaque personne crée son propre compte depuis la page d'accueil. Les mots de passe sont stockés sous forme de hash Argon2id ; les mots de passe en clair ne sont pas enregistrés.

La création de comptes est activée par défaut. Tu peux la désactiver avec `ALLOW_REGISTRATION=false` après avoir créé les comptes nécessaires. Les comptes existants peuvent toujours se connecter.

Les sessions expirent après **7 jours** par défaut. Cette durée est réglable avec `SESSION_LIFETIME_DAYS`.

### Traitements simultanés

Par défaut, le serveur traite jusqu'à **2 tâches en parallèle**, accepte jusqu'à **2 tâches actives par compte**, et reçoit au maximum **2 uploads simultanés** (un par compte). La file d'attente globale est limitée à 4 tâches. Le stockage est limité par défaut à **20 Gio par compte** et **100 Gio au total**, en réservant aussi la place nécessaire à l'archive ZIP finale. Ces quotas sont ajustables avec `MAX_USER_STORAGE_BYTES` et `MAX_TOTAL_STORAGE_BYTES`. Ces valeurs sont configurables dans `.env` :

- `MAX_CONCURRENT_JOBS` : nombre de tâches exécutées en même temps.
- `MAX_ACTIVE_JOBS_PER_USER` : nombre de tâches en cours ou en attente par compte.
- `MAX_PENDING_JOBS` : limite globale des tâches en cours ou en attente.
- `MAX_CONCURRENT_UPLOADS` : nombre d'envois de fichiers acceptés simultanément sur le serveur.
- `MAX_CONCURRENT_UPLOADS_PER_USER` : nombre d'envois simultanés autorisés pour un compte.
- `MAX_USER_STORAGE_BYTES` : espace maximum réservé à un compte, ZIP final compris.
- `MAX_TOTAL_STORAGE_BYTES` : espace maximum réservé à tous les comptes sur le NAS.

Les valeurs par défaut conviennent à un petit NAS. Augmente-les uniquement si la mémoire et le processeur du NAS le permettent.

## Conservation des données

Les données de traitement sont temporaires. AutoLyrics supprime automatiquement, au plus tard après **10 jours** :

- les fichiers audio envoyés et extraits ;
- les archives ZIP prêtes à télécharger ;
- les rapports et détails de progression des traitements ;
- les références de fichiers utilisées pour détecter les doublons.

Le nettoyage est exécuté au démarrage puis toutes les cinq minutes. La durée est limitée à 10 jours maximum par la configuration. Les comptes utilisateurs sont conservés : seule la base des traitements et les données associées expirent.

Le ZIP porte un nom propre au compte et à la date de création, par exemple :

```text
alice_20261222_153045_a1b2c3d4.zip
```

L'identifiant court évite les collisions lorsque plusieurs archives sont créées au même moment.

### Sauvegarde et mise à jour

Pour sauvegarder proprement les bases SQLite et les fichiers, arrête d'abord le conteneur :

```bash
docker compose down
```

Sauvegarde ensuite le dossier défini par `AUTOLYRICS_DATA_PATH`, puis redémarre avec :

```bash
docker compose up -d --build
```

La base des comptes, la base des traitements et les fichiers se trouvent dans ce dossier. Ne lance pas plusieurs instances AutoLyrics sur le même espace de données.

## Formats pris en charge

AutoLyrics reconnaît notamment MP3, WAV, AIFF, FLAC, M4A, MP4, OGG, Opus, WMA, ASF, APE, MPC, WavPack, OptimFROG, Speex et True Audio. La possibilité d'enregistrer des paroles synchronisées dépend du format et de ses métadonnées.

Les archives ZIP et TAR sont prises en charge, y compris `.tar.gz`, `.tgz`, `.tar.bz2`, `.tbz2`, `.tar.xz` et `.txz`. Les archives RAR et 7z ne sont pas extraites.


## Intégration locale d'une bibliothèque

Une route d'intégration interne permet à un autre conteneur de demander l'ajout de paroles à un fichier déjà présent dans la bibliothèque. Elle n'expose pas les paroles en clair et n'accepte qu'un chemin relatif sous le dossier configuré.

Dans le conteneur, configure :

```dotenv
INTEGRATION_API_TOKEN=<secret aléatoire d'au moins 32 caractères>
INTEGRATION_LIBRARY_ROOT=/music
```

Monte le dossier musical sur `/music` avec les droits de lecture et d'écriture. Ne publie pas le port AutoLyrics sur le réseau de l'hôte : l'appel doit rester sur un réseau Docker privé.

### Requête

```http
POST /api/v1/library/enrich
Authorization: Bearer <secret>
Content-Type: application/json
```

```json
{
  "path": "Artiste/Album/01 - Titre.flac"
}
```

AutoLyrics vérifie d'abord les paroles simples et synchronisées déjà présentes. S'il n'en trouve pas, il utilise ses fournisseurs habituels, écrit les paroles dans les tags audio, puis relit les tags pour vérifier l'écriture. Le flux audio n'est pas réencodé.

Réponse indicative :

```json
{
  "path": "Artiste/Album/01 - Titre.flac",
  "status": "lyrics_added_synced",
  "message": "Les paroles ont été enregistrées et vérifiées.",
  "source": "LRCLIB",
  "confidence": 98.0,
  "verification_passed": true
}
```

Les états possibles sont ceux du moteur : `lyrics_added`, `lyrics_added_synced`, `already_has_lyrics`, `instrumental`, `not_found`, `low_confidence`, `unsupported` et `error`.

Cette route est une interface de service à service, pas une API publique de recherche de paroles. Le secret doit rester dans les variables d'environnement, ne jamais être publié dans les logs et ne doit être transmis qu'à un service de confiance sur le réseau Docker.

## API développeur (en préparation)

- [**Référence des routes HTTP actuellement disponibles**](docs/API_REFERENCE.md) : endpoints réels, méthodes, authentification, paramètres, exemples curl, réponses et erreurs.
- [Architecture proposée de l'API v1](docs/API_V1_ARCHITECTURE.md)
- [Revue de sécurité et critères de validation](docs/SECURITY_REVIEW_API.md)

Une API développeur versionnée sous `/api/v1` est en cours de conception. Les routes `/api/*` actuellement présentes servent principalement l'interface web et **ne constituent pas encore un contrat public stable** pour les intégrations externes. La route `POST /api/v1/library/enrich` est une intégration interne dédiée aux services de confiance ; elle ne représente pas l'API développeur générale.

Tant que l'API développeur v1 n'est pas implémentée et publiée, les intégrations tierces ne doivent pas dépendre des routes internes de l'interface web.

## Sécurité et confidentialité

- Les requêtes SQL utilisent des paramètres liés, pas de concaténation de saisies utilisateur.
- Chaque compte n'accède qu'à ses propres traitements, résultats et fichiers.
- Les sessions utilisent des jetons aléatoires dont seule l'empreinte est conservée en base.
- Les actions qui modifient les données sont protégées contre les requêtes CSRF.
- Les connexions sont limitées en fréquence pour réduire les tentatives de mot de passe.
- Les imports et archives sont soumis à des limites de taille et à des contrôles de chemins.
- Les fichiers audio ne sont pas envoyés aux catalogues externes. Seules les métadonnées nécessaires à la recherche (titre, artiste, album, durée et ISRC si disponible) leur sont transmises.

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
node --check autolyrics/web/static/auth.js
```

Sous Windows PowerShell, active l'environnement avec `.venv\Scripts\Activate.ps1`.

La CI exécute les contrôles de qualité et les tests sous Python 3.12 et 3.13, puis construit l'image Docker.
