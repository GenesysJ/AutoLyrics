# Contribuer à AutoLyrics

## Préparer l'environnement

AutoLyrics demande Python 3.12 ou une version plus récente.

\`\`\`bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
\`\`\`

Sous Windows PowerShell, active l'environnement avec :

\`\`\`powershell
.venv\Scripts\Activate.ps1
\`\`\`

## Vérifications avant un commit

Lance les contrôles suivants avant de proposer une modification :

\`\`\`bash
ruff check .
ruff format --check .
mypy autolyrics
pytest --cov=autolyrics --cov-report=term-missing
node --check autolyrics/web/static/app.js
\`\`\`

## Commits

Utilise des messages courts et explicites, de préférence au format :

- \`feat:\` nouvelle fonctionnalité
- \`fix:\` correction d'un bug
- \`refactor:\` réorganisation sans changement fonctionnel
- \`docs:\` documentation
- \`test:\` tests
- \`ci:\` automatisation et intégration continue
- \`build:\` Docker, dépendances et packaging

Chaque commit doit correspondre à un changement cohérent.
