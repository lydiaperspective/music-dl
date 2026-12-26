let repeatMode = 0;
$("#repeat").onclick = () => {
  repeatMode = (repeatMode + 1) % 3;
  $("#repeat").classList.toggle("on", !!repeatMode);
  $("#repeat").textContent = repeatMode === 2 ? "↻₁" : "↻";
  $("#repeat").title = ["Repeat off", "Repeat all", "Repeat one"][repeatMode];
  toast($("#repeat").title);
};

const openLists = (() => {
  const endpoint = "/api/playlists";
  const listDlg = $("#listDlg"), setDlg = $("#playlistSettings");
  let lists = {}, selected, catalog = [], connected, byPath = new Map(), byName = new Map();
  let editing, editKey, cover = "", progressTimer;
  const norm = s => s.normalize("NFKC").trim().toLowerCase();
  const match = t => JSON.stringify([norm(t.artist), norm(t.title)]);
  const resolve = t => byPath.get(t.path) || byName.get(match(t));
  const report = e => toast(e.message, true);
  const id = () => Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
  const blank = () => ({title:"New playlist", description:"", tracks:[], cover:"", spotify:"", sync:false, hours:5, revision:0});
  const art = p => {
    const local = p.tracks.map(resolve).find(t => t?.hasCover);
    return p.cover || (local ? coverUrl(local.path.split("/")[0], local.album) : "/music-dl.svg");
  };
  const counts = p => {
    const missing = p.tracks.filter(t => !resolve(t)).length;
    return `${p.tracks.length} track${p.tracks.length === 1 ? "" : "s"}${missing ? ` · ${missing} missing` : ""}`;
  };
  function setCatalog(tracks) {
    catalog = tracks;
    byPath = new Map(tracks.map(t => [t.path, t]));
    byName = new Map(tracks.map(t => [match(t), t]));
  }

  // ---------- imports and downloads reported by the queue
  const imports = new Map(), progress = new Map();
  window.addEventListener("queueUpdate", event => {
    let changed = false;
    for (const job of event.detail.filter(j => j.kind === "playlist")) {
      const before = progress.get(job.id), now = job.status + job.done;
      progress.set(job.id, now);
      if (before && before !== now) changed = true;
    }
    for (const [jid, button] of imports) {
      const job = event.detail.find(j => j.id === jid);
      if (job && ["queued","running"].includes(job.status)) continue;
      imports.delete(jid);
      button.disabled = false;
      button.textContent = "Queue file";
      if (job?.status === "done") { changed = true; toast("Imported " + job.title); }
      else if (job?.status === "failed") toast(job.errors[0] || "Track import failed", true);
    }
    if (changed && !$("#lists").hidden) load();
  });

  function chooseTrack(key, revision, index, button) {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".mp3,.m4a,.flac,.ogg,.opus";
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      button.disabled = true;
      button.textContent = "Uploading…";
      try {
        const body = new FormData();
        body.append("file", file);
        const job = await api("/api/queue/track?" + new URLSearchParams({key, revision, index}), {method:"POST", body});
        imports.set(job.id, button);
        button.textContent = "Queued";
        refreshQueue();
      } catch (e) {
        button.disabled = false;
        button.textContent = "Queue file";
        report(e);
      }
    };
    input.click();
  }

  // ---------- data
  async function load() {
    try {
      const [data, tracks] = await Promise.all([api(endpoint), api("/api/local-tracks")]);
      lists = data.lists;
      connected = data.connected;
      setCatalog(tracks);
      renderGrid();
      if (listDlg.open) Object.hasOwn(lists, selected) ? renderList() : listDlg.close();
    } catch (e) { report(e); }
  }

  async function put(item, key) {
    lists[key] = await api(endpoint + "/" + key, {
      method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(item)
    });
    renderGrid();
    if (listDlg.open && key === selected) renderList();
    return lists[key];
  }

  // Track edits made from the open playlist.
  async function saveTracks(tracks) {
    try {
      listDlg.inert = true;
      await put({...lists[selected], tracks}, selected);
    } catch (e) { report(e); }
    finally { listDlg.inert = false; }
  }

  // ---------- grid, like the library
  function renderGrid() {
    const f = norm($("#listFilter").value);
    const shown = Object.entries(lists).filter(([, p]) => !f || norm(p.title).includes(f));
    $("#listGrid").innerHTML = shown.map(([key, p]) => `
      <div class="card" role="button" tabindex="0" data-key="${esc(key)}">
        <img src="${esc(art(p))}" loading="lazy" alt="">
        <div class="meta"><div class="t">${esc(p.title)}</div>
          <div class="a">${counts(p)}${p.sync ? ' · <span class="synced">synced</span>' : ""}</div></div>
      </div>`).join("");
    $("#listStatus").textContent = shown.length ? "" : (Object.keys(lists).length ? "No matches." : "No playlists yet.");
  }
  $("#listFilter").oninput = renderGrid;
  $("#reload").onclick = load;
  $("#listGrid").onclick = e => { const card = e.target.closest(".card"); if (card) openList(card.dataset.key); };
  $("#listGrid").onkeydown = e => {
    if ((e.key === "Enter" || e.key === " ") && e.target.dataset.key) { e.preventDefault(); openList(e.target.dataset.key); }
  };

  // ---------- one playlist
  function openList(key) {
    selected = key;
    $("#findSong").value = "";
    renderList();
    if (!listDlg.open) listDlg.showModal();
    listDlg.scrollTop = 0;
    watch();
  }

  function play(p, tracks, start = 0) {
    playlist = tracks.map(t => ({...t, cover:p.cover || (t.hasCover ? coverUrl(t.path.split("/")[0], t.album) : "")}));
    playAt(start);
    listDlg.close();
  }

  function row(target, n, t, action, missing = false) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="n">${esc(n)}</span><button class="song" ${missing ? "disabled" : ""}><span class="tt">${esc(t.title)}</span>
      <small>${esc(t.artist)}${missing ? ' <span class="missing">· Missing locally</span>' : ""}</small></button>`;
    li.querySelector(".song").onclick = action;
    $(target).append(li);
    return (label, title, fn) => {
      const button = document.createElement("button");
      button.className = "small ghost";
      button.textContent = label;
      button.title = title;
      button.onclick = fn;
      li.append(button);
    };
  }

  function renderList() {
    const p = lists[selected];
    const local = p.tracks.map(resolve), playable = local.filter(Boolean);
    const filtered = $("#missingOnly").dataset.on === "1" && playable.length !== local.length;
    $("#pTitleList").textContent = p.title;
    $("#plCover").src = art(p);
    $("#plSub").textContent = counts(p) + (p.spotify ? ` · Spotify sync ${p.sync ? "on" : "off"}` : "");
    $("#plNotes").textContent = p.description;
    $("#syncNow").hidden = !p.spotify;
    $("#syncStatus").textContent = `${p.checked ? "Last checked " + new Date(p.checked*1000).toLocaleString() : p.sync ? "Checking Spotify…" : ""} ${p.error || ""}`;
    $("#playAll").disabled = $("#shuffle").disabled = $("#exportList").disabled = !playable.length;
    $("#playAll").onclick = () => play(p, playable);
    $("#shuffle").onclick = () => {
      const order = playable.slice();
      for (let i = order.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [order[i], order[j]] = [order[j], order[i]];
      }
      play(p, order);
    };
    const only = $("#missingOnly");
    only.dataset.on = filtered ? "1" : "";
    only.hidden = playable.length === local.length;
    only.textContent = filtered ? "Show all" : "Show missing";
    only.onclick = () => { only.dataset.on = filtered ? "" : "1"; renderList(); };

    $("#songs").replaceChildren();
    p.tracks.forEach((t, i) => {
      const button = row("#songs", i + 1, t, () => play(p, playable, local.slice(0, i).filter(Boolean).length), !local[i]);
      $("#songs").lastChild.hidden = filtered && !!local[i];
      if (!local[i]) button("Queue file", "Import one audio file from your device",
        event => chooseTrack(selected, p.revision, i, event.currentTarget));
      if (p.sync) return;
      function move(to) {
        const tracks = p.tracks.slice();
        tracks.splice(i, 1);
        if (to !== null) tracks.splice(to, 0, t);
        saveTracks(tracks);
      }
      if (i) button("↑", "Move up", () => move(i - 1));
      if (i + 1 < p.tracks.length) button("↓", "Move down", () => move(i + 1));
      button("×", "Remove", () => move(null));
    });
    $("#addArea").hidden = p.sync;
    renderMatches();
    const artists = new Set(p.tracks.map(t => norm(t.artist)));
    const used = new Set(p.tracks.map(match));
    const suggestions = catalog.filter(t => artists.has(norm(t.artist)) && !used.has(match(t))).slice(0, 6);
    $("#suggestions").replaceChildren();
    suggestions.forEach(t => offer(p, "#suggestions", t));
    $("#suggestArea").hidden = !suggestions.length;
  }

  function offer(p, target, t) {
    const button = row(target, "", t, () => play(p, [t]));
    if (!p.sync) button("+ Add", "Add track", () => saveTracks([...p.tracks, t]));
  }
  function renderMatches() {
    const p = lists[selected], q = norm($("#findSong").value);
    $("#matches").replaceChildren();
    if (q) catalog.filter(t => norm(t.title + " " + t.artist).includes(q)).slice(0, 25).forEach(t => offer(p, "#matches", t));
  }
  $("#findSong").oninput = renderMatches;
  $("#listClose").onclick = () => listDlg.close();
  listDlg.addEventListener("click", e => { if (e.target === listDlg) listDlg.close(); });
  listDlg.addEventListener("close", () => clearTimeout(progressTimer));

  // Pick up scheduled Spotify checks while a synced playlist is open.
  function watch() {
    clearTimeout(progressTimer);
    progressTimer = setTimeout(async () => {
      const key = selected, p = lists[key];
      if (!listDlg.open || !p) return;
      if (p.sync && !$("#syncNow").disabled) {
        try {
          const data = await api(endpoint + "/progress/" + key + "?revision=" + p.revision);
          if (data.revision !== p.revision) await load();
          else if (data.blocked > Date.now()/1000) $("#syncStatus").textContent = "Spotify paused requests until " + new Date(data.blocked*1000).toLocaleString();
        } catch (e) { report(e); }
      }
      watch();
    }, lists[selected]?.due ? 30000 : 3000);
  }

  $("#exportList").onclick = async () => {
    const button = $("#exportList");
    button.disabled = true;
    button.textContent = "Exporting…";
    try {
      const r = await api(endpoint + "/" + selected + "/export", {method:"POST"});
      toast(`Exported ${r.copied} song${r.copied === 1 ? "" : "s"} to ${r.folder} in your music folder` +
        (r.missing ? ` · ${r.missing} missing` : ""));
    } catch (e) { report(e); }
    finally { button.disabled = false; button.textContent = "Export"; }
  };

  $("#syncNow").onclick = async () => {
    const button = $("#syncNow"), key = selected, p = lists[key];
    if (!connected && !(await api("/api/accounts")).spotify) {
      accountSettings(() => { connected = true; button.click(); });
      return;
    }
    if (!p.sync && p.tracks.length && !confirm("Replace local playlist entries with Spotify’s order? Automatic sync will stay off.")) return;
    button.disabled = true;
    button.textContent = "Syncing…";
    try {
      const item = await api(endpoint + "/" + key + "/sync?revision=" + p.revision, {method:"POST"});
      await load();
      toast(item.error || "Synced · " + counts(item), !!item.error);
    } catch (e) { report(e); }
    finally { button.disabled = false; button.textContent = "Sync now"; }
  };

  // ---------- settings
  function openSettings(key) {
    editKey = key;
    editing = key ? lists[key] : blank();
    cover = editing.cover;
    $("#listSettingsTitle").textContent = key ? "Playlist settings" : "New playlist";
    $("#name").value = editing.title;
    $("#notes").value = editing.description;
    $("#formCover").src = art(editing);
    $("#spotifyLink").value = editing.spotify ? "https://open.spotify.com/playlist/" + editing.spotify : "";
    $("#syncCheck").checked = editing.sync;
    $("#hours").value = editing.hours ?? 5;
    $("#spotifyOpen").hidden = !editing.spotify;
    $("#spotifyOpen").href = "https://open.spotify.com/playlist/" + editing.spotify;
    $("#reconnect").hidden = !connected;
    $("#copyList").hidden = $("#deleteList").hidden = !key;
    setDlg.showModal();
    if (!key) $("#name").select();
  }
  $("#newList").onclick = () => openSettings();
  $("#listMenu").onclick = () => openSettings(selected);
  $("#settingsClose").onclick = () => setDlg.close();

  const spotifyId = () => $("#spotifyLink").value.trim().match(/^(?:https:\/\/open\.spotify\.com\/(?:intl-[^/]+\/)?playlist\/|spotify:playlist:)?([a-zA-Z0-9]{22})(?:[?#].*)?$/)?.[1];
  const details = () => ({title:$("#name").value.trim(), description:$("#notes").value, cover});

  // Downloads and syncs change tracks while the form is open. Keep those unless the settings themselves changed elsewhere.
  async function latest() {
    if (!editKey) return editing;
    const now = (await api(endpoint)).lists[editKey];
    const same = now && ["title","description","cover","spotify","sync","hours"].every(k => now[k] === editing[k]);
    if (!same) throw Error("This playlist was changed elsewhere. Close settings and press Refresh.");
    return now;
  }

  async function applySettings() {
    const toggle = $("#syncCheck"), link = $("#spotifyLink"), hours = $("#hours");
    const spotify = spotifyId(), sync = toggle.checked;
    if ((sync || link.value.trim()) && !spotify) {
      toggle.checked = editing.sync;
      toast("Enter a Spotify playlist URL.", true);
      link.focus();
      return;
    }
    if (!hours.checkValidity()) {
      hours.reportValidity();
      toggle.checked = editing.sync;
      return;
    }
    try {
      if (sync && !connected) {
        if (!(await api("/api/accounts")).spotify) {
          toggle.checked = false;
          accountSettings(() => {
            connected = true;
            if (setDlg.open) { toggle.checked = true; applySettings(); }
          });
          return;
        }
        connected = true;
      }
      if (sync && editing.tracks.length && (!editing.sync || spotify !== editing.spotify) &&
          !confirm("Replace these playlist entries with Spotify’s track list?")) {
        toggle.checked = editing.sync;
        return;
      }
      setDlg.inert = true;
      const key = editKey || id();
      await put({...await latest(), ...details(), spotify:spotify || "", sync, hours:Number(hours.value)}, key);
      setDlg.close();
      openList(key);
      toast(sync ? "Playlist saved · Sync on" : "Playlist saved · Sync off");
    } catch (e) { toggle.checked = editing.sync; report(e); }
    finally { setDlg.inert = false; }
  }
  $("#saveSync").onclick = applySettings;
  for (const input of [$("#name"), $("#spotifyLink"), $("#hours")]) {
    input.onkeydown = e => { if (e.key === "Enter") applySettings(); };
  }
  $("#reconnect").onclick = () => accountSettings();

  $("#photo").onclick = () => $("#photoFile").click();
  $("#photoFile").onchange = async e => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    try {
      if (file.size > 12000000) throw Error("Choose a photo under 12 MB.");
      const img = await createImageBitmap(file);
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 512;
      const side = Math.min(img.width, img.height);
      canvas.getContext("2d").drawImage(img, (img.width-side)/2, (img.height-side)/2, side, side, 0, 0, 512, 512);
      img.close();
      cover = canvas.toDataURL("image/jpeg", 0.85);
      $("#formCover").src = cover;
    } catch (e) { report(e); }
  };

  $("#copyList").onclick = async () => {
    try {
      const key = id(), title = details().title.slice(0,193) + " (copy)";
      await put({...editing, ...details(), title, tracks:lists[editKey].tracks, revision:0, sync:false, spotify:""}, key);
      setDlg.close();
      openList(key);
    } catch (e) { report(e); }
  };
  $("#deleteList").onclick = async () => {
    if (!confirm("Delete this playlist? Library files will stay in place.")) return;
    try {
      const now = await latest();
      await api(endpoint + "/" + editKey + "?revision=" + now.revision, {method:"DELETE"});
      setDlg.close();
      listDlg.close();
      await load();
    } catch (e) { report(e); }
  };
  return load;
})();
