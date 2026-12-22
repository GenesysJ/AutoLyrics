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

let selectedFiles = [];
let activeJobId = null;
let pollTimer = null;

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function relativeName(file) {
  return file.webkitRelativePath || file.name;
}

function addFiles(incoming) {
  const existing = new Set(selectedFiles.map((file) => `${relativeName(file)}:${file.size}:${file.lastModified}`));
  for (const file of incoming) {
    const key = `${relativeName(file)}:${file.size}:${file.lastModified}`;
    if (!existing.has(key)) {
      selectedFiles.push(file);
      existing.add(key);
    }
  }
  renderFiles();
}

function renderFiles() {
  fileItems.replaceChildren();
  fileList.hidden = selectedFiles.length === 0;
  startButton.disabled = selectedFiles.length === 0;
  selectedFiles.slice(0, 100).forEach((file) => {
    const row = document.createElement("div");
    row.className = "file-item";
    const mark = document.createElement("span");
    mark.textContent = "♫";
    const name = document.createElement("span");
    name.className = "file-name";
    name.textContent = relativeName(file);
    const size = document.createElement("span");
    size.className = "file-count";
    size.textContent = formatBytes(file.size);
    row.append(mark, name, size);
    fileItems.append(row);
  });
  if (selectedFiles.length > 100) {
    const extra = document.createElement("div");
    extra.className = "file-item";
    extra.textContent = `… and ${selectedFiles.length - 100} more files`;
    fileItems.append(extra);
  }
}

browseButton.addEventListener("click", (event) => {
  event.stopPropagation();
  fileInput.click();
});

folderButton.addEventListener("click", (event) => {
  event.stopPropagation();
  folderInput.click();
});

dropZone.addEventListener("click", (event) => {
  if (event.target === browseButton) return;
  fileInput.click();
});

dropZone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    fileInput.click();
  }
});

fileInput.addEventListener("change", () => addFiles(Array.from(fileInput.files || [])));
folderInput.addEventListener("change", () => addFiles(Array.from(folderInput.files || [])));

dropZone.addEventListener("dragover", (event) => {
  event.preventDefault();
  dropZone.classList.add("drag-over");
});
for (const eventName of ["dragleave", "dragend", "drop"]) {
  dropZone.addEventListener(eventName, () => dropZone.classList.remove("drag-over"));
}
dropZone.addEventListener("drop", (event) => {
  event.preventDefault();
  addFiles(Array.from(event.dataTransfer?.files || []));
});

document.querySelector("#clear-files").addEventListener("click", () => {
  selectedFiles = [];
  fileInput.value = "";
  folderInput.value = "";
  renderFiles();
});

confidenceInput.addEventListener("input", () => {
  confidenceValue.value = `${confidenceInput.value}%`;
});

startButton.addEventListener("click", () => {
  if (!selectedFiles.length) return;
  startJob();
});

function setProgress(percent, label) {
  const safePercent = Math.max(0, Math.min(100, percent));
  document.querySelector("#progress-bar").style.width = `${safePercent}%`;
  document.querySelector("#progress-percent").textContent = `${safePercent}%`;
  document.querySelector("#progress-label").textContent = label;
}

function showResults(results) {
  const wrap = document.querySelector("#results-wrap");
  const rows = document.querySelector("#result-rows");
  rows.replaceChildren();
  if (!results?.length) {
    wrap.hidden = true;
    return;
  }
  wrap.hidden = false;
  document.querySelector("#result-count").textContent = `${results.length} files`;
  for (const result of results) {
    const row = document.createElement("tr");
    const fileCell = document.createElement("td");
    fileCell.textContent = result.filename;
    const statusCell = document.createElement("td");
    statusCell.textContent = result.status.replaceAll("_", " ");
    statusCell.className = ["lyrics_added", "lyrics_added_synced"].includes(result.status)
      ? "result-ok"
      : ["error", "unsupported"].includes(result.status) ? "result-error" : "result-warn";
    const matchCell = document.createElement("td");
    const score = result.confidence == null ? "" : ` · ${result.confidence.toFixed(1)}%`;
    const matchName = result.matched_artist && result.matched_title
      ? `${result.matched_artist} — ${result.matched_title}`
      : result.source || "—";
    matchCell.textContent = `${matchName}${score}`;
    row.append(fileCell, statusCell, matchCell);
    rows.append(row);
  }
}

function updateJob(job) {
  const labels = {
    queued: "QUEUED",
    running: "RUNNING",
    packaging: "PACKAGING",
    completed: "COMPLETED",
    failed: "FAILED",
  };
  document.querySelector("#job-state").textContent = labels[job.status] || job.status.toUpperCase();
  document.querySelector("#job-title").textContent = job.status === "completed"
    ? "Your library is ready"
    : job.status === "failed" ? "Something went wrong" : "Working on your library";
  const progress = job.total ? Math.round((job.processed / job.total) * 100) : (job.status === "completed" ? 100 : 0);
  setProgress(progress, job.total ? `${job.processed} of ${job.total} audio files processed` : job.phase);
  document.querySelector("#stat-added").textContent = job.added ?? 0;
  document.querySelector("#stat-skipped").textContent = job.skipped ?? 0;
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
    errorMessage.textContent = job.error_message || "The job failed.";
    errorMessage.hidden = false;
    clearInterval(pollTimer);
  }
}

function pollJob() {
  fetch(`/api/jobs/${activeJobId}`)
    .then((response) => {
      if (!response.ok) throw new Error("Unable to read job status.");
      return response.json();
    })
    .then(updateJob)
    .catch((error) => {
      document.querySelector("#error-message").textContent = error.message;
      document.querySelector("#error-message").hidden = false;
      clearInterval(pollTimer);
    });
}

function startJob() {
  const formData = new FormData();
  for (const file of selectedFiles) {
    formData.append("files", file, relativeName(file));
  }
  formData.append("overwrite", String(document.querySelector("#overwrite").checked));
  formData.append("prefer_synced", String(document.querySelector("#prefer-synced").checked));
  formData.append("min_confidence", confidenceInput.value);

  jobPanel.hidden = false;
  document.querySelector("#download-wrap").hidden = true;
  document.querySelector("#error-message").hidden = true;
  document.querySelector("#result-rows").replaceChildren();
  document.querySelector("#results-wrap").hidden = true;
  document.querySelector("#job-state").textContent = "UPLOADING";
  document.querySelector("#job-title").textContent = "Uploading your files";
  setProgress(0, "Sending files to the server…");
  startButton.disabled = true;
  jobPanel.scrollIntoView({ behavior: "smooth", block: "start" });

  const request = new XMLHttpRequest();
  request.open("POST", "/api/jobs");
  request.upload.addEventListener("progress", (event) => {
    if (event.lengthComputable) {
      setProgress(Math.round((event.loaded / event.total) * 100), "Uploading files…");
    }
  });
  request.addEventListener("load", () => {
    if (request.status < 200 || request.status >= 300) {
      let message = "The upload could not be processed.";
      try { message = JSON.parse(request.responseText).detail || message; } catch { /* Keep fallback. */ }
      document.querySelector("#error-message").textContent = message;
      document.querySelector("#error-message").hidden = false;
      document.querySelector("#job-state").textContent = "FAILED";
      startButton.disabled = selectedFiles.length === 0;
      return;
    }
    const payload = JSON.parse(request.responseText);
    activeJobId = payload.job_id;
    document.querySelector("#job-title").textContent = "Working on your library";
    pollTimer = setInterval(pollJob, 1200);
    pollJob();
  });
  request.addEventListener("error", () => {
    document.querySelector("#error-message").textContent = "Network error while uploading files.";
    document.querySelector("#error-message").hidden = false;
    startButton.disabled = selectedFiles.length === 0;
  });
  request.send(formData);
}
