const {app, BrowserWindow, dialog, ipcMain, session, shell} = require("electron");
const {spawnSync} = require("node:child_process");
const path = require("node:path");
const origin = process.env.MUSIC_ORIGIN;
const {X509Certificate} = require("node:crypto");
const certificate = new X509Certificate(require("node:fs").readFileSync(process.env.MUSIC_CERT));
const secret = process.env.MUSIC_SESSION;
const values = JSON.parse(process.env.MUSIC_VALUES);
const test = process.argv.includes("--smoke-test");
const recovery = process.env.MUSIC_RECOVERY;
delete process.env.MUSIC_SESSION;
let win, settings;
const icon = path.join(__dirname, "../music-dl.png");
const prefs = {sandbox:true, contextIsolation:true, nodeIntegration:false};

function makeWindow(options, script) {
  const w = new BrowserWindow({icon, ...options,
    webPreferences:{...prefs, preload:path.join(__dirname, script)}});
  w.removeMenu();
  w.webContents.on("will-navigate", event => event.preventDefault());
  w.webContents.setWindowOpenHandler(({url}) => {
    if (url.startsWith("https://accounts.google.com/o/oauth2/v2/auth?") || url === "https://console.cloud.google.com/apis/credentials" || url.startsWith("https://open.spotify.com/playlist/") || url.startsWith("https://accounts.spotify.com/authorize?") || url === "https://developer.spotify.com/dashboard") shell.openExternal(url);
    return {action:"deny"};
  });
  return w;
}

async function busy() {
  const result = await session.defaultSession.fetch(origin+"/api/queue");
  return (await result.json()).some(j => ["running","queued"].includes(j.status));
}

async function preferences() {
  if (settings) return settings.focus();
  settings = makeWindow({parent:win, modal:true, title:"Music DL Settings",
    width:610,height:630,backgroundColor:"#14151a"}, "preferences.js");
  settings.on("closed", () => { settings = null; });
  await settings.loadFile(path.join(__dirname, "settings.html"));
}

ipcMain.on("settings", event => {
  if (event.sender === win.webContents) preferences();
});
ipcMain.handle("values", event => {
  if (event.sender === settings?.webContents)
    return {values:recovery ? {...values,...JSON.parse(recovery)} : values, recovery:!!recovery};
});
ipcMain.handle("folder", async (event, defaultPath) => {
  if (event.sender !== settings?.webContents) return;
  const {filePaths} = await dialog.showOpenDialog(settings, {
    defaultPath, properties:["openDirectory","createDirectory","showHiddenFiles"]});
  return filePaths[0];
});
ipcMain.handle("apply", async (event, data) => {
  if (event.sender !== settings?.webContents) return;
  if (await busy()) return "Wait for the download queue to finish before restarting.";
  const result = spawnSync(process.env.MUSIC_PYTHON,[path.join(__dirname,"../launcher.py"),"--save"],
    {input:JSON.stringify(data),encoding:"utf8"});
  if (result.status !== 0) return result.stderr || "Could not save settings.";
  app.exit(42);
});

app.whenReady().then(async () => {
  const ses = session.defaultSession;
  const pin = (request, done) => {
    if (request.hostname !== "127.0.0.1") return done(-3);
    try {
      const presented = new X509Certificate(request.certificate.data);
      const now = Date.now();
      const valid = presented.fingerprint256 === certificate.fingerprint256 &&
        presented.checkIP("127.0.0.1") && Date.parse(presented.validFrom) <= now &&
        now < Date.parse(presented.validTo);
      done(valid ? 0 : -2);
    } catch { done(-2); }
  };
  ses.setCertificateVerifyProc(pin);
  ses.setPermissionRequestHandler((_wc,_perm,respond) => respond(false));
  ses.webRequest.onBeforeSendHeaders((details, done) => {
    if (details.url.startsWith(origin+"/")) details.requestHeaders["X-Music-Session"] = secret;
    done({requestHeaders:details.requestHeaders});
  });
  win = makeWindow({width:1220,height:820,minWidth:700,minHeight:480,
    backgroundColor:"#14151a",title:"Music DL"}, "preload.js");
  win.on("close", async event => {
    event.preventDefault();
    if (await busy().catch(()=>false)) {
      const {response} = await dialog.showMessageBox(win,{message:"Stop active downloads and quit?",
        buttons:["Keep running","Quit"],cancelId:0});
      if (!response) return;
    }
    app.exit(0);
  });
  await win.loadURL(origin);
  if (test) {
    if (!await win.webContents.executeJavaScript('!!document.querySelector("#desktopSettings") && !!document.querySelector("#libraryView")'))
      throw Error("Missing desktop UI");
    await win.webContents.executeJavaScript('document.querySelector("[data-tab=lists]").click()');
    for (let i=0; i<60; i++) {
      if (await win.webContents.executeJavaScript('document.querySelector("#listStatus").textContent !== ""')) break;
      await new Promise(resolve => setTimeout(resolve,100));
    }
    await win.webContents.executeJavaScript('document.querySelector("#newList").click()');
    if (!await win.webContents.executeJavaScript('document.querySelector("#playlistSettings").open && document.querySelector("#hours").value==="5" && !document.querySelector("#browserOpen")'))
      throw Error("Unexpected desktop playlist or browser controls");
    const readable = await win.webContents.executeJavaScript(`(() => {
      return ["#spotifyLink","#syncCheck","#hours","#saveSync","#name"].every(selector => {
        const field = document.querySelector(selector);
        const row = field.closest(".controls") || field.parentElement;
        return field.offsetHeight >= 20 && row.clientHeight >= field.offsetHeight;
      });
    })()`);
    if (!readable) throw Error("Playlist controls clipped");
    await win.webContents.executeJavaScript('document.querySelector("#settingsClose").click()');
    await win.webContents.executeJavaScript('document.querySelector("#desktopSettings").click()');
    for (let i=0; i<50; i++) {
      if (await win.webContents.executeJavaScript('document.querySelectorAll("#accounts .signIn").length===2')) break;
      await new Promise(resolve => setTimeout(resolve,100));
    }
    if (!await win.webContents.executeJavaScript('document.querySelector("#accounts").open && document.querySelectorAll("#accounts .signIn").length===2 && !document.querySelector("#preferences").hidden'))
      throw Error("Missing account controls");
    await win.webContents.executeJavaScript('document.querySelector("#closeSettings").click()');
    await preferences();
    if (!await settings.webContents.executeJavaScript('!!document.querySelector("#MUSIC_DIR")'))
      throw Error("Missing settings");
    for (let i=0; i<50; i++) {
      if (await settings.webContents.executeJavaScript('document.querySelector("#MUSIC_DIR").value')) break;
      await new Promise(resolve => setTimeout(resolve,100));
    }
    const folder = await settings.webContents.executeJavaScript('document.querySelector("#MUSIC_DIR").value');
    if (folder !== values.MUSIC_DIR) throw Error("Settings failed to load");
    const isolated = session.fromPartition("smoke");
    isolated.setCertificateVerifyProc(pin);
    const response = await isolated.fetch(origin+"/api/config");
    await busy();
    if (response.status !== 403) throw Error("Missing session protection");
    if (process.env.MUSIC_RESTART_TEST && values.AUDIO_FORMAT !== "mp3") {
      await settings.webContents.executeJavaScript('document.querySelector("#AUDIO_FORMAT").value="mp3";document.querySelector("#apply").click()');
      return;
    }
    console.log("Desktop smoke test passed");
    app.exit(0);
  } else if (recovery) await preferences();
}).catch(err => {console.error(err); app.exit(1);});
