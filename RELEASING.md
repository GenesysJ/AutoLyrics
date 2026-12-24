# Publier une version

AutoLyrics utilise des tags de version au format **Semantic Versioning**, sans préfixe `v` : `MAJOR.MINOR.PATCH`.

Exemples acceptés : `1.0.0`, `1.2.3`, `2.4.1`.

## Créer une version

Crée le tag sur un commit déjà intégré à `main` :

```bash
git switch main
git pull --ff-only
git tag -a 2.4.1 -m "AutoLyrics 2.4.1"
git push origin 2.4.1
```

Le workflow **Publish Docker image** exécute d'abord la CI complète, puis :

1. construit les images pour `linux/amd64` et `linux/arm64` ;
2. publie `ghcr.io/genesysj/autolyrics:2.4.1`, `latest` et `sha-<commit>` ;
3. ajoute la provenance de build et un SBOM ;
4. crée une GitHub Release avec les notes générées automatiquement.

Une publication déclenchée par un tag non conforme au format `1.2.3` est rejetée. Une release déjà existante n'est pas écrasée.

Les builds effectués après un push sur `main` publient `latest` et le tag SHA. Ils ne créent pas de GitHub Release.

Suivi : [GitHub Actions](https://github.com/GenesysJ/AutoLyrics/actions) · [Releases](https://github.com/GenesysJ/AutoLyrics/releases) · [Package GHCR](https://github.com/GenesysJ/AutoLyrics/pkgs/container/autolyrics)

## Utiliser une image

Dernière version publiée :

```bash
docker pull ghcr.io/genesysj/autolyrics:latest
```

Version précise :

```bash
docker pull ghcr.io/genesysj/autolyrics:2.4.1
```

Avec Docker Compose, définis `AUTOLYRICS_IMAGE_TAG` avant `pull` et `up` :

```bash
AUTOLYRICS_IMAGE_TAG=2.4.1 docker compose pull
AUTOLYRICS_IMAGE_TAG=2.4.1 docker compose up -d --no-build
```

Privilégie un tag de version pour un déploiement reproductible. `latest` est un alias mobile actualisé après chaque publication réussie sur `main` ou un tag de version.
