const authPanel = document.querySelector("#auth-panel");
const authForm = document.querySelector("#auth-form");
const authSubmit = document.querySelector("#auth-submit");
const authSwitch = document.querySelector("#auth-switch");
const authError = document.querySelector("#auth-error");
const authUsername = document.querySelector("#auth-username");
const authPassword = document.querySelector("#auth-password");
const accountBar = document.querySelector("#account-bar");
const accountUsername = document.querySelector("#account-username");
const recentJobs = document.querySelector("#recent-jobs");
const recentJobsList = document.querySelector("#recent-jobs-list");
const authText = {
  en: {
    eyebrow: "YOUR PRIVATE MUSIC SPACE",
    loginTitle: "Welcome back.",
    registerTitle: "Create your account.",
    loginDescription: "Sign in to access your music and previous jobs.",
    registerDescription: "Create an account to keep your uploads, progress and result archives private.",
    username: "Username",
    password: "Password (12 characters minimum)",
    loginButton: "Sign in",
    registerButton: "Create account",
    loginSwitch: "New here? Create an account",
    registerSwitch: "Already have an account? Sign in",
    retention: "Your uploads, database records and result ZIP files are automatically deleted after 10 days.",
    historyEyebrow: "YOUR SPACE",
    historyTitle: "Recent jobs",
    refresh: "Refresh",
    empty: "No previous jobs yet. Upload your first music folder below.",
    open: "View report",
    download: "Download ZIP",
    queued: "Queued",
    running: "Running",
    packaging: "Creating ZIP",
    completed: "Ready",
    failed: "Failed",
    logout: "Sign out",
    invalid: "Unable to sign in. Check your details and try again.",
  },
  fr: {
    eyebrow: "TON ESPACE MUSICAL PRIVÉ",
    loginTitle: "Content de te revoir.",
    registerTitle: "Crée ton compte.",
    loginDescription: "Connecte-toi pour retrouver ta musique et tes traitements précédents.",
    registerDescription: "Crée un compte pour conserver tes envois, leur progression et tes archives en privé.",
    username: "Nom d'utilisateur",
    password: "Mot de passe (12 caractères minimum)",
    loginButton: "Se connecter",
    registerButton: "Créer mon compte",
    loginSwitch: "Nouveau ici ? Créer un compte",
    registerSwitch: "Tu as déjà un compte ? Se connecter",
    retention: "Tes fichiers envoyés, les données de suivi et les ZIP sont automatiquement supprimés après 10 jours.",
    historyEyebrow: "TON ESPACE",
    historyTitle: "Traitements récents",
    refresh: "Actualiser",
    empty: "Aucun traitement pour le moment. Envoie ton premier dossier musical ci-dessous.",
    open: "Voir le rapport",
    download: "Télécharger le ZIP",
    queued: "En attente",
    running: "En cours",
    packaging: "Création du ZIP",
    completed: "Prêt",
    failed: "Échec",
    logout: "Déconnexion",
    invalid: "Connexion impossible. Vérifie tes identifiants et réessaie.",
  },
};
let authMode = "login";
let currentAccount = null;

function csrfToken() {
  const part = document.cookie.split("; ").find((item) => item.startsWith("autolyrics_csrf="));
  if (!part) return "";
  try { return decodeURIComponent(part.split("=").slice(1).join("=")); } catch { return ""; }
}

function authCopy() {
  return authText[document.documentElement.lang === "fr" ? "fr" : "en"];
}

function applyAuthCopy() {
  const copy = authCopy();
  document.querySelectorAll("[data-auth-copy]").forEach((element) => {
    const key = element.dataset.authCopy;
    if (copy[key]) element.textContent = copy[key];
  });
  document.querySelector("#auth-title").textContent =
    authMode === "login" ? copy.loginTitle : copy.registerTitle;
  document.querySelector("#auth-description").textContent =
    authMode === "login" ? copy.loginDescription : copy.registerDescription;
  document.querySelector("#auth-submit").firstChild.textContent =
    authMode === "login" ? copy.loginButton + " " : copy.registerButton + " ";
  authSwitch.textContent = authMode === "login" ? copy.loginSwitch : copy.registerSwitch;
  authPassword.autocomplete = authMode === "login" ? "current-password" : "new-password";
  document.querySelector("#logout-button").textContent = copy.logout;
}

function displayAuthError(message) {
  authError.textContent = message;
  authError.hidden = !message;
}

function clearPrivateView() {
  activeJobId = null;
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;

  // Never carry one account's pending files or report into another account's session.
  selectedFiles = [];
  renderFiles();
  jobPanel.hidden = true;
  document.querySelector("#results-wrap").hidden = true;
  document.querySelector("#download-wrap").hidden = true;
  document.querySelector("#error-message").hidden = true;
  document.querySelector("#result-rows").replaceChildren();
  document.querySelector("#progress-bar").style.width = "0%";
  document.querySelector("#progress-percent").textContent = "0%";
  recentJobsList.replaceChildren();
}

function showLogin() {
  clearPrivateView();
  currentAccount = null;
  document.body.classList.remove("authenticated");
  document.body.classList.add("unauthenticated");
  authPanel.hidden = false;
  accountBar.hidden = true;
  recentJobs.hidden = true;
  displayAuthError("");
  applyAuthCopy();
}

function showAccount(user) {
  if (currentAccount?.id !== user.id) clearPrivateView();
  currentAccount = user;
  document.body.classList.remove("unauthenticated");
  document.body.classList.add("authenticated");
  authPanel.hidden = true;
  accountBar.hidden = false;
  recentJobs.hidden = false;
  accountUsername.textContent = user.username;
  applyAuthCopy();
  refreshRecentJobs();
}

async function checkSession() {
  try {
    const response = await fetch("/api/auth/me", { credentials: "same-origin" });
    if (!response.ok) {
      showLogin();
      return;
    }
    const payload = await response.json();
    showAccount(payload.user);
  } catch {
    showLogin();
  }
}

authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  displayAuthError("");
  const copy = authCopy();
  const endpoint = authMode === "login" ? "/api/auth/login" : "/api/auth/register";
  authSubmit.disabled = true;
  try {
    const response = await fetch(endpoint, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: authUsername.value, password: authPassword.value }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || copy.invalid);
    authPassword.value = "";
    showAccount(payload.user);
  } catch (error) {
    displayAuthError(error.message || copy.invalid);
  } finally {
    authSubmit.disabled = false;
  }
});

authSwitch.addEventListener("click", () => {
  authMode = authMode === "login" ? "register" : "login";
  authPassword.value = "";
  displayAuthError("");
  applyAuthCopy();
});

document.querySelector("#logout-button").addEventListener("click", async () => {
  try {
    await fetch("/api/auth/logout", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRF-Token": csrfToken() },
    });
  } finally {
    currentAccount = null;
    activeJobId = null;
    if (pollTimer) clearInterval(pollTimer);
    selectedFiles = [];
    renderFiles();
    showLogin();
  }
});

function renderRecentJobs(jobs) {
  recentJobsList.replaceChildren();
  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "recent-empty";
    empty.textContent = authCopy().empty;
    recentJobsList.append(empty);
    return;
  }

  for (const job of jobs) {
    const card = document.createElement("article");
    card.className = "recent-job";
    const top = document.createElement("div");
    top.className = "recent-job-top";
    const name = document.createElement("strong");
    name.className = "recent-job-name";
    name.textContent = job.output_filename || job.job_id;
    const state = document.createElement("span");
    state.className = "recent-job-status";
    state.textContent = authCopy()[job.status] || job.status;
    top.append(name, state);

    const meta = document.createElement("p");
    meta.className = "recent-job-meta";
    const total = Number(job.total || 0);
    const processed = Number(job.processed || 0);
    meta.textContent = processed + "/" + total + " · " + new Date(job.created_at).toLocaleString();

    const track = document.createElement("div");
    track.className = "recent-job-track";
    const fill = document.createElement("span");
    fill.style.width = Math.max(0, Math.min(100, Number(job.progress || 0))) + "%";
    track.append(fill);

    const actions = document.createElement("div");
    actions.className = "recent-job-actions";
    const view = document.createElement("button");
    view.type = "button";
    view.textContent = authCopy().open;
    view.addEventListener("click", () => openJob(job.job_id));
    actions.append(view);
    if (job.status === "completed") {
      const download = document.createElement("a");
      download.href = "/api/jobs/" + encodeURIComponent(job.job_id) + "/download";
      download.textContent = authCopy().download;
      actions.append(download);
    }
    card.append(top, meta, track, actions);
    recentJobsList.append(card);
  }
}

async function refreshRecentJobs() {
  if (!currentAccount) return;
  try {
    const response = await fetch("/api/jobs?limit=50", { credentials: "same-origin" });
    if (response.status === 401) {
      showLogin();
      return;
    }
    if (!response.ok) throw new Error("Unable to load previous jobs.");
    const payload = await response.json();
    renderRecentJobs(payload.jobs || []);
    const active = (payload.jobs || []).find((job) =>
      ["queued", "running", "packaging"].includes(job.status)
    );
    if (active && !activeJobId) openJob(active.job_id);
  } catch (error) {
    console.error(error);
  }
}

async function openJob(jobId) {
  activeJobId = jobId;
  jobPanel.hidden = false;
  document.querySelector("#download-wrap").hidden = true;
  document.querySelector("#error-message").hidden = true;
  if (pollTimer) clearInterval(pollTimer);
  pollJob();
  pollTimer = setInterval(pollJob, 2000);
  jobPanel.scrollIntoView({ behavior: "smooth", block: "start" });
}

document.querySelector("#refresh-jobs").addEventListener("click", refreshRecentJobs);
window.addEventListener("autolyrics:jobs-updated", refreshRecentJobs);
document.querySelector("#language-toggle").addEventListener("click", () => setTimeout(applyAuthCopy, 0));

showLogin();
checkSession();
