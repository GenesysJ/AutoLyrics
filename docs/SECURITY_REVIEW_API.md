# Revue de sécurité — AutoLyrics et future API v1

> Revue statique du dépôt, effectuée à partir du code sur `main` au commit `6cc8bcc9de427951b8b4bd1cc9ead6f291a8dec4`.
>
> Ce document n'est pas un audit de pénétration et ne prouve pas qu'une instance déployée est exposée ou vulnérable. Il distingue les contrôles visibles dans le code des risques d'architecture à traiter avant ouverture d'une API développeur.

## Synthèse

Le projet a déjà de bons fondamentaux pour une application auto-hébergée : Argon2id, sessions opaques dont seule l'empreinte est stockée, CSRF, vérification d'origine, contrôle de propriété des tâches, plafonds d'upload/stockage, protections d'archives et conteneur Docker non privilégié.

Le risque principal n'est donc pas de remplacer toute la sécurité existante. Il est d'ajouter une deuxième surface d'authentification et d'exposition sans oublier les contrôles aujourd'hui spécialisés pour le navigateur, notamment le contrôle des corps multipart avant parsing.

## Contrôles confirmés dans le code

| Domaine | Contrôle observé |
|---|---|
| Mots de passe | Hash Argon2id |
| Sessions | Jeton aléatoire ; seule son empreinte est enregistrée |
| Cookies | Session HttpOnly, SameSite=Lax, Secure configurable |
| CSRF | Jeton dédié, vérifié avec comparaison en temps constant |
| Origine | Contrôle Origin/Host et rejet des requêtes cross-site |
| Accès aux tâches | `JobStore.get(job_id, user_id)` vérifie la propriété |
| Stockage | Répertoire de données privé, bases SQLite en permissions restrictives |
| Uploads | Limites de corps réelles, y compris les requêtes chunked, pour la route web actuelle |
| Archives | Limites d'extraction et tests de Zip Slip |
| Quotas | Taille utilisateur/globale, concurrence des tâches et uploads |
| Headers | CSP, nosniff, anti-framing, Referrer-Policy et no-store pour `/api/*` |
| Docker | UID/GID non privilégié, FS en lecture seule, capabilities supprimées, no-new-privileges, limites CPU/mémoire/PID |
| CI | Ruff, formatage, mypy strict, pytest, vérification JavaScript, pip-audit et build Docker |

## Points à traiter avant l'ouverture de l'API publique

### P0 — Bloquants de conception

#### 1. Créer une authentification machine dédiée

Les routes actuelles utilisent une session cookie et CSRF. Ne pas demander aux intégrateurs de partager un cookie navigateur ou un mot de passe.

À faire :
- clé Bearer opaque à haute entropie ;
- empreinte stockée, secret visible une seule fois ;
- expiration et révocation ;
- scopes vérifiés à chaque route ;
- limitation du nombre de clés et possibilité de rotation ;
- aucune clé dans les URLs ;
- redaction systématique des en-têtes sensibles dans les logs.

#### 2. Pré-authentifier les uploads v1

Le middleware de limite de corps et le middleware HTTP de sécurité traitent actuellement explicitement `/api/jobs`. Une nouvelle route `/api/v1/jobs` ne doit pas contourner ces protections.

À faire avant toute lecture multipart :
- valider la clé Bearer ;
- vérifier `jobs:write` ;
- appliquer limite réelle de flux et `Content-Length` ;
- réserver un slot d'upload par utilisateur et global ;
- seulement ensuite parser la requête.

Tester également les corps chunked sans `Content-Length`. Une simple validation Pydantic dans le handler arrive trop tard pour protéger le parsing multipart.

#### 3. Garantir l'isolation des objets

Le contrôle actuel du propriétaire dans `JobStore.get` est une bonne base. Toutes les nouvelles routes doivent conserver le même principe, y compris les routes de téléchargement, résultats, exports et éventuels webhooks.

Réponse volontairement identique `404` pour une tâche inexistante et une tâche appartenant à un autre compte. Ne jamais renvoyer les chemins du workspace, les données d'un autre compte ou les objets internes complets.

#### 4. Ajouter une vraie limite de débit API

Les limites visibles actuellement visent surtout les connexions et inscriptions. Une API exposée nécessite des budgets par clé et par compte, ainsi que des limites spécifiques aux opérations coûteuses : upload, traitement, génération ZIP et lecture des résultats.

Retourner `429` et `Retry-After`. Les plafonds doivent être partagés et atomiques si plusieurs processus sont un jour introduits.

#### 5. Gérer les retries sans doublons

Une requête de création peut réussir côté serveur alors que le client expire avant de recevoir la réponse. Sans idempotence persistante, un retry peut lancer un deuxième traitement coûteux.

Ajouter `Idempotency-Key`, empreinte du payload/options, association persistante au job et conflit `409` lorsque la même clé est réutilisée avec un contenu différent.

### P1 — Avant une exposition Internet durable

#### 6. Inscription ouverte par défaut

La configuration actuelle autorise l'inscription par défaut (`ALLOW_REGISTRATION=true`). C'est pratique sur un LAN personnel ; pour une instance publiquement accessible, préférer une inscription désactivée après bootstrap, ou un mécanisme d'invitation contrôlé.

La limite actuelle d'inscription par adresse IP ne remplace pas une politique d'accès.

#### 7. Reverse proxy et adresse client

`_client_ip` utilise le pair socket et ignore volontairement les en-têtes transférés non fiables : c'est une bonne protection contre l'usurpation directe de `X-Forwarded-For`.

Derrière un reverse proxy, le pair socket peut toutefois être l'adresse du proxy pour tous les utilisateurs. Si une limite IP plus précise devient nécessaire, définir explicitement les CIDR des proxies de confiance et n'accepter leurs en-têtes qu'à ces adresses. Ne jamais faire confiance aux en-têtes transférés venant d'Internet.

#### 8. Modèle mono-processus

Le Dockerfile lance actuellement Uvicorn avec un seul worker. Le `JobStore` conserve un registre en mémoire, et les réservations d'uploads/tâches utilisent des verrous et compteurs locaux au processus.

Ne pas passer à plusieurs workers ou plusieurs réplicas en changeant simplement `--workers`. Il faut d'abord une file de tâches durable, des réservations atomiques partagées et un état de job cohérent entre processus.

#### 9. Redirections et réponses des fournisseurs

Les trois clients HTTP des fournisseurs de paroles (`LRCLIB`, `LyricsDB`, `Lyrics.ovh`) sont configurés avec `follow_redirects=True`. C'est un point concret à revoir avant d'exposer davantage de fonctionnalités : une redirection fournie par un service tiers élargit les destinations auxquelles le serveur accepte d'émettre des requêtes.

À faire :
- désactiver le suivi automatique par défaut ;
- si un fournisseur exige des redirections, les traiter explicitement avec un nombre de sauts limité, HTTPS obligatoire et une allowlist stricte de noms d'hôtes ;
- refuser les redirections vers les IP privées, loopback, link-local, adresses de métadonnées cloud et toute destination hors allowlist ;
- vérifier qu'aucun en-tête spécifique au fournisseur (par exemple une clé LRCLIB) ne peut fuiter lors d'une redirection inter-origine ;
- plafonner les octets lus pour chaque réponse externe et vérifier le type de contenu attendu avant parsing JSON/texte ;
- conserver des timeouts explicites et ajouter des tests simulant des redirections vers localhost, une origine non autorisée, une rétrogradation HTTPS→HTTP, une boucle et une réponse surdimensionnée.

Le fait que les URL de base soient fixes réduit le contrôle direct de l'utilisateur, mais ne rend pas les redirections externes sûres par elles-mêmes. Cette recommandation vise le risque OWASP de consommation non sûre d'API tierces et de SSRF indirecte.

#### 10. Inspections et journaux

- Ajouter un identifiant de requête serveur propagé dans les réponses et logs.
- Ne pas journaliser Authorization, Cookie, CSRF, mots de passe, contenu des paroles ou corps multipart.
- Journaliser les événements de cycle de vie des clés (création/révocation/expiration) avec un identifiant non secret.
- Prévoir des alertes sur les pics de 401/403/429, erreurs fournisseurs, temps de traitement et stockage presque plein.

#### 11. Contrat de réponse public

Ne pas exposer directement `JobStore.as_dict()` ni sérialiser les modèles internes sans whitelist. Définir des schémas publics : les champs exposés doivent être délibérés, documentés et testés.

Garder `Cache-Control: no-store` pour les données privées et les téléchargements. Ajouter des erreurs normalisées qui ne révèlent aucune trace ni détail système.

#### 12. Documentation et inventaire

FastAPI est initialisé avec `docs_url=None`, `redoc_url=None` et `openapi_url=None`. C'est un choix raisonnable pour l'interface actuelle ; l'API v1 doit toutefois disposer d'un OpenAPI dédié et à jour, sans exposer involontairement les routes internes.

Pas de CORS par défaut. Si un client navigateur est officiellement pris en charge, ajouter une allowlist d'origines exacte, méthodes et en-têtes.

#### 13. Durcissement de la chaîne logicielle

La CI effectue déjà `pip-audit` et le build Docker, et les Actions visibles sont épinglées par SHA. Améliorations possibles :
- scan de l'image finale (Trivy ou équivalent) ;
- génération d'un SBOM ;
- scan de secrets ;
- CodeQL ou analyse statique sécurité ;
- pin de l'image de base par digest pour des builds reproductibles ;
- politique de mise à jour et de traitement des CVE documentée.

Ces outils doivent compléter, et non remplacer, les tests de sécurité fonctionnels.

## Matrice de tests de sécurité à ajouter

| Test | Résultat attendu |
|---|---|
| Clé absente ou malformée | 401 |
| Clé expirée ou révoquée | 401 |
| Clé valide sans scope nécessaire | 403 |
| Clé de A sur une tâche de B | 404 |
| Clé avec `jobs:read` sur une création | 403 |
| Secret recherché dans SQLite | absent |
| Secret recherché dans les logs | absent |
| Upload sans auth avec multipart malformé | 401 avant parsing |
| Upload sans scope `jobs:write` | 403 avant parsing |
| Corps chunked trop volumineux | 413 |
| Archive avec traversal | rejet, aucun fichier hors workspace |
| Archive décompressée trop volumineuse | rejet contrôlé |
| Même idempotency key + même payload | même job |
| Même idempotency key + payload différent | 409 |
| Téléchargement d'un job non terminé | 409 |
| Appel à une route privée sans scope | refus |
| Session web + requête cross-origin | protections CSRF existantes maintenues |
| Plusieurs appels concurrents dépassant le quota | plafond respecté atomiquement |

## Évaluation par rapport aux risques OWASP API

La conception v1 doit explicitement couvrir les catégories OWASP API Security Top 10 2023 les plus pertinentes pour AutoLyrics :
- API1 — Broken Object Level Authorization : propriété de chaque tâche et de chaque archive ;
- API2 — Broken Authentication : secrets à haute entropie, expiration, révocation et scopes ;
- API3 — Broken Object Property Level Authorization : schémas publics à liste blanche ;
- API4 — Unrestricted Resource Consumption : upload, extraction, stockage, débit et file ;
- API5 — Broken Function Level Authorization : scopes contrôlés sur chaque opération ;
- API7 — SSRF : ne pas accepter d'URL arbitraire comme source audio ni comme cible de callback ;
- API8/API9 — configuration et inventaire : OpenAPI v1, CORS explicite, versions et surface d'exposition ;
- API10 — Unsafe Consumption of APIs : validation des réponses des fournisseurs, délais, budgets, gestion des redirections et données tierces non fiables.

Références :
- [OWASP API Security Top 10 — 2023](https://owasp.org/API-Security/editions/2023/en/0x11-t10/)
- [OWASP REST Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html)
- [OWASP API10 — Unsafe Consumption of APIs](https://owasp.org/www-project-api-security/)
