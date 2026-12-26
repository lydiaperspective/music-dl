const {ipcRenderer} = require("electron");
window.addEventListener("DOMContentLoaded", async () => {
  const error = document.getElementById("error");
  const {values, recovery} = await ipcRenderer.invoke("values");
  if (recovery) error.textContent = "Saved settings unavailable. Using defaults until you save.";
  const fields = [...document.querySelectorAll("input,select")];
  for (const field of fields) field.value = values[field.id];
  for (const button of document.querySelectorAll("div > button")) {
    button.onclick = async () => {
      const field = button.previousElementSibling;
      const folder = await ipcRenderer.invoke("folder",field.value);
      if (folder) field.value = folder;
    };
  }
  document.getElementById("cancel").onclick = () => window.close();
  document.getElementById("apply").onclick = async () => {
    const data = Object.fromEntries(fields.map(field => [field.id,field.value]));
    try { error.textContent = await ipcRenderer.invoke("apply",data); }
    catch (e) { error.textContent = e.message; }
  };
});
