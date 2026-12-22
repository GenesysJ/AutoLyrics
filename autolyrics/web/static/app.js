const dropZone = document.querySelector("#drop-zone");
const fileInput = document.querySelector("#file-input");
const folderInput = document.querySelector("#folder-input");
const browseButton = document.querySelector("#browse-button");
const folderButton = document.querySelector("#folder-button");
const startButton = document.querySelector("#start-button");
const fileList = document.querySelector("#file-list");
const fileItems = document.querySelector("#file-items");
const jobPanel = document.querySelector("#job-panel");
const confidenceInput = document.querySelector("#confidence");
const confidenceValue = document.querySelector("#confidence-value");
const preferenceKey = "autolyrics.preferences.v2";

const translations = {
  en: {
    localProcessing: "LOCAL PROCESSING", heroEyebrow: "A BETTER WAY TO TAG YOUR MUSIC",
    heroTitle: "Every track.<br><em>Every lyric.</em>",
    heroDescription: "Drop your music library. AutoLyrics checks your tags, searches trusted lyric catalogs, validates every match and verifies that the lyrics were actually saved into your files.",
    heroPointOne: "Smart metadata matching", heroPointTwo: "Verified tag writing", heroPointThree: "Every file returned",
    uploadEyebrow: "YOUR LIBRARY", uploadTitle: "Add your music", dropTitle: "Drop tracks, folders or archives",
    dropSubtitle: "or", browseFiles: "browse files", orChoose: "or", chooseFolder: "choose a folder",
    dropHint: "ZIP, TAR, TAR.GZ, TAR.BZ2, TAR.XZ and individual audio files", selectedFiles: "FILES SELECTED",
    clear: "Clear", settingsTitle: "PROCESSING SETTINGS", overwriteTitle: "Overwrite existing lyrics",
    overwriteHelp: "Replace lyrics already stored in the audio metadata.", syncTitle: "Prefer synchronized lyrics",
    syncHelp: "Use timed lyrics when the provider has them.", duplicateTitle: "Skip previously processed tracks",
    duplicateHelp: "Remember completed attempts and avoid processing the same song twice.",
    metadataTitle: "Enrich missing metadata", metadataHelp: "Use MusicBrainz to fill missing artist, album and soundtrack details.",
    deepMetadataTitle: "Deep credits lookup", deepMetadataHelp: "Look for composers, writers and soundtrack relationships (slower).",
    normalizeLyricsTitle: "Repair existing lyrics tags", normalizeLyricsHelp: "Normalize legacy ID3 descriptors and language codes without changing the lyrics.",
    confidenceTitle: "Minimum match confidence", confidenceHelp: "Higher values reduce incorrect matches.",
    startButton: "Enrich my music", privacyNote: "Your audio stays on this server. Files without lyrics are always returned unchanged.",
    smartMatchEyebrow: "SMART MATCHING", smartMatchTitle: "More than a title search.",
    smartMatchText: "Artist, title, album, duration and alternate title forms are compared before any lyrics are accepted.",
    tagCheckEyebrow: "TAG VERIFICATION", tagCheckTitle: "Saved means verified.",
    tagCheckText: "Each write is reopened and checked. Failed writes are rolled back instead of being reported as success.",
    archiveEyebrow: "SAFE OUTPUT", archiveTitle: "Nothing gets lost.",
    archiveText: "Every upload is included in the result archive, including unsupported files and tracks with no match.",
    preferencesNote: "Your language, theme and processing settings are saved in this browser.",
    reportEyebrow: "LIVE REPORT", jobTitle: "Working on your library", preparing: "Preparing your files…",
    statAdded: "Lyrics verified", statSkipped: "Preserved", statDuplicates: "Duplicates", statMissed: "No match",
    statErrors: "Errors", resultsEyebrow: "TRACK-BY-TRACK", resultsTitle: "Processing report",
    columnTrack: "TRACK", columnStatus: "STATUS", columnMatch: "MATCH / SOURCE",
    archiveReady: "Your archive is ready.", archiveSubtext: "All uploaded files are included, including tracks with no lyrics.",
    downloadButton: "Download result ZIP", footerText: "SMART MATCHING · VERIFIED TAG WRITES · PRIVATE BY DEFAULT",
    uploading: "Uploading your files…", uploadFailed: "The upload could not be processed.", networkError: "Network error while uploading files.",
    filesProcessed: (done, total) => `${done} of ${total} audio files processed`, uploadProgress: "Uploading files…",
    states: { queued: "QUEUED", running: "RUNNING", packaging: "PACKAGING", completed: "COMPLETED", failed: "FAILED" },
    status: {
      lyrics_added: "Lyrics embedded & verified", lyrics_added_synced: "Synced lyrics embedded & verified",
      already_has_lyrics: "Existing lyrics preserved", instrumental: "Instrumental", not_found: "No lyrics found",
      low_confidence: "Match confidence too low", duplicate: "Duplicate skipped", unsupported: "Unsupported file",
      error: "Processing error",
    },
    confidence: "confidence", source: "source", verified: "tag verified", metadata: "metadata",
    album: "album", composer: "credits", movie: "film",
    files: "files", extraFiles: (count) => `… and ${count} more files`, duplicateSelected: "Duplicate selection ignored",
  },
  fr: {
    localProcessing: "TRAITEMENT LOCAL", heroEyebrow: "UNE MEILLEURE FAÇON DE TAGUER TA MUSIQUE",
    heroTitle: "Chaque morceau.<br><em>Chaque parole.</em>",
    heroDescription: "Dépose ta bibliothèque musicale. AutoLyrics vérifie les tags, recherche dans des catalogues de paroles, valide chaque correspondance et confirme que les paroles ont bien été enregistrées dans les fichiers.",
    heroPointOne: "Correspondance intelligente", heroPointTwo: "Écriture vérifiée", heroPointThree: "Tous les fichiers restitués",
    uploadEyebrow: "TA BIBLIOTHÈQUE", uploadTitle: "Ajouter ta musique", dropTitle: "Dépose tes morceaux, dossiers ou archives",
    dropSubtitle: "ou", browseFiles: "parcourir les fichiers", orChoose: "ou", chooseFolder: "choisir un dossier",
    dropHint: "ZIP, TAR, TAR.GZ, TAR.BZ2, TAR.XZ et fichiers audio individuels", selectedFiles: "FICHIERS SÉLECTIONNÉS",
    clear: "Vider", settingsTitle: "PARAMÈTRES DE TRAITEMENT", overwriteTitle: "Remplacer les paroles existantes",
    overwriteHelp: "Remplace les paroles déjà enregistrées dans les métadonnées audio.", syncTitle: "Préférer les paroles synchronisées",
    syncHelp: "Utilise les paroles horodatées lorsqu'elles sont disponibles.", duplicateTitle: "Ignorer les morceaux déjà traités",
    duplicateHelp: "Mémorise les tentatives terminées pour éviter de retraiter le même morceau.",
    metadataTitle: "Compléter les métadonnées manquantes", metadataHelp: "Utilise MusicBrainz pour compléter artiste, album et informations de bande originale.",
    deepMetadataTitle: "Recherche approfondie des crédits", deepMetadataHelp: "Recherche les compositeurs, auteurs et liens de bandes originales (plus lent).",
    normalizeLyricsTitle: "Réparer les tags de paroles existants", normalizeLyricsHelp: "Normalise les descriptions ID3 et les codes de langue anciens sans modifier les paroles.",
    confidenceTitle: "Confiance minimale de correspondance", confidenceHelp: "Une valeur élevée limite les erreurs de correspondance.",
    startButton: "Enrichir ma musique", privacyNote: "Tes fichiers audio restent sur ce serveur. Les morceaux sans paroles sont toujours restitués sans être supprimés.",
    smartMatchEyebrow: "RECHERCHE INTELLIGENTE", smartMatchTitle: "Bien plus qu'une recherche par titre.",
    smartMatchText: "Artiste, titre, album, durée et variantes du titre sont comparés avant d'accepter des paroles.",
    tagCheckEyebrow: "VÉRIFICATION DES TAGS", tagCheckTitle: "Enregistré signifie vérifié.",
    tagCheckText: "Chaque écriture est relue et contrôlée. En cas d'échec, le fichier original est restauré.",
    archiveEyebrow: "SORTIE SÉCURISÉE", archiveTitle: "Aucun fichier perdu.",
    archiveText: "Chaque fichier envoyé se retrouve dans l'archive finale, y compris les formats non pris en charge et les morceaux sans résultat.",
    preferencesNote: "La langue, le thème et les paramètres sont mémorisés dans ce navigateur.",
    reportEyebrow: "RAPPORT EN DIRECT", jobTitle: "Traitement de ta bibliothèque", preparing: "Préparation des fichiers…",
    statAdded: "Paroles vérifiées", statSkipped: "Conservés", statDuplicates: "Doublons", statMissed: "Sans résultat",
    statErrors: "Erreurs", resultsEyebrow: "DÉTAIL PAR MORCEAU", resultsTitle: "Rapport de traitement",
    columnTrack: "MORCEAU", columnStatus: "STATUT", columnMatch: "CORRESPONDANCE / SOURCE",
    archiveReady: "Ton archive est prête.", archiveSubtext: "Tous les fichiers envoyés sont inclus, même ceux sans paroles.",
    downloadButton: "Télécharger le ZIP", footerText: "RECHERCHE INTELLIGENTE · TAGS VÉRIFIÉS · CONFIDENTIALITÉ PAR DÉFAUT",
    uploading: "Envoi des fichiers…", uploadFailed: "L'envoi n'a pas pu être traité.", networkError: "Erreur réseau pendant l'envoi des fichiers.",
    filesProcessed: (done, total) => `${done} sur ${total} fichiers audio traités`, uploadProgress: "Envoi des fichiers…",
    states: { queued: "EN ATTENTE", running: "EN COURS", packaging: "ARCHIVAGE", completed: "TERMINÉ", failed: "ÉCHEC" },
    status: {
      lyrics_added: "Paroles intégrées et vérifiées", lyrics_added_synced: "Paroles synchronisées intégrées et vérifiées",
      already_has_lyrics: "Paroles existantes conservées", instrumental: "Instrumental", not_found: "Paroles introuvables",
      low_confidence: "Correspondance trop incertaine", duplicate: "Doublon ignoré", unsupported: "Format non pris en charge",
      error: "Erreur de traitement",
    },
    confidence: "confiance", source: "source", verified: "tag vérifié", metadata: "métadonnées",
    album: "album", composer: "crédits", movie: "film",
    files: "fichiers", extraFiles: (count) => `… et ${count} autres fichiers`, duplicateSelected: "Fichier déjà sélectionné, doublon ignoré",
  },
};

let selectedFiles = [];
let activeJobId = null;
let pollTimer = null;
let currentLanguage = "en";
let currentTheme = "dark";

function loadPreferences() {
  try {
    const stored = JSON.parse(localStorage.getItem(preferenceKey) || "{}");
    currentLanguage = stored.language || (navigator.language?.toLowerCase().startsWith("fr") ? "fr" : "en");
    currentTheme = stored.theme || "dark";
    if (!translations[currentLanguage]) currentLanguage = "en";
    if (!["dark", "light"].includes(currentTheme)) currentTheme = "dark";
    return stored;
  } catch {
    return {};
  }
}

const savedPreferences = loadPreferences();

function savePreferences() {
  const preferences = {
    language: currentLanguage,
    theme: currentTheme,
    overwrite: document.querySelector("#overwrite").checked,
    preferSynced: document.querySelector("#prefer-synced").checked,
    skipDuplicates: document.querySelector("#skip-duplicates").checked,
    enrichMetadata: document.querySelector("#enrich-metadata").checked,
    deepMetadata: document.querySelector("#deep-metadata").checked,
    normalizeExistingLyrics: document.querySelector("#normalize-existing-lyrics").checked,
    minConfidence: Number(confidenceInput.value),
  };
  try { localStorage.setItem(preferenceKey, JSON.stringify(preferences)); } catch { /* Private browsing may disable storage. */ }
}

function applySavedPreferences() {
  document.querySelector("#overwrite").checked = savedPreferences.overwrite ?? false;
  document.querySelector("#prefer-synced").checked = savedPreferences.preferSynced ?? true;
  document.querySelector("#skip-duplicates").checked = savedPreferences.skipDuplicates ?? true;
  document.querySelector("#enrich-metadata").checked = savedPreferences.enrichMetadata ?? true;
  document.querySelector("#deep-metadata").checked = savedPreferences.deepMetadata ?? false;
  document.querySelector("#normalize-existing-lyrics").checked = savedPreferences.normalizeExistingLyrics ?? true;
  confidenceInput.value = String(Math.min(100, Math.max(70, savedPreferences.minConfidence ?? 86)));
  confidenceValue.value = `${confidenceInput.value}%`;
  applyTheme();
  applyLanguage();
}

function translate(key, ...args) {
  const value = translations[currentLanguage][key];
  return typeof value === "function" ? value(...args) : (value ?? key);
}

function renderTranslationMarkup(element, value) {
  element.replaceChildren();
  let emphasis = null;
  for (const token of value.split(/(<br>|<em>|<\/em>)/g)) {
    if (!token) continue;
    if (token === "<br>") {
      (emphasis || element).append(document.createElement("br"));
    } else if (token === "<em>") {
      emphasis = document.createElement("em");
      element.append(emphasis);
    } else if (token === "</em>") {
      emphasis = null;
    } else {
      (emphasis || element).append(document.createTextNode(token));
    }
  }
}

function applyLanguage() {
  document.documentElement.lang = currentLanguage;
  document.querySelectorAll("[data-i18n]").forEach((element) => {
    const value = translate(element.dataset.i18n);
    if (value.includes("<br>") || value.includes("<em>")) {
      renderTranslationMarkup(element, value);
    } else {
      element.textContent = value;
    }
  });
  document.querySelector("#language-toggle").textContent = currentLanguage === "en" ? "FR" : "EN";
  document.querySelector("#language-toggle").title = currentLanguage === "en" ? "Passer en français" : "Switch to English";
  document.querySelector("#theme-toggle").title = currentLanguage === "en" ? "Switch light / dark theme" : "Changer le thème clair / sombre";
  if (activeJobId) pollJob();
}

function applyTheme() {
  document.documentElement.dataset.theme = currentTheme;
  document.querySelector('meta[name="theme-color"]').content = currentTheme === "dark" ? "#0c111b" : "#f2f5f8";
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function relativeName(file) {
  return file.webkitRelativePath || file.name;
}

function clientFileKey(file) {
  return `${relativeName(file)}:${file.size}:${file.lastModified}`;
}

function addFiles(incoming) {
  const existing = new Set(selectedFiles.map(clientFileKey));
  let duplicates = 0;
  for (const file of incoming) {
    const key = clientFileKey(file);
    if (!existing.has(key)) {
      selectedFiles.push(file);
      existing.add(key);
    } else {
      duplicates += 1;
    }
  }
  renderFiles();
  if (duplicates > 0) setProgress(0, translate("duplicateSelected"));
}

function renderFiles() {
  fileItems.replaceChildren();
  fileList.hidden = selectedFiles.length === 0;
  startButton.disabled = selectedFiles.length === 0;
  document.querySelector("#selected-count").textContent = selectedFiles.length;
  selectedFiles.slice(0, 100).forEach((file) => {
    const row = document.createElement("div");
    row.className = "file-item";
    const icon = document.createElement("span");
    icon.className = "file-type-icon";
    icon.textContent = file.name.toLowerCase().endsWith(".zip") ? "▤" : "♫";
    const name = document.createElement("span");
    name.className = "file-name";
    name.textContent = relativeName(file);
    const size = document.createElement("span");
    size.className = "file-size";
    size.textContent = formatBytes(file.size);
    row.append(icon, name, size);
    fileItems.append(row);
  });
  if (selectedFiles.length > 100) {
    const extra = document.createElement("div");
    extra.className = "file-more";
    extra.textContent = translate("extraFiles", selectedFiles.length - 100);
    fileItems.append(extra);
  }
}

browseButton.addEventListener("click", (event) => { event.stopPropagation(); fileInput.click(); });
folderButton.addEventListener("click", (event) => { event.stopPropagation(); folderInput.click(); });
dropZone.addEventListener("click", (event) => {
  if (event.target.closest("button")) return;
  fileInput.click();
});
dropZone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); fileInput.click(); }
});
fileInput.addEventListener("change", () => { addFiles(Array.from(fileInput.files || [])); fileInput.value = ""; });
folderInput.addEventListener("change", () => { addFiles(Array.from(folderInput.files || [])); folderInput.value = ""; });
dropZone.addEventListener("dragover", (event) => { event.preventDefault(); dropZone.classList.add("drag-over"); });
for (const eventName of ["dragleave", "dragend", "drop"]) {
  dropZone.addEventListener(eventName, () => dropZone.classList.remove("drag-over"));
}
dropZone.addEventListener("drop", (event) => { event.preventDefault(); addFiles(Array.from(event.dataTransfer?.files || [])); });
document.querySelector("#clear-files").addEventListener("click", () => {
  selectedFiles = [];
  renderFiles();
});

for (const input of document.querySelectorAll("#overwrite, #prefer-synced, #skip-duplicates, #enrich-metadata, #deep-metadata, #normalize-existing-lyrics")) {
  input.addEventListener("change", savePreferences);
}
confidenceInput.addEventListener("input", () => { confidenceValue.value = `${confidenceInput.value}%`; savePreferences(); });
document.querySelector("#language-toggle").addEventListener("click", () => {
  currentLanguage = currentLanguage === "en" ? "fr" : "en";
  applyLanguage();
  savePreferences();
});
document.querySelector("#theme-toggle").addEventListener("click", () => {
  currentTheme = currentTheme === "dark" ? "light" : "dark";
  applyTheme();
  savePreferences();
});

function setProgress(percent, label) {
  const safePercent = Math.max(0, Math.min(100, percent));
  document.querySelector("#progress-bar").style.width = `${safePercent}%`;
  document.querySelector("#progress-percent").textContent = `${safePercent}%`;
  document.querySelector("#progress-label").textContent = label;
}

function statusPresentation(status) {
  const good = ["lyrics_added", "lyrics_added_synced", "already_has_lyrics", "instrumental"];
  const bad = ["error", "unsupported"];
  const tone = good.includes(status) ? "good" : bad.includes(status) ? "bad" : "warn";
  return { label: translations[currentLanguage].status[status] || status.replaceAll("_", " "), tone };
}

function showResults(results) {
  const wrap = document.querySelector("#results-wrap");
  const rows = document.querySelector("#result-rows");
  rows.replaceChildren();
  if (!results?.length) { wrap.hidden = true; return; }
  wrap.hidden = false;
  document.querySelector("#result-count").textContent = `${results.length} ${translate("files")}`;
  for (const result of results) {
    const row = document.createElement("tr");
    const fileCell = document.createElement("td");
    fileCell.textContent = result.filename;
    fileCell.title = result.message || result.filename;

    const statusCell = document.createElement("td");
    const status = document.createElement("span");
    const presentation = statusPresentation(result.status);
    status.className = `result-status ${presentation.tone}`;
    status.textContent = presentation.label;
    statusCell.append(status);

    const matchCell = document.createElement("td");
    const matchName = result.matched_artist && result.matched_title
      ? `${result.matched_artist} — ${result.matched_title}`
      : result.source || "—";
    const main = document.createElement("span");
    main.className = "match-main";
    main.textContent = matchName;
    const details = [];
    if (result.confidence != null) details.push(`${result.confidence.toFixed(1)}% ${translate("confidence")}`);
    if (result.source) details.push(result.source);
    if (result.verified_tag && result.verification_passed) details.push(`${translate("verified")}: ${result.verified_tag}`);
    if (result.metadata_source && result.metadata_source !== "file tags") details.push(`${translate("metadata")}: ${result.metadata_source}`);
    if (result.matched_album) details.push(`${translate("album")}: ${result.matched_album}`);
    if (result.composer) details.push(`${translate("composer")}: ${result.composer}`);
    if (result.movie_title) details.push(`${translate("movie")}: ${result.movie_title}`);
    const sub = document.createElement("small");
    sub.className = "match-sub";
    sub.textContent = details.join(" · ");
    matchCell.append(main, sub);
    row.append(fileCell, statusCell, matchCell);
    rows.append(row);
  }
}

function updateJob(job) {
  const labels = translations[currentLanguage].states;
  document.querySelector("#job-state").textContent = labels[job.status] || job.status.toUpperCase();
  document.querySelector("#job-title").textContent = job.status === "completed"
    ? translate("archiveReady")
    : job.status === "failed" ? (currentLanguage === "fr" ? "Le traitement a échoué" : "Processing failed") : translate("jobTitle");
  const progress = job.total ? Math.round((job.processed / job.total) * 100) : (job.status === "completed" ? 100 : 0);
  const progressLabel = job.total ? translate("filesProcessed", job.processed, job.total) : (job.phase || translate("preparing"));
  setProgress(progress, progressLabel);
  document.querySelector("#stat-added").textContent = job.added ?? 0;
  document.querySelector("#stat-skipped").textContent = job.skipped ?? 0;
  document.querySelector("#stat-duplicates").textContent = job.duplicates ?? 0;
  document.querySelector("#stat-missed").textContent = job.not_found ?? 0;
  document.querySelector("#stat-errors").textContent = job.errors ?? 0;
  showResults(job.results || []);

  const downloadWrap = document.querySelector("#download-wrap");
  const errorMessage = document.querySelector("#error-message");
  if (job.status === "completed") {
    downloadWrap.hidden = false;
    document.querySelector("#download-link").href = `/api/jobs/${activeJobId}/download`;
    errorMessage.hidden = true;
    startButton.disabled = selectedFiles.length === 0;
    clearInterval(pollTimer);
  } else if (job.status === "failed") {
    errorMessage.textContent = job.error_message || translate("uploadFailed");
    errorMessage.hidden = false;
    clearInterval(pollTimer);
    startButton.disabled = selectedFiles.length === 0;
  }
}

function pollJob() {
  const requestedJobId = activeJobId;
  if (!requestedJobId) return;

  fetch(`/api/jobs/${encodeURIComponent(requestedJobId)}`)
    .then((response) => {
      if (!response.ok) throw new Error("Unable to read job status.");
      return response.json();
    })
    .then(async (job) => {
      // Ignore late responses after the account or selected job has changed.
      if (activeJobId !== requestedJobId) return;
      if (["completed", "failed"].includes(job.status)) {
        const resultsResponse = await fetch(
          `/api/jobs/${encodeURIComponent(requestedJobId)}/results`,
        );
        if (activeJobId !== requestedJobId) return;
        if (resultsResponse.ok) {
          job.results = (await resultsResponse.json()).results || [];
        }
      }
      if (activeJobId !== requestedJobId) return;
      updateJob(job);
      if (["completed", "failed"].includes(job.status)) {
        window.dispatchEvent(new Event("autolyrics:jobs-updated"));
      }
    })
    .catch((error) => {
      if (activeJobId !== requestedJobId) return;
      document.querySelector("#error-message").textContent = error.message;
      document.querySelector("#error-message").hidden = false;
      if (pollTimer) clearInterval(pollTimer);
    });
}

function startJob() {
  if (!selectedFiles.length) return;
  const formData = new FormData();
  for (const file of selectedFiles) formData.append("files", file, relativeName(file));
  formData.append("overwrite", String(document.querySelector("#overwrite").checked));
  formData.append("prefer_synced", String(document.querySelector("#prefer-synced").checked));
  formData.append("min_confidence", confidenceInput.value);
  formData.append("skip_duplicates", String(document.querySelector("#skip-duplicates").checked));
  formData.append("enrich_metadata", String(document.querySelector("#enrich-metadata").checked));
  formData.append("deep_metadata", String(document.querySelector("#deep-metadata").checked));
  formData.append("normalize_existing_lyrics", String(document.querySelector("#normalize-existing-lyrics").checked));

  jobPanel.hidden = false;
  document.querySelector("#download-wrap").hidden = true;
  document.querySelector("#error-message").hidden = true;
  document.querySelector("#result-rows").replaceChildren();
  document.querySelector("#results-wrap").hidden = true;
  document.querySelector("#job-state").textContent = currentLanguage === "fr" ? "ENVOI" : "UPLOADING";
  document.querySelector("#job-title").textContent = translate("uploading");
  setProgress(0, translate("uploading"));
  startButton.disabled = true;
  jobPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  savePreferences();

  const request = new XMLHttpRequest();
  request.open("POST", "/api/jobs");
  const csrfPart = document.cookie.split("; ").find((item) => item.startsWith("autolyrics_csrf="));
  request.setRequestHeader("X-CSRF-Token", csrfPart ? decodeURIComponent(csrfPart.split("=").slice(1).join("=")) : "");
  request.upload.addEventListener("progress", (event) => {
    if (event.lengthComputable) setProgress(Math.round((event.loaded / event.total) * 100), translate("uploadProgress"));
  });
  request.addEventListener("load", () => {
    if (request.status < 200 || request.status >= 300) {
      let message = translate("uploadFailed");
      try { message = JSON.parse(request.responseText).detail || message; } catch { /* Keep fallback. */ }
      document.querySelector("#error-message").textContent = message;
      document.querySelector("#error-message").hidden = false;
      document.querySelector("#job-state").textContent = translations[currentLanguage].states.failed;
      startButton.disabled = selectedFiles.length === 0;
      return;
    }
    const payload = JSON.parse(request.responseText);
    activeJobId = payload.job_id;
    document.querySelector("#job-title").textContent = translate("jobTitle");
    pollTimer = setInterval(pollJob, 2000);
    pollJob();
  });
  request.addEventListener("error", () => {
    document.querySelector("#error-message").textContent = translate("networkError");
    document.querySelector("#error-message").hidden = false;
    startButton.disabled = selectedFiles.length === 0;
  });
  request.send(formData);
}

startButton.addEventListener("click", startJob);
applySavedPreferences();
renderFiles();
