"use strict";
const config = window.siteConfig || {};
const { t } = window.siteI18n;
const clients = document.querySelectorAll("[data-client]");
const systems = document.querySelectorAll("[data-os]");
const command = document.querySelector("#install-command");
const copyButton = document.querySelector("#copy-command");
const copyStatus = document.querySelector("#copy-status");
let selectedClient = "codex";
let selectedOs = /Win/i.test((typeof navigator !== "undefined" && (navigator.platform || navigator.userAgent)) || "") ? "windows" : "unix";
let copyTimer;
let commandRevision = 0;
function resetCopy() {
  clearTimeout(copyTimer);
  copyButton.textContent = t("copyDefault");
  copyStatus.textContent = "";
}
function updateCommand() {
  commandRevision += 1;
  const fromRelease = config.installMode !== "source";
  if (fromRelease) {
    command.textContent = selectedOs === "windows"
      ? `& ([scriptblock]::Create((irm https://saygo.work/install.ps1))) --client ${selectedClient}`
      : `curl -fsSL https://saygo.work/install.sh | sh -s -- --client ${selectedClient}`;
  } else {
    const py = selectedOs === "windows" ? "py -3" : "python3";
    command.textContent = `git clone https://github.com/WilliamSkyWalker/saygo.git\ncd saygo\n${py} scripts/install_development.py`;
  }
  clients.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.client === selectedClient)));
  systems.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.os === selectedOs)));
  updateInstallText();
  resetCopy();
}
function updateInstallText() {
  const fromRelease = config.installMode !== "source";
  const osBadge = selectedOs === "windows" ? "Windows PowerShell" : "macOS / Linux / WSL";
  document.querySelector("#install-requirements").textContent = fromRelease
    ? `Python 3.10+ · ${osBadge}`
    : `Python 3.10+ · Git · ${osBadge}`;
  document.querySelector("#setup-requirements").textContent = t(fromRelease ? "setupRequirementsPypi" : "setupRequirementsSource");
  document.querySelector("#install-mode-note").textContent = t(fromRelease ? "installNotePypi" : "installNoteSource");
}
updateInstallText();
document.querySelector("#site-language").addEventListener("change", event => {
  window.siteI18n.apply(event.target.value, true);
  updateInstallText();
  updateCommand();
  updateVideoFallback();
});
updateCommand();
clients.forEach(button => button.addEventListener("click", () => {
  selectedClient = button.dataset.client;
  updateCommand();
}));
systems.forEach(button => button.addEventListener("click", () => {
  selectedOs = button.dataset.os;
  updateCommand();
}));
copyButton.addEventListener("click", async () => {
  const revision = commandRevision;
  try {
    await navigator.clipboard.writeText(command.textContent);
    if (revision !== commandRevision) return;
    copyButton.textContent = t("copied");
    copyStatus.textContent = t("copySuccess");
  } catch {
    if (revision !== commandRevision) return;
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(command);
    selection.removeAllRanges();
    selection.addRange(range);
    command.parentElement.focus();
    copyButton.textContent = t("copyManual");
    copyStatus.textContent = t("copyFallback");
  }
  clearTimeout(copyTimer);
  copyTimer = setTimeout(resetCopy, 5000);
});
document.querySelector("#year").textContent = new Date().getFullYear();
const video = document.querySelector("#video");
if (config.videoSrc) video.src = config.videoSrc;
if (config.videoPoster) video.poster = config.videoPoster;
function updateVideoFallback() {
  const link = document.querySelector("#video-error a");
  if (link) link.href = video.src;
}
updateVideoFallback();
video.addEventListener("error", () => {
  updateVideoFallback();
  document.querySelector("#video-error").hidden = false;
});
