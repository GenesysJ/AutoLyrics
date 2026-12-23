# Architecture proposée — API publique AutoLyrics v1

> Statut : proposition d'architecture, pas encore une implémentation.
> Base d'audit : branche `main` au commit `6cc8bcc9de427951b8b4bd1cc9ead6f291a8dec4`.

## 1. Objectif et périmètre

AutoLyrics possède déjà des routes HTTP pour son interface web (`/api/auth/*` et `/api/jobs*`). Elles reposent sur une session navigateur et une protection CSRF. L'objectif est d'ajouter une **API développeur stable**, utilisable par un script, un client desktop, une intégration NAS ou un autre service, sans détourner les cookies de l'interface.

L'API v1 doit permettre à un utilisateur de :
- s'authentifier avec une clé révocable et des permissions limitées ;
- soumettre un lot de fichiers audio/archives ;
- suivre une tâche asynchrone et consulter ses résultats ;
- télécharger l'archive produite ;
- gérer ses clés depuis une session web.

Le périmètre v1 ne doit pas devenir un proxy public de paroles. Les paroles complètes ne doivent pas être exposées par une route de recherche générique : l'intérêt de l'API est d'orchestrer le traitement des fichiers appartenant à l'utilisateur. Les conditions d'utilisation, licences, règles d'attribution et limites de chaque fournisseur de paroles doivent être vérifiées avant toute extension qui redistribuerait leur contenu.

## 2. Principes non négociables

1. **Aucune rupture de l'interface actuelle.** Les cookies de session et le CSRF restent réservés au navigateur.
2. **Version indépendante.** Les routes développeur vivent sous `/api/v1`. Une évolution incompatible passe par une nouvelle version.
3. **Réutilisation du domaine.** L'API appelle les mêmes services de traitement et de stockage que l'interface ; elle ne recopie pas la logique métier.
4. **Autorisation à chaque ressource.** Un identifiant de tâche n'est jamais une preuve de propriété. Chaque accès doit être filtré par `user_id`.
5. **Moindre privilège.** Chaque clé possède des scopes explicites ; aucun scope administrateur n'est prévu en v1.
6. **Limites avant consommation.** L'authentification, les limites de corps, de fichiers et de concurrence doivent intervenir avant le parsing et le stockage des uploads.
7. **Asynchrone par contrat.** Une soumission renvoie `202 Accepted`, un identifiant stable et une URL de suivi.
8. **Échec fermé.** En cas de doute sur la clé, le scope, la propriété, la limite ou la configuration HTTPS, la requête est refusée.

## 3. Architecture cible

Conserver FastAPI, SQLite et le moteur actuel à court terme, mais séparer les responsabilités :

```text
Client externe
  │ HTTPS + Authorization: Bearer
  ▼
Reverse proxy (TLS, limites réseau)
  │
  ▼
Couche HTTP /api/v1
  ├── validation des schémas et des contenus
  ├── authentification API Key
  ├── vérification des scopes
  ├── quotas / rate limits / request-id
  └── sérialisation des réponses publiques
          │
          ▼
Services applicatifs partagés
  ├── soumission de traitement
  ├── consultation de tâche
  ├── consultation des résultats
  └── téléchargement d'archive
          │
          ▼
JobStore + stockage isolé par utilisateur
          │
          ▼
LyricsProcessor → fournisseurs → vérification des tags
```

Organisation de code suggérée, sans multiplier inutilement les abstractions :

```text
autolyrics/
  security/
    api_keys.py          # génération, empreinte, expiration, révocation
    rate_limit.py        # limites communes par clé / utilisateur
  web/
    api_v1.py            # routes publiques versionnées
    api_schemas.py       # modèles de requête et de réponse publics
    api_errors.py        # enveloppe d'erreur stable
  services/
    jobs.py              # cas d'usage partagé par le web et l'API
```

La première extraction à faire est le cas d'usage de soumission de tâche actuellement contenu dans le handler web. Le handler web et la route v1 doivent appeler la même fonction applicative ; un handler HTTP ne doit pas appeler directement un autre handler HTTP comme substitut à une couche métier.

## 4. Authentification par clé API

### Format

Utiliser des jetons opaques à haute entropie, et non des JWT autoportés :

```text
al_live_<key_id>.<secret>
```

- `key_id` : identifiant aléatoire non secret, utilisé pour retrouver l'enregistrement.
- `secret` : au moins 256 bits aléatoires générés avec `secrets.token_urlsafe`.
- Stockage : seule l'empreinte SHA-256 du secret est enregistrée. Un secret aléatoire à haute entropie n'a pas besoin d'un hash lent de mot de passe.
- Affichage : la valeur complète n'est renvoyée qu'une fois à la création. Elle ne peut ensuite être ni relue ni récupérée.
- Présentation : uniquement dans `Authorization: Bearer <clé>`. Jamais dans une URL, un paramètre de requête, un nom de fichier ou un message d'erreur.

La vérification charge l'enregistrement via l'identifiant public puis compare l'empreinte du secret avec `hmac.compare_digest`. Le secret doit être produit à partir d'au moins 32 octets aléatoires (`secrets.token_urlsafe(32)`). Une empreinte SHA-256 est appropriée pour ce secret à haute entropie ; ce n'est pas le cas pour les mots de passe humains, qui restent en Argon2id. Les logs, traces, rapports d'erreur et métriques doivent masquer l'en-tête `Authorization`.

### Cycle de vie

Chaque clé comporte :
- un identifiant aléatoire public (non secret), un nom lisible et son propriétaire ;
- un préfixe public non sensible pour l'identifier dans l'interface ;
- une liste de scopes ;
- une date de création, une expiration et éventuellement une date de révocation ;
- une date de dernière utilisation ;
- un état actif/révoqué/expiré.

Politique proposée :
- expiration par défaut : 90 jours ;
- durée maximale : 365 jours ;
- plafond de clés actives par compte : 10 ;
- rotation : créer la nouvelle clé, migrer le client, vérifier son usage, puis révoquer l'ancienne ;
- révocation immédiate, sans attendre le redémarrage du serveur ;
- journaliser création, révocation, expiration et échec d'authentification sans jamais journaliser le secret ;
- mettre à jour `last_used_at` de façon limitée (par exemple au plus une fois toutes les 5 minutes par clé) pour éviter une écriture SQLite à chaque requête ;
- vérifier l'état en base à chaque requête, ou invalider strictement tout cache lors d'une révocation, afin que la révocation soit réellement immédiate.

Les clés sont gérées uniquement par une session web authentifiée et protégée par CSRF. Les routes de gestion ne doivent pas être accessibles avec une autre clé API. La création et la révocation devraient exiger une ré-authentification récente ou une confirmation du mot de passe. Valider chaque scope demandé contre une allowlist côté serveur ; une requête de création ne doit jamais pouvoir inventer un scope ou élargir les droits du compte. Ne pas conserver les clés dans le `localStorage` d'un navigateur ni dans les journaux des outils clients.

### Scopes v1

| Scope | Autorisations |
|---|---|
| `account:read` | Lire les informations minimales du compte courant |
| `jobs:read` | Lister les tâches et lire leur statut |
| `jobs:results` | Lire les résultats détaillés de ses tâches |
| `jobs:download` | Télécharger les archives de ses tâches |
| `jobs:write` | Soumettre de nouveaux traitements |

Une clé ne reçoit que les scopes choisis lors de sa création. Les permissions ne sont jamais déduites du nom de la clé. Aucun scope `admin`, `users:read` ou accès inter-comptes ne doit exister en v1.


### Stockage et migrations

Les clés API sont liées à un utilisateur et doivent vivre dans la base des comptes, avec une clé étrangère vers `users` et suppression en cascade si un mécanisme de suppression de compte est ajouté. Les données d'idempotence appartiennent au registre des tâches. Prévoir des index sur `key_id`, `user_id`, `expires_at`, `revoked_at`, ainsi que sur les colonnes d'unicité de l'idempotence.

Ajouter ces tables via des migrations SQLite versionnées et atomiques (`BEGIN IMMEDIATE`), pas uniquement par une accumulation de `CREATE TABLE IF NOT EXISTS` et de détection de colonnes. Une migration échouée doit faire échouer le démarrage sans lancer une application dans un schéma partiel. Prévoir une sauvegarde cohérente des fichiers SQLite et des fichiers de tâches avant toute migration en production ; utiliser l'API de sauvegarde SQLite ou arrêter l'application plutôt que copier uniquement le fichier principal lorsqu'un mode WAL est actif.

## 5. Contrat HTTP v1

Préfixe : `/api/v1`.

Toutes les routes privées exigent une clé Bearer et le scope indiqué. Pas de fallback silencieux vers les cookies de session. Les changements compatibles (nouveaux champs optionnels, nouvelles routes) peuvent être ajoutés en v1 ; tout changement cassant exige une nouvelle version majeure et une période de dépréciation annoncée. Lorsqu'une route est dépréciée, publier une date de retrait et les en-têtes `Deprecation` / `Sunset` lorsque cela s'applique.

| Méthode et route | Scope | Comportement |
|---|---|---|
| `GET /api/v1/health` | Public | Liveness minimale, sans détails internes |
| `GET /api/v1/me` | `account:read` | Identité minimale et scopes de la clé courante |
| `POST /api/v1/jobs` | `jobs:write` | Upload multipart audio/ZIP/TAR, renvoie `202` |
| `GET /api/v1/jobs` | `jobs:read` | Liste paginée des tâches du compte |
| `GET /api/v1/jobs/{job_id}` | `jobs:read` | Statut, progression, compteurs et dates |
| `GET /api/v1/jobs/{job_id}/results` | `jobs:results` | Résultats paginés, sans chemins locaux |
| `GET /api/v1/jobs/{job_id}/download` | `jobs:download` | Archive ZIP de la tâche terminée |

Routes de gestion des clés, réservées à la session web (CSRF requis) :
- `GET /api/auth/api-keys` : liste des métadonnées des clés, jamais leur secret ;
- `POST /api/auth/api-keys` : création et retour unique de la clé ;
- `DELETE /api/auth/api-keys/{key_id}` : révocation d'une clé appartenant au compte.

Aucune route de suppression ou d'annulation de tâche ne doit être exposée avant qu'une sémantique d'annulation cohérente soit implémentée dans le moteur.

### Soumission d'une tâche

`POST /api/v1/jobs` utilise `multipart/form-data` avec un ou plusieurs champs `files`, et les options existantes : `overwrite`, `prefer_synced`, `min_confidence`, `skip_duplicates`, `enrich_metadata`, `deep_metadata`, `normalize_existing_lyrics`.

Réponse :

```http
HTTP/1.1 202 Accepted
Location: /api/v1/jobs/7e4c...
Retry-After: 3
Cache-Control: no-store
X-Request-ID: <id généré par le serveur>
Content-Type: application/json
```

```json
{
  "data": {
    "job_id": "7e4c...",
    "status": "queued",
    "status_url": "/api/v1/jobs/7e4c..."
  }
}
```

Les états publics sont limités à `queued`, `running`, `packaging`, `completed` et `failed`. Ne pas exposer les chemins du système de fichiers, les noms de répertoires internes, les traces d'exception ni les identifiants d'autres utilisateurs.

### Pagination et stabilité

- Liste et résultats paginés par curseur opaque ; pas de pagination par offset sur des jeux de données évolutifs.
- Taille par défaut : 25 ; maximum : 100.
- Ordre déterministe : tâches par `(created_at DESC, job_id DESC)`, résultats par `position ASC`.
- Curseur opaque signé (HMAC) contenant la version, le propriétaire, le filtre, la position/tuple de tri et une expiration courte ; une rotation de la clé de signature invalide les anciens curseurs sans affecter l'autorisation.
- Utiliser un secret de signature dédié, aléatoire et configurable (par exemple `API_CURSOR_SIGNING_KEY`), distinct des secrets des clés API et des sessions ; ne jamais dériver les curseurs d'une clé client. Refuser les curseurs expirés, altérés ou d'un autre compte.
- Chaque page refait l'authentification et l'autorisation objet. Un curseur n'est jamais un jeton d'accès.
- Pour les résultats, utiliser la table `job_results` existante avec `(job_id, position)` comme clé/index plutôt que renvoyer en bloc tous les résultats du job. Pour les tâches, utiliser un index composite correspondant à l'ordre de tri.
- Les schémas de réponse sont explicites : ne jamais sérialiser directement un objet interne `Job` ou un `dict` de base de données.

## 6. Idempotence, concurrence et tâches asynchrones

Pour éviter de lancer deux traitements lorsqu'un client réessaie après un timeout :

- accepter `Idempotency-Key` sur `POST /api/v1/jobs`, limitée par exemple à 255 caractères ASCII imprimables, sans caractères de contrôle ;
- ne stocker que l'empreinte de cette valeur ; utiliser une contrainte unique sur `(user_id, idempotency_key_hash)` afin que la rotation d'une clé API ne permette pas de relancer accidentellement le même job ;
- réserver atomiquement une entrée `receiving` avant le parsing multipart ; une requête concurrente avec la même clé reçoit `409 idempotency_in_progress` et `Retry-After` ;
- calculer ensuite une empreinte canonique côté serveur à partir des octets de chaque fichier (SHA-256), des noms normalisés et des options normalisées ; ne pas hacher le corps multipart brut, dont la boundary peut changer ;
- même clé + même empreinte finalisée : renvoyer le job déjà créé, sans soumettre un deuxième traitement ;
- même clé + empreinte différente : `409 idempotency_conflict` ;
- si le client répète un upload terminé, le serveur doit quand même consommer et vérifier les octets reçus (dans un espace temporaire borné) pour comparer l'empreinte ; l'idempotence évite le traitement dupliqué, pas le coût réseau de la retransmission ;
- supprimer/nettoyer les réservations abandonnées et les fichiers temporaires après crash ou expiration ; durée de conservation proposée : 24 heures ;
- ne pas laisser une entrée `receiving` bloquée indéfiniment : associer un bail/lease et une récupération au démarrage.

La clé d'idempotence ne remplace ni l'authentification ni les quotas. Une clé différente ne permet pas de contourner le plafond de tâches par compte. Une erreur de validation avant création du job doit libérer proprement la réservation, tandis qu'un crash doit permettre sa récupération sans lancer deux traitements.

Le moteur actuel utilise un `ThreadPoolExecutor`, un `JobStore` qui charge son registre en mémoire depuis SQLite, ainsi que des verrous/compteurs d'upload et des réservations en mémoire. Le déploiement Docker force actuellement `uvicorn --workers 1`. Le `JobStore` marque les jobs `queued`, `running` ou `packaging` comme interrompus (`failed`) lors du redémarrage : l'historique et les résultats déjà enregistrés persistent, mais le traitement n'est pas repris automatiquement. Les fichiers restent soumis à la rétention existante. **Ne pas augmenter le nombre de workers** avant de déplacer l'état vivant, les réservations, les limiteurs fournisseurs et la file dans des composants partagés et cohérents. À l'échelle supérieure, introduire un worker dédié et un broker réellement persistant (Redis configuré avec persistance et stratégie de reprise, ou une autre file durable), avec leases, accusés de réception, reprise après crash, arrêt gracieux et politique de retry contrôlée.

## 7. Sécurité des uploads

Point critique : l'authentification et les limites doivent être appliquées **avant** que le framework ne parse le corps multipart.

Pour la nouvelle route v1, utiliser un middleware ASGI pur et testé pour les deux surfaces d'upload (web et API), plutôt que des contrôles dupliqués dépendant de l'ordre des middlewares :
1. reconnaître exactement la méthode et la route ;
2. vérifier la session + CSRF pour le navigateur, ou la clé Bearer + le scope `jobs:write` pour l'API ;
3. appliquer un limiteur IP pré-authentification (notamment pour les clés inconnues) puis les limites clé/compte après authentification ;
4. réserver un emplacement d'upload global et par compte ;
5. contrôler `Content-Length` lorsqu'il est présent et limiter le flux réel, y compris les requêtes chunked ;
6. plafonner aussi le nombre de fichiers, le nombre de champs multipart, la taille des champs, les en-têtes et le temps maximal d'envoi ;
7. seulement ensuite laisser FastAPI parser le multipart.

Un rejet en préflight doit être renvoyé avant de demander au framework de spouler le corps. La limite de flux reste obligatoire même si le reverse proxy et `Content-Length` imposent leurs propres plafonds.

Réutiliser les contrôles d'archives existants et ajouter des tests de non-régression pour :
- Zip Slip / traversal ;
- liens symboliques et chemins absolus ;
- bombes de décompression et tailles après extraction ;
- nombre de fichiers, taille cumulée et quota utilisateur/global ;
- extensions trompeuses et contenu non audio ;
- nom de fichier malformé ;
- fermeture/nettoyage des fichiers temporaires sur toute erreur.

Le type MIME fourni par le client n'est jamais une preuve que le fichier est sûr. Les limites s'appliquent aussi aux fichiers extraits et à l'archive finale. Le traitement de fichiers audio non fiables doit avoir des budgets CPU/mémoire/temps par job ; pour une instance publiquement accessible, isoler le parseur et le moteur de traitement dans un processus worker séparé de l'API HTTP afin qu'un fichier pathologique ne puisse pas faire tomber le serveur web.

## 8. Rate limiting et quotas

Ne pas se contenter de limiter les connexions. Les routes v1 doivent avoir des budgets distincts :

| Action | Limite initiale indicative |
|---|---|
| Authentification invalide | Budget par IP/source et budget global, puis par clé ID quand elle est connue |
| Lecture standard | 120/minute par clé, avec un plafond combiné par compte |
| Soumission de tâche | 5/minute par compte, en plus du plafond de tâches actives |
| Upload simultané | Réutiliser les limites globales et par compte existantes |
| Taille d'upload | Réutiliser `MAX_UPLOAD_BYTES` |
| Taille extraite | Réutiliser `MAX_EXTRACTED_BYTES` |
| Résultats | Page maximum de 100 éléments |

Une simple limite par `(key_id, IP)` n'est pas suffisante : un attaquant peut générer un identifiant de clé différent à chaque tentative. Les échecs d'authentification doivent donc consommer un budget IP et un budget global indépendants de l'existence de la clé. Derrière un reverse proxy, le budget IP n'est fiable que si les proxies de confiance sont configurés explicitement.

Ces valeurs sont des valeurs de départ à mesurer, pas des garanties de capacité. Les limites doivent être configurables, documentées et appliquées dans un stockage partagé si plusieurs processus/instances sont introduits. En cas de dépassement, renvoyer `429` et `Retry-After`.

Appliquer également les quotas de stockage, les limites de fichiers et les plafonds de tâches existants. La limite la plus restrictive s'applique.

## 9. Erreurs, observabilité et documentation

Enveloppe d'erreur stable :

```json
{
  "error": {
    "code": "insufficient_scope",
    "message": "Cette clé ne possède pas la permission requise.",
    "request_id": "..."
  }
}
```

Codes HTTP :
- `400` requête mal formée ;
- `401` clé absente, invalide, expirée ou révoquée ;
- `403` scope insuffisant ;
- `404` ressource inexistante **ou appartenant à un autre compte** ;
- `409` conflit d'idempotence ou opération non disponible ;
- `413` limites de corps/fichier dépassées ;
- `415` format non pris en charge ;
- `422` validation des paramètres ;
- `429` quota ou cadence dépassés ;
- `503` capacité temporairement indisponible ;
- `507` quota de stockage saturé.

Chaque réponse reçoit un `X-Request-ID` généré côté serveur ; ne pas réutiliser aveuglément un identifiant fourni par le client et ne jamais permettre des caractères de contrôle dans les champs journalisés. Les logs structurés peuvent contenir : request-id, route (modèle de route, pas le chemin brut), méthode, durée, code HTTP, ID de clé non secret, ID de compte pseudonymisé et ID de tâche. Les métriques ne doivent pas utiliser les IDs de compte, de clé, de job, les noms de pistes ou les filenames comme labels à forte cardinalité. Ils ne doivent jamais contenir : clés, cookies, mots de passe, contenu des paroles, fichier audio, URL de téléchargement privée ou corps multipart.

Produire un schéma OpenAPI dédié uniquement à la surface v1, idéalement depuis un routeur ou une sous-application isolée. Ne pas activer simplement `app.openapi_url` sur l'application principale : cela pourrait inclure les routes web internes. Publier un `/api/v1/openapi.json` construit depuis les seuls endpoints v1, avec les modèles publics et le schéma HTTP Bearer. Exposer Swagger/ReDoc seulement si c'est explicitement activé ; la documentation publique ne doit jamais inclure les routes internes non prévues. La documentation doit être générée depuis les schémas réellement testés, pas maintenue comme une deuxième vérité.

## 10. Contrat d'authentification et réponses d'erreur

- Une clé absente, invalide, expirée ou révoquée renvoie le même type de réponse `401`, sans détail qui facilite l'énumération ; ajouter `WWW-Authenticate: Bearer`.
- Une clé valide mais sans scope renvoie `403` avec le scope manquant indiqué de manière maîtrisée dans `WWW-Authenticate` si utile.
- Les endpoints privés n'acceptent pas les cookies web comme mécanisme de secours ; les endpoints de gestion de clés n'acceptent pas les Bearer tokens.
- Les échecs de validation et exceptions internes sont convertis vers l'enveloppe d'erreur publique ; aucun `str(exc)`, traceback ou détail de chemin local ne doit sortir dans la réponse.
- `404` masque de la même façon les tâches inexistantes et celles d'un autre propriétaire.

## 11. CORS, TLS et reverse proxy

- HTTPS obligatoire pour tout accès non local.
- Conserver le bind local par défaut et le reverse proxy HTTPS recommandé.
- CORS désactivé par défaut : les clients serveur-à-serveur n'en ont pas besoin.
- Si un client navigateur est nécessaire, autoriser une liste exacte d'origines, méthodes et en-têtes ; jamais `*` avec des credentials.
- Ne pas faire confiance à `X-Forwarded-For` ou `Forwarded` sans liste explicite de proxies de confiance. La configuration actuelle utilise le pair socket, ce qui évite l'usurpation directe mais peut regrouper tous les utilisateurs derrière le reverse proxy dans une même limite IP.
- Le reverse proxy doit imposer ses limites de taille, de timeout et de connexions ; les limites de l'application restent nécessaires.
- Ne jamais publier le port applicatif directement sur Internet sans TLS et contrôle réseau.

## 12. Confidentialité et fournisseurs externes

- Conserver le principe actuel : les fichiers audio restent sur l'instance ; seules les métadonnées strictement nécessaires sont transmises aux fournisseurs.
- Ne pas journaliser ni envoyer les paroles complètes à un système d'analytics.
- Ne pas transformer AutoLyrics en proxy ouvert permettant de faire du scraping arbitraire.
- Vérifier les conditions, quotas, règles d'attribution, conservation et redistribution de LRCLIB, LyricsDB, Lyrics.ovh et MusicBrainz avant d'augmenter le trafic ou de proposer une API multi-client.
- Afficher les sources dans les résultats lorsque c'est pertinent et conserver une politique de cache/expiration documentée.

## 13. Plan de livraison

### Phase 0 — tests et contrats
- figer les schémas v1, scopes, codes d'erreur et limites ;
- extraire le cas d'usage de soumission du handler web ;
- ajouter une suite de tests d'autorisation par propriétaire.

### Phase 1 — clés et lecture
- stockage de clés avec empreinte, expiration et révocation ;
- routes web de gestion des clés avec CSRF et ré-authentification ;
- middleware Bearer et scopes ;
- `/me`, liste/status/results/download ;
- OpenAPI v1 et exemples cURL.

### Phase 2 — création de tâches
- route d'upload v1 avec authentification avant parsing ;
- réutilisation des quotas existants ;
- idempotence persistante ;
- tests de ZIP/TAR hostiles, limites chunked, retries et concurrence.

### Phase 3 — exploitation
- limites par clé/compte/IP, request-id et métriques ;
- audit de configuration reverse proxy ;
- scans de dépendances, image Docker et secrets ;
- tests de charge sur NAS modeste ;
- runbook de sauvegarde, rotation et révocation des clés.

### Phase 4 — montée en charge (seulement si nécessaire)
- file persistante et workers séparés ;
- quotas/rate limits centralisés ;
- stratégie de reprise, retries et arrêt propre ;
- webhooks signés uniquement après validation SSRF, signature HMAC, anti-rejeu et politique de retry.

## 14. Critères d'acceptation v1

La v1 n'est pas prête tant que :
- une clé expirée/révoquée est refusée immédiatement ;
- une clé sans scope ne peut pas appeler la route ;
- aucun utilisateur ne peut lire, télécharger ou inférer l'existence des tâches d'un autre ;
- le secret d'une clé n'apparaît ni en base, ni dans les logs, ni dans les réponses ultérieures ;
- un upload anonyme ou sans scope est rejeté avant le parsing multipart ;
- les tailles chunked et décompressées sont effectivement limitées ;
- un retry avec la même clé d'idempotence ne crée pas une deuxième tâche ;
- les résultats et les erreurs ne révèlent pas les chemins locaux ou les traces internes ;
- les routes browser existantes passent toujours leurs tests ;
- `ruff`, `mypy`, `pytest`, `pip-audit` et le build Docker passent en CI.

## Références de sécurité

- [OWASP API Security Top 10 — 2023](https://owasp.org/API-Security/editions/2023/en/0x11-t10/) : contrôle d'accès objet, authentification, consommation des ressources, SSRF, configuration et consommation sûre des API tierces.
- [OWASP REST Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html) : API keys, limitation de cadence, méthodes HTTP et autorisation.
