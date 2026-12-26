let repeatMode = 0;
$("#repeat").onclick = () => {
  repeatMode = (repeatMode + 1) % 3;
  $("#repeat").classList.toggle("on", !!repeatMode);
  $("#repeat").textContent = repeatMode === 2 ? "↻₁" : "↻";
  $("#repeat").title = ["Repeat off", "Repeat all", "Repeat one"][repeatMode];
  toast($("#repeat").title);
};

const openLists = (() => {
  const view = $("#lists"), endpoint = "/api/playlists";
  let lists, selected, catalog, connected, current, byPath, byName;
  const norm = s => s.normalize("NFKC").trim().toLowerCase();
  const match = t => JSON.stringify([norm(t.artist), norm(t.title)]);
  const resolve = t => byPath.get(t.path) || byName.get(match(t));
  const report = e => toast(e.message, true);
  const id = () => Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
  const blank = () => ({title:"New playlist", description:"", tracks:[], cover:"", spotify:"", sync:false});

  async function load() {
    try {
      const [data, tracks] = await Promise.all([api(endpoint), api("/api/local-tracks")]);
      lists = data.lists;
      connected = data.connected;
      catalog = tracks;
      byPath = new Map(tracks.map(t => [t.path, t]));
      byName = new Map(tracks.map(t => [match(t), t]));
      if (!Object.hasOwn(lists, selected)) selected = Object.keys(lists)[0];
      draw();
    } catch (e) { report(e); }
  }

  async function save(item, key = selected || id()) {
    try {
      view.inert = true;
      lists[key] = await api(endpoint + "/" + key, {
        method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(item)
      });
      const keepOpen = $("#playlistSettings").open && (!selected || selected === key);
      selected = key;
      draw(keepOpen);
      return true;
    } catch (e) { report(e); }
    finally { view.inert = false; }
  }

  function draw(keepOpen = false) {
    current = lists[selected] || blank();
    const p = current;
    const desktop = document.documentElement.dataset.desktop === "true";
    const redirect = (location.protocol === "https:" ? location.origin :
      "http://127.0.0.1:"+(location.port || "80"))+"/api/spotify/callback";
    const remoteHttp = location.protocol === "http:" && !["127.0.0.1","localhost"].includes(location.hostname);
    const registration = desktop ? "http://127.0.0.1/api/spotify/callback" : redirect;
    view.innerHTML = `
      <div class="controls">
        <select id="pickList" aria-label="Playlist">${Object.entries(lists).map(([key,l]) =>
          `<option value="${key}" ${key===selected?"selected":""}>${esc(l.title)}</option>`).join("")}</select>
        <button id="newList">+ New</button><button class="ghost" id="reload">Refresh</button>
      </div>
      <div class="controls">
        <img class="art" alt="Playlist cover" src="${p.cover || '/music-dl.svg'}">
        <div class="meta">
          <input aria-label="Title" id="name" maxlength="200" value="${esc(p.title)}">
          <textarea aria-label="Description" rows="2" maxlength="3000" placeholder="Add a description" id="notes">${esc(p.description)}</textarea>
          <div class="controls"><button id="photo" class="small ghost">Change cover</button>
          <input type="file" hidden id="photoFile" accept="image/png,image/jpeg,image/webp">
          <button id="saveList" class="small">Save details</button>
          <button id="copyList" class="small ghost">Duplicate</button>
          <button id="deleteList" class="small ghost" ${selected?"":"disabled"}>Delete</button></div>
        </div>
      </div>
      <details id="playlistSettings" ${keepOpen?"open":""}>
        <summary>Playlist settings <span class="syncState ${p.sync?"active":""}">Spotify sync ${p.sync?"on":"off"}</span></summary>
        <label for="spotifyLink">Spotify playlist URL</label>
        <input id="spotifyLink" type="text" placeholder="https://open.spotify.com/playlist/…"
          value="${p.spotify?'https://open.spotify.com/playlist/'+p.spotify:''}">
        <label class="syncSwitch"><input type="checkbox" role="switch" id="syncCheck" ${p.sync?"checked":""}>Sync this playlist</label>
        <p class="syncHint">Follow Spotify’s tracks and order while Music DL is running. Switch off to keep an editable local copy.</p>
        <div class="controls">
          <label for="hours">Check every</label>
          <input id="hours" type="number" required min="0.25" max="8760" step="any" value="${p.hours??5}">
          hours <small>Minimum 15 minutes</small>
        </div>
        <div class="controls">
          <button id="saveSync">Save settings</button>
          ${p.spotify?`<a href="https://open.spotify.com/playlist/${p.spotify}" target="_blank" rel="noopener">Open in Spotify</a>`:""}
          ${connected?'<button id="reconnect" class="ghost small">Reconnect Spotify</button>':""}
        </div>
        <div id="connectBox" hidden>
          ${remoteHttp ? "<p class='missing'>For sign-in, use HTTPS or open Music DL on the container host via 127.0.0.1. Spotify cannot redirect to a plain HTTP network address.</p>" : ""}
          <p>One-time setup for this library. Create a Web API app in the
          <a href="https://developer.spotify.com/dashboard" target="_blank" rel="noopener">Spotify developer dashboard</a>
          and register this redirect URI exactly</p>
          <code style="overflow-wrap:anywhere">${esc(registration)}</code>
          <div class="controls"><input id="client" placeholder="Spotify client ID" aria-label="Spotify client ID">
          <button id="authorize" ${remoteHttp?"disabled":""}>Connect Spotify</button></div>
          <div id="loginStatus" role="status"></div>
        </div>
        <small id="syncStatus">${p.checked?'Last checked '+new Date(p.checked*1000).toLocaleString():p.sync?'Checking Spotify…':''} ${esc(p.error)}</small>
      </details>
      <div class="controls"><button id="playAll">▶ Play</button><button id="shuffle" class="ghost">Shuffle</button>
        <span id="count"></span></div>
      <div id="songs"></div>
      <div id="addArea" ${p.sync?"hidden":""}>
        <h3>Add from library</h3><input type="search" id="findSong" placeholder="Search tracks or artists">
        <div id="matches"></div>
      </div>
      <h3>Recommended from your library</h3><div id="suggestions"></div>`;
    $("#pickList").onchange = e => {selected = e.target.value; draw();};
    $("#reload").onclick = load;
    $("#newList").onclick = () => {selected = undefined; draw(); $("#pickList").selectedIndex=-1; $("#name").select();};
    let cover = p.cover;
    const details = () => ({...p, title:$("#name").value.trim(), description:$("#notes").value, cover});
    $("#photo").onclick = () => $("#photoFile").click();
    $("#photoFile").onchange = async e => {
      const file = e.target.files[0];
      if (!file) return;
      try {
        if (file.size > 12000000) throw Error("Choose a photo under 12 MB.");
        const img = await createImageBitmap(file);
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 512;
        const side = Math.min(img.width,img.height);
        canvas.getContext("2d").drawImage(img,(img.width-side)/2,(img.height-side)/2,side,side,0,0,512,512);
        img.close();
        cover = canvas.toDataURL("image/jpeg",0.85);
        $("#lists .art").src = cover;
      } catch(e) { report(e); }
    };
    $("#saveList").onclick = applySync;
    $("#copyList").onclick = () => save({...details(), title:details().title.slice(0,193)+" (copy)",
      revision:0, sync:false, spotify:""}, id());
    $("#deleteList").onclick = async () => {
      if (!confirm("Delete this playlist? Library files will stay in place.")) return;
      try {
        await api(endpoint+"/"+selected+"?revision="+p.revision,{method:"DELETE"});
        await load();
      } catch(e) { report(e); }
    };
    const toggle = $("#syncCheck"), link = $("#spotifyLink"), hours = $("#hours");
    const box = $("#connectBox"), status = $("#loginStatus");
    const spotifyId = () => link.value.trim().match(/^(?:https:\/\/open\.spotify\.com\/(?:intl-[^/]+\/)?playlist\/|spotify:playlist:)?([a-zA-Z0-9]{22})(?:[?#].*)?$/)?.[1];
    async function applySync() {
      const spotify = spotifyId(), sync = toggle.checked;
      if ((sync || link.value.trim()) && !spotify) {
        $("#playlistSettings").open = true;
        toggle.checked = p.sync;
        toast("Enter a Spotify playlist URL.",true);
        link.focus();
        return;
      }
      if (!hours.checkValidity()) {
        $("#playlistSettings").open = true;
        hours.reportValidity();
        toggle.checked = p.sync;
        return;
      }
      if (sync && !connected) {
        $("#playlistSettings").open = true;
        box.hidden = false;
        $("#client").focus();
        return;
      }
      if (sync && p.tracks.length && (!p.sync || spotify !== p.spotify) &&
          !confirm("Replace these playlist entries with Spotify’s track list?")) {
        toggle.checked = p.sync;
        return;
      }
      const saved = await save({...details(), spotify:spotify||"", sync, hours:Number(hours.value)});
      if (saved) toast(sync ? "Playlist saved · Sync on" : "Playlist saved · Sync off");
      else toggle.checked = p.sync;
    }
    $("#saveSync").onclick = applySync;
    toggle.onchange = () => {
      if (!toggle.checked) box.hidden = true;
      applySync();
    };
    for (const input of [hours, link]) {
      input.onkeydown = e => {if (e.key==="Enter") applySync();};
    }
    if ($("#reconnect")) $("#reconnect").onclick = () => {box.hidden=false;};
    $("#authorize").onclick = async event => {
      const client_id = $("#client").value.trim();
      if (!/^[a-f0-9]{32}$/i.test(client_id)) return toast("Enter your 32-character Spotify client ID.",true);
      const button = event.target;
      const popup = desktop ? null : window.open("about:blank","_blank");
      button.disabled=true;
      try {
        const {url,ticket} = await api("/api/spotify/login",{method:"POST",
          headers:{"Content-Type":"application/json"},body:JSON.stringify({client_id,redirect})});
        if (popup) {popup.opener=null; popup.location=url;}
        else if (desktop) window.open(url,"_blank","noopener");
        status.innerHTML=`<a href="${esc(url)}" target="_blank" rel="noopener">Continue in Spotify</a> · Waiting for permission…`;
        while (box.isConnected && !box.hidden) {
          await new Promise(r=>setTimeout(r,2000));
          if (!box.isConnected || box.hidden) return;
          const result = await api("/api/spotify/status?ticket="+encodeURIComponent(ticket));
          if (result.status==="connected") {
            connected=true;
            box.hidden=true;
            toast("Spotify connected");
            if (toggle.checked && !p.sync) applySync();
            else if (p.sync) load();
            return;
          }
          if (["failed","expired"].includes(result.status)) throw Error("Spotify sign-in cancelled or expired. Try again.");
        }
      } catch(e) {status.textContent=e.message;}
      finally {button.disabled=false;}
    };
    if (p.sync) {
      const marker = $("#syncStatus");
      const update = async () => {
        if (!marker.isConnected || view.hidden) return;
        try {
          const data = await api(endpoint+"/progress/"+selected+"?revision="+p.revision);
          if (!marker.isConnected) return;
          if (data.revision !== p.revision) {
            if ($("#name").value===p.title && $("#notes").value===p.description && cover===p.cover &&
                box.hidden && (spotifyId()||"")===p.spotify && Number(hours.value)===(p.hours??5) &&
                !view.contains(document.activeElement)) {
              lists[selected] = data;
              draw($("#playlistSettings").open);
            } else marker.textContent="Playlist changed. Refresh to load the latest tracks.";
            return;
          }
          if (data.blocked > Date.now()/1000) marker.textContent="Spotify paused requests until "+new Date(data.blocked*1000).toLocaleString();
        } catch(e) {report(e);}
        setTimeout(update, p.due ? 30000 : 3000);
      };
      setTimeout(update, p.due ? 30000 : 2000);
    }
    const local = p.tracks.map(resolve);
    const playable = local.filter(Boolean);
    $("#count").textContent = p.tracks.length+" tracks · "+(local.length-playable.length)+" missing";
    $("#playAll").disabled = $("#shuffle").disabled = !playable.length;
    function play(tracks, start=0) {
      playlist = tracks.map(t => ({...t, cover:p.cover || (t.hasCover ? coverUrl(t.path.split("/")[0],t.album) : "")}));
      playAt(start);
    }
    $("#playAll").onclick = () => play(playable);
    $("#shuffle").onclick = () => {
      const order = playable.slice();
      for (let i=order.length-1;i>0;i--) {
        const j=Math.floor(Math.random()*(i+1));
        [order[i],order[j]]=[order[j],order[i]];
      }
      play(order);
    };
    function row(target,t,action,missing=false) {
      const div = document.createElement("div");
      div.className="row";
      div.innerHTML=`<button class="song" ${missing?"disabled":""}>${esc(t.title)}
        <small>${esc(t.artist)} ${missing?'<span class="missing">· Missing locally</span>':""}</small></button>`;
      div.firstChild.onclick=action;
      $(target).append(div);
      return (label, title, fn) => {
        const button=document.createElement("button");
        button.className="small ghost";
        button.textContent=label;
        button.title=title;
        button.onclick=fn;
        div.append(button);
      };
    }
    p.tracks.forEach((t,i) => {
      const button = row("#songs",t,()=>play(playable,local.slice(0,i).filter(Boolean).length),!local[i]);
      if (p.sync) return;
      function move(to) {
        const tracks = p.tracks.slice();
        tracks.splice(i,1);
        if (to !== null) tracks.splice(to,0,t);
        save({...details(), tracks});
      }
      if (i) button("↑","Move up",()=>move(i-1));
      if (i+1<p.tracks.length) button("↓","Move down",()=>move(i+1));
      button("×","Remove",()=>move(null));
    });
    function offer(target,t) {
      const button = row(target,t,()=>play([t]));
      if (!p.sync) button("+ Add","Add track",()=>save({...details(),tracks:[...p.tracks,t]}));
    }
    $("#findSong").oninput = e => {
      const q = norm(e.target.value);
      $("#matches").replaceChildren();
      if (q) catalog.filter(t=>norm(t.title+" "+t.artist).includes(q)).slice(0,25).forEach(t=>offer("#matches",t));
    };
    const artists = new Set(p.tracks.map(t=>norm(t.artist)));
    const used = new Set(p.tracks.map(match));
    const suggestions = catalog.filter(t=>artists.has(norm(t.artist)) && !used.has(match(t))).slice(0,6);
    suggestions.forEach(t=>offer("#suggestions",t));
    if (!suggestions.length) $("#suggestions").textContent="No other tracks by these artists yet.";
  }
  return load;
})();
