# Référence de l’API HTTP AutoLyrics

> **Périmètre :** cette page décrit les routes présentes dans le code de l’application, et non une promesse de compatibilité pour les intégrations tierces.  
> **État de l’API développeur :** la future API publique versionnée est encore en préparation. Voir [Architecture proposée de l’API v1](API_V1_ARCHITECTURE.md).

AutoLyrics expose aujourd’hui trois surfaces HTTP distinctes :

1. **Santé du service** : une route publique minimale pour vérifier que l’application répond.
2. **API de l’interface web** : routes d’authentification par cookies et de gestion des traitements. Elles sont utilisées par le frontend AutoLyrics ; elles ne constituent pas encore un contrat public stable.
3. **Intégration locale de bibliothèque** : une seule route serveur-à-serveur, protégée par un secret Bearer. Elle permet à un service de confiance de demander l’enrichissement d’un fichier déjà présent dans une bibliothèque montée dans le conteneur.

Le préfixe \`/api/v1\` de la route d’intégration ne signifie **pas** que l’API développeur générale est publiée. À ce jour, \`POST /api/v1/library/enrich\` est la seule route implémentée sous ce préfixe.

---

## Sommaire

- [Base URL et conventions](#base-url-et-conventions)
- [Vue d’ensemble des routes](#vue-densemble-des-routes)
- [1. Santé du service](#1-santé-du-service)
- [2. API de l’interface web](#2-api-de-linterface-web)
  - [Authentification](#authentification)
  - [Créer et suivre un traitement](#créer-et-suivre-un-traitement)
  - [Consulter les résultats](#consulter-les-résultats)
  - [Télécharger l’archive](#télécharger-larchive)
- [3. Intégration locale de bibliothèque](#3-intégration-locale-de-bibliothèque)
- [Codes HTTP et erreurs](#codes-http-et-erreurs)
- [Limites, conservation et comportement opérationnel](#limites-conservation-et-comportement-opérationnel)
- [Sécurité et recommandations](#sécurité-et-recommandations)
- [Ce qui n’est pas encore disponible](#ce-qui-nest-pas-encore-disponible)

## Base URL et conventions

Les exemples utilisent une instance fictive :

\`\`\`bash
export BASE_URL="https://autolyrics.example.com"
\`\`\`

Remplace cette adresse par l’URL de ton instance. Utilise une URL HTTPS derrière un reverse proxy correctement configuré. Les chemins présentés ci-dessous sont relatifs à la racine de cette URL.

Les réponses JSON d’erreur FastAPI utilisent généralement cette forme :

\`\`\`json
{
  "detail": "Description de l’erreur."
}
\`\`\`

Les routes de l’API web et la route d’intégration appliquent des en-têtes de sécurité. Les réponses API sont notamment marquées \`Cache-Control: no-store\` : ne mets pas en cache les réponses contenant des informations de compte ou de traitement.

## Vue d’ensemble des routes

### Santé du service

| Méthode | Route | Authentification | Description |
|---|---|---|---|
| \`GET\` | \`/health\` | Aucune | Vérifie que le processus HTTP répond. |

### API utilisée par l’interface web

Ces routes utilisent une **session navigateur par cookie**. Les opérations qui modifient l’état exigent également le jeton CSRF.

| Méthode | Route | Authentification | Description |
|---|---|---|---|
| \`POST\` | \`/api/auth/register\` | Publique, création configurable | Crée un compte et ouvre une session. |
| \`POST\` | \`/api/auth/login\` | Publique | Ouvre une session avec un compte existant. |
| \`GET\` | \`/api/auth/me\` | Session | Renvoie le compte connecté. |
| \`POST\` | \`/api/auth/logout\` | Session + CSRF | Révoque la session courante. |
| \`GET\` | \`/api/jobs\` | Session | Liste les traitements du compte connecté. |
| \`POST\` | \`/api/jobs\` | Session + CSRF | Envoie des fichiers et crée un traitement asynchrone. |
| \`GET\` | \`/api/jobs/{job_id}\` | Session | Renvoie l’état et la progression d’un traitement appartenant au compte. |
| \`GET\` | \`/api/jobs/{job_id}/results\` | Session | Renvoie les résultats par fichier du traitement. |
| \`GET\` | \`/api/jobs/{job_id}/download\` | Session | Télécharge l’archive ZIP lorsque le traitement est terminé. |

### Intégration de service à service

| Méthode | Route | Authentification | Description |
|---|---|---|---|
| \`POST\` | \`/api/v1/library/enrich\` | \`Authorization: Bearer\` avec \`INTEGRATION_API_TOKEN\` | Enrichit un fichier audio existant dans la bibliothèque configurée. |

Cette dernière route n’utilise pas les cookies du navigateur et n’est pas une route de recherche de paroles. Elle n’est disponible que lorsque l’intégration est configurée.

---

## 1. Santé du service

### \`GET /health\`

Route publique et volontairement minimale. Elle permet à Docker, à un reverse proxy ou à un outil de supervision de vérifier que le serveur répond.

**Réponse — \`200 OK\`**

\`\`\`json
{
  "status": "ok"
}
\`\`\`

Cette réponse confirme uniquement que l’application HTTP est joignable. Elle ne constitue pas un diagnostic complet des bases SQLite, du stockage ou des fournisseurs de paroles.

---

## 2. API de l’interface web

### Authentification

L’interface web utilise une session opaque stockée côté serveur. Après une connexion réussie, AutoLyrics pose deux cookies :

- \`autolyrics_session\` : cookie de session, marqué \`HttpOnly\` ;
- \`autolyrics_csrf\` : valeur CSRF lisible par le frontend afin qu’il puisse la renvoyer dans l’en-tête des requêtes qui modifient l’état.

La durée de session est de **7 jours par défaut**, configurable avec \`SESSION_LIFETIME_DAYS\` (maximum actuel : 30 jours).

#### \`POST /api/auth/register\`

Crée un compte et connecte automatiquement le nouvel utilisateur.

**Corps JSON**

\`\`\`json
{
  "username": "alice",
  "password": "un-mot-de-passe-long-et-unique"
}
\`\`\`

Contraintes actuelles :

- nom d’utilisateur : 3 à 32 caractères parmi les lettres ASCII, chiffres, point, tiret et souligné ;
- mot de passe : 12 à 128 caractères, avec une limite de 512 octets UTF-8 ;
- la création de comptes peut être désactivée avec \`ALLOW_REGISTRATION=false\`.

**Réponse — \`201 Created\`**

\`\`\`json
{
  "user": {
    "id": "identifiant-du-compte",
    "username": "alice",
    "created_at": "2026-12-23T09:00:00+00:00"
  }
}
\`\`\`

La réponse réelle contient les cookies de session dans les en-têtes \`Set-Cookie\`. Le mot de passe n’est jamais renvoyé.

Erreurs notables : \`403\` si l’inscription est désactivée ou si l’origine est refusée, \`409\` si le nom d’utilisateur existe déjà, \`422\` si les champs ne respectent pas les contraintes, \`429\` en cas de trop nombreuses créations depuis la même adresse IP.

#### \`POST /api/auth/login\`

Ouvre une session existante.

**Corps JSON**

\`\`\`json
{
  "username": "alice",
  "password": "un-mot-de-passe-long-et-unique"
}
\`\`\`

**Réponse — \`200 OK\`**

Même structure \`user\` que pour l’inscription, avec de nouveaux cookies de session.

Erreurs notables : \`401\` pour des identifiants invalides, \`422\` pour un mot de passe ne respectant pas les contraintes de longueur, \`429\` lorsque les limites de tentatives de connexion sont atteintes. Le serveur ajoute alors un en-tête \`Retry-After\`.

#### \`GET /api/auth/me\`

Renvoie l’identité minimale du compte associé à la session courante.

**Authentification :** cookie \`autolyrics_session\`.

**Réponse — \`200 OK\`**

\`\`\`json
{
  "user": {
    "id": "identifiant-du-compte",
    "username": "alice",
    "created_at": "2026-12-23T09:00:00+00:00"
  }
}
\`\`\`

Sans session valide, la route renvoie \`401 Unauthorized\`.

#### \`POST /api/auth/logout\`

Révoque la session courante et demande au navigateur de supprimer les deux cookies.

**Authentification :** session + en-tête CSRF \`X-CSRF-Token\`.

**Réponse — \`200 OK\`**

\`\`\`json
{
  "status": "ok"
}
\`\`\`

### Protection CSRF : règle à respecter

Pour chaque requête authentifiée qui modifie l’état — notamment \`POST /api/auth/logout\` et \`POST /api/jobs\` — le client doit :

1. conserver les cookies reçus à l’inscription ou à la connexion ;
2. lire la valeur du cookie \`autolyrics_csrf\` ;
3. envoyer exactement cette valeur dans l’en-tête \`X-CSRF-Token\`.

Les requêtes de lecture \`GET\` ne nécessitent pas cet en-tête. Les routes d’inscription et de connexion vérifient également l’origine de la requête lorsqu’elle est fournie.

**Exemple complet avec curl**

\`\`\`bash
export BASE_URL="https://autolyrics.example.com"
export COOKIE_JAR="./autolyrics-cookies.txt"

# Connexion : curl conserve les cookies reçus.
curl --fail-with-body --silent --show-error \\
  --cookie-jar "$COOKIE_JAR" \\
  -H "Origin: $BASE_URL" \\
  -H "Content-Type: application/json" \\
  --data '{"username":"alice","password":"REMPLACER_PAR_TON_MOT_DE_PASSE"}' \\
  "$BASE_URL/api/auth/login"

# Récupération du jeton CSRF depuis le cookie jar curl.
CSRF_TOKEN="$(awk '$6 == "autolyrics_csrf" { print $7 }' "$COOKIE_JAR")"

# Lecture du compte connecté.
curl --fail-with-body --silent --show-error \\
  --cookie "$COOKIE_JAR" \\
  "$BASE_URL/api/auth/me"

# Déconnexion : le jeton CSRF est obligatoire.
curl --fail-with-body --silent --show-error \\
  --cookie "$COOKIE_JAR" \\
  -H "X-CSRF-Token: $CSRF_TOKEN" \\
  -X POST \\
  "$BASE_URL/api/auth/logout"
\`\`\`

Garde le fichier de cookies dans un emplacement privé : il permet d’utiliser la session tant qu’elle reste valide.

### Créer et suivre un traitement

#### \`POST /api/jobs\`

Envoie un ou plusieurs fichiers audio ou archives et démarre un traitement en arrière-plan.

**Authentification :** session + CSRF.

**Type de contenu :** \`multipart/form-data\`.

Le champ fichier doit s’appeler \`files\`. Répète ce champ pour envoyer plusieurs fichiers. Les formats audio pris en charge ainsi que les archives ZIP et TAR sont décrits dans le README.

| Champ multipart | Type | Défaut | Description |
|---|---|---:|---|
| \`files\` | Fichier, répétable | Aucun | Fichiers audio ou archives à traiter. Au moins un fichier est requis. |
| \`overwrite\` | Booléen | \`false\` | Autorise le remplacement de paroles déjà présentes. |
| \`prefer_synced\` | Booléen | \`true\` | Privilégie les paroles synchronisées lorsqu’elles sont disponibles. |
| \`min_confidence\` | Nombre | \`86.0\` | Seuil de confiance, compris entre 50 et 100. |
| \`skip_duplicates\` | Booléen | \`true\` | Ignore les doublons détectés dans la bibliothèque du compte. |
| \`enrich_metadata\` | Booléen | \`true\` | Autorise l’enrichissement des métadonnées. |
| \`deep_metadata\` | Booléen | \`false\` | Active la recherche approfondie de métadonnées. |
| \`normalize_existing_lyrics\` | Booléen | \`true\` | Normalise les paroles déjà présentes lorsque cela s’applique. |

**Réponse — \`202 Accepted\`**

La création est asynchrone. La réponse fournit l’identifiant du traitement ; il faut ensuite interroger sa route de statut.

\`\`\`json
{
  "job_id": "identifiant-du-traitement",
  "status": "queued"
}
\`\`\`

**Exemple d’envoi**

Après l’exemple de connexion ci-dessus, conserve \`COOKIE_JAR\` et \`CSRF_TOKEN\` dans le même terminal :

\`\`\`bash
curl --fail-with-body --silent --show-error \\
  --cookie "$COOKIE_JAR" \\
  -H "X-CSRF-Token: $CSRF_TOKEN" \\
  -F "files=@./01-track.flac" \\
  -F "files=@./02-track.mp3" \\
  -F "prefer_synced=true" \\
  -F "min_confidence=86" \\
  "$BASE_URL/api/jobs"
\`\`\`

La limite totale d’upload est configurable avec \`MAX_UPLOAD_BYTES\` (2 Gio par défaut). Le nombre de fichiers, la taille après extraction et les quotas de stockage sont également contrôlés par le serveur. Une valeur de type MIME déclarée par le client ne suffit pas à rendre un fichier valide.

Erreurs notables :

- \`400\` : aucun fichier, archive invalide ou contenu d’archive refusé ;
- \`413\` : trop de fichiers ou taille d’upload dépassée ;
- \`422\` : valeur de \`min_confidence\` hors de l’intervalle autorisé ;
- \`429\` : plafond de traitements actifs du compte atteint ;
- \`503\` : capacité globale de traitement indisponible ;
- \`507\` : quota de stockage du compte ou du serveur dépassé.

#### \`GET /api/jobs\`

Liste les traitements appartenant au compte connecté, du plus récent au plus ancien. Les résultats détaillés par fichier ne sont pas inclus dans cette liste.

**Paramètre de requête**

| Paramètre | Type | Défaut | Contraintes |
|---|---|---:|---|
| \`limit\` | Entier | \`50\` | De 1 à 100. |

**Exemple**

\`\`\`bash
curl --fail-with-body --silent --show-error \\
  --cookie "$COOKIE_JAR" \\
  "$BASE_URL/api/jobs?limit=25"
\`\`\`

**Réponse — \`200 OK\`**

\`\`\`json
{
  "jobs": [
    {
      "job_id": "identifiant-du-traitement",
      "user_id": "identifiant-du-compte",
      "output_filename": "alice_20261223_090000_a1b2c3d4.zip",
      "status": "running",
      "phase": "Lecture des métadonnées audio",
      "total": 12,
      "processed": 5,
      "added": 3,
      "skipped": 1,
      "not_found": 1,
      "duplicates": 0,
      "errors": 0,
      "error_message": null,
      "created_at": "2026-12-23T09:00:00+00:00",
      "progress": 42
    }
  ]
}
\`\`\`

Les valeurs ci-dessus sont un exemple de structure, pas des données réelles. \`progress\` est un pourcentage entier calculé à partir du nombre de fichiers traités et du total.

#### \`GET /api/jobs/{job_id}\`

Renvoie le statut détaillé d’un traitement appartenant au compte connecté. La structure est celle d’un élément de la liste \`jobs\`, sans tableau \`results\`.

**Exemple**

\`\`\`bash
export JOB_ID="identifiant-du-traitement"

curl --fail-with-body --silent --show-error \\
  --cookie "$COOKIE_JAR" \\
  "$BASE_URL/api/jobs/$JOB_ID"
\`\`\`

Un identifiant inexistant ou appartenant à un autre compte renvoie \`404 Not Found\`. Cette réponse uniforme évite de révéler l’existence des traitements d’autres utilisateurs.

### Consulter les résultats

#### \`GET /api/jobs/{job_id}/results\`

Renvoie les résultats enregistrés pour chaque fichier traité. Cette route ne renvoie pas le contenu complet des paroles.

**Réponse — \`200 OK\`**

\`\`\`json
{
  "results": [
    {
      "filename": "01-track.flac",
      "status": "lyrics_added_synced",
      "message": "Les paroles synchronisées ont été enregistrées et vérifiées.",
      "source": "LRCLIB",
      "confidence": 98.0,
      "matched_title": "Example Track",
      "matched_artist": "Example Artist",
      "matched_album": "Example Album",
      "composer": null,
      "movie_title": null,
      "metadata_source": "MusicBrainz",
      "verified_tag": "synced",
      "verification_passed": true
    }
  ]
}
\`\`\`

Les champs qui ne sont pas applicables peuvent être \`null\`. Les valeurs possibles pour \`status\` sont :

| Statut | Signification |
|---|---|
| \`lyrics_added\` | Paroles ajoutées. |
| \`lyrics_added_synced\` | Paroles synchronisées ajoutées. |
| \`already_has_lyrics\` | Le fichier possédait déjà des paroles. |
| \`instrumental\` | Le morceau a été identifié comme instrumental. |
| \`not_found\` | Aucune correspondance exploitable trouvée. |
| \`low_confidence\` | Une correspondance a été trouvée, mais son score est inférieur au seuil demandé. |
| \`duplicate\` | Le fichier a été identifié comme doublon. |
| \`unsupported\` | Le fichier n’est pas pris en charge par le moteur. |
| \`error\` | Le traitement de ce fichier a rencontré une erreur. |

**Exemple**

\`\`\`bash
curl --fail-with-body --silent --show-error \\
  --cookie "$COOKIE_JAR" \\
  "$BASE_URL/api/jobs/$JOB_ID/results"
\`\`\`

### Télécharger l’archive

#### \`GET /api/jobs/{job_id}/download\`

Télécharge le ZIP de sortie d’un traitement terminé.

**Réponse en cas de succès :** \`200 OK\`, contenu binaire \`application/zip\` avec un nom de fichier généré par le serveur.

\`\`\`bash
curl --fail-with-body --silent --show-error \\
  --cookie "$COOKIE_JAR" \\
  --output "autolyrics-result.zip" \\
  "$BASE_URL/api/jobs/$JOB_ID/download"
\`\`\`

Erreurs notables :

- \`404\` : traitement inconnu pour ce compte ou archive expirée/supprimée ;
- \`409\` : l’archive n’est pas encore prête (traitement non terminé).

---

## 3. Intégration locale de bibliothèque

### \`POST /api/v1/library/enrich\`

Cette route est conçue pour une intégration **entre conteneurs de confiance**, par exemple un service de bibliothèque musicale qui souhaite demander à AutoLyrics d’ajouter des paroles à un fichier déjà présent sur un volume partagé.

Elle ne téléverse pas le fichier dans la requête : elle reçoit un chemin relatif dans la bibliothèque montée dans le conteneur AutoLyrics.

### Configuration

Définis les variables suivantes dans l’environnement du conteneur AutoLyrics :

\`\`\`dotenv
INTEGRATION_API_TOKEN=un-secret-aleatoire-long-et-prive
INTEGRATION_LIBRARY_ROOT=/music
\`\`\`

- \`INTEGRATION_API_TOKEN\` doit contenir au moins 32 caractères. Utilise de préférence une valeur aléatoire forte et ne la place jamais dans le dépôt Git.
- \`INTEGRATION_LIBRARY_ROOT\` désigne le répertoire racine de la bibliothèque tel qu’il est vu **depuis le conteneur AutoLyrics**.
- Le volume correspondant doit être monté avec les droits nécessaires à la lecture des fichiers et à l’écriture de leurs tags.

Ne publie pas cette route directement sur Internet. Préfère un réseau Docker privé et limite l’accès au service appelant.

### Requête

**En-têtes**

\`\`\`http
POST /api/v1/library/enrich
Authorization: Bearer <INTEGRATION_API_TOKEN>
Content-Type: application/json
\`\`\`

**Corps JSON**

\`\`\`json
{
  "path": "Artiste/Album/01 - Titre.flac"
}
\`\`\`

Le chemin doit être relatif à \`INTEGRATION_LIBRARY_ROOT\`, utiliser des séparateurs \`/\` et désigner un fichier audio pris en charge. Les chemins absolus, les segments \`..\`, les liens symboliques, les chemins hors de la bibliothèque et les fichiers trop volumineux sont refusés.

**Exemple curl**

\`\`\`bash
curl --fail-with-body --silent --show-error \\
  -X POST \\
  -H "Authorization: Bearer $INTEGRATION_API_TOKEN" \\
  -H "Content-Type: application/json" \\
  --data '{"path":"Artiste/Album/01 - Titre.flac"}' \\
  "$BASE_URL/api/v1/library/enrich"
\`\`\`

### Réponse

Si le fichier contient déjà des paroles simples ou synchronisées, AutoLyrics le laisse inchangé :

\`\`\`json
{
  "path": "Artiste/Album/01 - Titre.flac",
  "status": "already_has_lyrics",
  "message": "Le fichier contient déjà des paroles. Il est resté inchangé.",
  "verification_passed": true
}
\`\`\`

Sinon, AutoLyrics lance la recherche, écrit les tags sans réencoder le flux audio, puis vérifie les tags écrits. La réponse contient notamment :

- \`path\` : chemin relatif demandé ;
- \`status\` et \`message\` : résultat du traitement ;
- \`source\` et \`confidence\` : fournisseur et confiance lorsqu’ils sont disponibles ;
- \`matched_title\` et \`matched_artist\` : métadonnées de la correspondance lorsqu’elles sont disponibles ;
- \`verification_passed\` : résultat de la vérification d’écriture.

La route ne renvoie pas les paroles complètes.

Erreurs notables :

- \`401\` : en-tête Bearer absent ou secret invalide ;
- \`404\` : intégration désactivée, ou fichier demandé introuvable ;
- \`413\` : fichier trop volumineux ;
- \`415\` : format audio non pris en charge ;
- \`422\` : chemin invalide ou tentative de traversal ;
- \`429\` : un autre enrichissement de bibliothèque est déjà en cours ; l’en-tête \`Retry-After\` indique le délai de réessai ;
- \`503\` : intégration mal configurée ou bibliothèque indisponible.

Si \`INTEGRATION_API_TOKEN\` n’est pas défini, la route répond volontairement \`404\`. Un secret configuré avec moins de 32 caractères est considéré comme une erreur de configuration.

---

## Codes HTTP et erreurs

| Code | Signification générale | Cas fréquents dans AutoLyrics |
|---:|---|---|
| \`200\` | Succès | Lecture, connexion, résultats, déconnexion ou enrichissement terminé. |
| \`201\` | Ressource créée | Compte créé. |
| \`202\` | Accepté | Traitement mis en file d’attente. |
| \`400\` | Requête invalide | Archive malformée, fichier sans nom ou contenu d’archive refusé. |
| \`401\` | Non authentifié | Session absente/expirée, identifiants invalides ou Bearer incorrect. |
| \`403\` | Accès refusé | CSRF invalide, origine refusée ou inscriptions désactivées. |
| \`404\` | Introuvable | Traitement inaccessible, archive absente, fichier absent ou intégration désactivée. |
| \`409\` | Conflit | Nom de compte déjà utilisé ou archive de sortie pas encore prête. |
| \`413\` | Contenu trop volumineux | Limite de taille ou nombre maximal de fichiers dépassé. |
| \`415\` | Type non pris en charge | Fichier de bibliothèque qui n’est pas un format audio accepté. |
| \`422\` | Validation échouée | Champs invalides, confiance hors limites ou chemin de bibliothèque refusé. |
| \`429\` | Trop de requêtes | Limite de tentatives, de traitements ou d’upload simultanés atteinte. |
| \`503\` | Service indisponible | Capacité globale atteinte ou configuration/bibliothèque indisponible. |
| \`507\` | Stockage insuffisant | Quota de stockage utilisateur ou global dépassé. |

Quand un en-tête \`Retry-After\` est présent, respecte-le avant de réessayer. Évite les boucles de retry agressives ; utilise un délai progressif avec une part d’aléatoire pour les clients automatisés.

## Limites, conservation et comportement opérationnel

Les limites exactes dépendent de la configuration de l’instance. Les valeurs par défaut actuelles incluent :

| Réglage | Défaut | Effet |
|---|---:|---|
| \`MAX_UPLOAD_BYTES\` | 2 Gio | Taille totale maximale des fichiers envoyés. |
| \`MAX_EXTRACTED_BYTES\` | 5 Gio | Taille maximale après extraction d’archives. |
| \`MAX_UPLOAD_FILES\` | 1 000 | Nombre maximal de fichiers transmis à l’endpoint de traitement. |
| \`MAX_ARCHIVE_FILES\` | 10 000 | Nombre maximal de fichiers extraits. |
| \`MAX_CONCURRENT_JOBS\` | 2 | Nombre de traitements exécutés en parallèle. |
| \`MAX_ACTIVE_JOBS_PER_USER\` | 2 | Traitements actifs par compte. |
| \`MAX_PENDING_JOBS\` | 4 | Traitements en cours ou en attente sur l’instance. |
| \`MAX_USER_STORAGE_BYTES\` | 20 Gio | Stockage maximum réservé à un compte. |
| \`MAX_TOTAL_STORAGE_BYTES\` | 100 Gio | Stockage maximum réservé à l’ensemble des comptes. |
| \`JOB_RETENTION_DAYS\` | 10 jours | Durée de conservation des données de traitement (maximum actuel : 10 jours). |
| \`MAX_STORED_JOBS_PER_USER\` | 100 | Nombre maximal de traitements terminés conservés par compte. |

Les traitements suivent généralement les états suivants :

\`queued\` → \`running\` → \`packaging\` → \`completed\`

Un traitement peut également terminer en \`failed\`. Si le serveur redémarre alors qu’un traitement est actif, le registre actuel le marque comme interrompu et en échec ; le traitement n’est pas relancé automatiquement. Les résultats déjà enregistrés restent consultables pendant la période de conservation.

La liste et les résultats ne disposent pas encore d’une pagination par curseur. La liste des traitements propose le paramètre \`limit\` ; la route des résultats renvoie les résultats enregistrés pour le traitement en une fois. Pour une intégration durable à long terme, attends la publication du contrat développeur versionné.

## Sécurité et recommandations

- Expose AutoLyrics derrière un reverse proxy HTTPS ; ne publie pas directement le port applicatif sur Internet.
- N’utilise pas les cookies de session comme mécanisme d’authentification d’un service externe.
- Ne transmets jamais un cookie de session ou \`INTEGRATION_API_TOKEN\` dans une URL, un ticket, un dépôt Git ou un journal.
- Protège le fichier de cookies curl comme un secret.
- Pour les requêtes de modification de l’API web, renvoie toujours le jeton CSRF.
- L’accès aux traitements est limité au propriétaire du compte, même si un autre utilisateur connaît le \`job_id\`.
- N’interprète pas les identifiants de traitement comme des secrets ou comme une preuve d’autorisation.
- La route d’intégration doit rester sur un réseau de confiance ; limite les services capables d’atteindre AutoLyrics.
- Les routes documentées ici ne sont pas un engagement de compatibilité pour les clients tiers.

Les pages automatiques Swagger, ReDoc et le schéma OpenAPI sont volontairement désactivés sur l’instance (\`/docs\`, \`/redoc\` et \`/openapi.json\` ne sont pas publiés).

## Ce qui n’est pas encore disponible

La future API développeur stable doit notamment fournir une authentification par clés API dédiées, des permissions (*scopes*), une soumission et un suivi de tâches avec un contrat versionné, des réponses publiques explicitement définies et une stratégie de pagination/idempotence adaptée aux clients externes.

Ces routes figurent dans la proposition d’architecture, mais **ne doivent pas être appelées comme si elles étaient déjà implémentées** :

- \`GET /api/v1/health\`
- \`GET /api/v1/me\`
- \`POST /api/v1/jobs\`
- \`GET /api/v1/jobs\`
- \`GET /api/v1/jobs/{job_id}\`
- \`GET /api/v1/jobs/{job_id}/results\`
- \`GET /api/v1/jobs/{job_id}/download\`
- gestion des clés via \`/api/auth/api-keys\`

Pour le détail de la conception, des scopes et des protections attendues, consulte [API_V1_ARCHITECTURE.md](API_V1_ARCHITECTURE.md) et [SECURITY_REVIEW_API.md](SECURITY_REVIEW_API.md).
