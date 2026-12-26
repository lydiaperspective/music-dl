const {ipcRenderer} = require("electron");
window.addEventListener("DOMContentLoaded", () => {
  document.documentElement.dataset.desktop = "true";
  document.querySelector("h1").textContent = document.title = "Music DL";
  const button = document.createElement("button");
  button.id = "desktopSettings";
  button.className = "ghost small";
  button.textContent = "Settings";
  button.onclick = () => ipcRenderer.send("settings");
  document.querySelector("header").append(button);
  document.querySelector("#browserOpen").remove();
  document.querySelector("#browserBox b").textContent = "Local Firefox / Waterfox profile";
  document.querySelector("#browserBox p").textContent = "Import from the profile selected in Settings.";
  document.querySelector("#browserImport").textContent = "Import cookies";
});
