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
      selected = key;
      draw();
    } catch (e) { report(e); }
    finally { view.inert = false; }
  }

  function draw() {
    current = lists[selected] || blank();
    const p = current;
    view.innerHTML = `
      <div class="bar">
        <select id="pickList" aria-label="Playlist">${Object.entries(lists).map(([key,l]) =>
          `<option value="${key}" ${key===selected?"selected":""}>${esc(l.title)}</option>`).join("")}</select>
        <button id="newList">+ New</button><button class="ghost" id="reload">Refresh</button>
      </div>
      <div class="bar">
        <img class="art" alt="Playlist cover" src="${p.cover || '/music-dl.svg'}">
        <div class="meta">
          <input aria-label="Title" id="name" maxlength="200" value="${esc(p.title)}">
          <textarea aria-label="Description" rows="2" maxlength="3000" placeholder="Add a description" id="notes">${esc(p.description)}</textarea>
          <div class="bar"><button id="photo" class="small ghost">Change cover</button>
          <input type="file" hidden id="photoFile" accept="image/png,image/jpeg,image/webp">
          <button id="saveList" class="small">Save details</button>
          <button id="copyList" class="small ghost">Duplicate</button>
          <button id="deleteList" class="small ghost" ${selected?"":"disabled"}>Delete</button></div>
        </div>
      </div>
      <details ${p.sync?"open":""}>
        <summary>Spotify sync · ${p.sync?"On":"Off"}</summary>
        <p>${connected?"Account configured.":"Run spotify_login.py first, then refresh."}
        Checks every 5 hours while running. Sync replaces the track list and order. Duplicate for manual edits.</p>
        <div class="bar"><input type="text" style="flex:1" id="spotifyLink" aria-label="Spotify playlist URL" placeholder="Paste Spotify playlist link"
          value="${p.spotify?'https://open.spotify.com/playlist/'+p.spotify:''}">
        <label><input type="checkbox" id="syncCheck" ${p.sync?"checked":""}> Sync</label>
        <button id="applySync">Apply</button></div>
        <small>${p.checked?'Last checked '+new Date(p.checked*1000).toLocaleString():p.sync?'Waiting for first check. Refresh to see changes.':''} ${esc(p.error)}</small>
        ${p.spotify?`<a href="https://open.spotify.com/playlist/${p.spotify}" target="_blank" rel="noopener">Open in Spotify</a>`:""}
      </details>
      <div class="bar"><button id="playAll">▶ Play</button><button id="shuffle" class="ghost">Shuffle</button>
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
    $("#saveList").onclick = () => save(details());
    $("#copyList").onclick = () => save({...details(), title:details().title.slice(0,193)+" (copy)",
      revision:0, sync:false, spotify:""}, id());
    $("#deleteList").onclick = async () => {
      if (!confirm("Delete this playlist? Library files will stay in place.")) return;
      try {
        await api(endpoint+"/"+selected+"?revision="+p.revision,{method:"DELETE"});
        await load();
      } catch(e) { report(e); }
    };
    $("#applySync").onclick = () => {
      const link = $("#spotifyLink").value.trim();
      const spotify = link.match(/^(?:https:\/\/open\.spotify\.com\/(?:intl-[^/]+\/)?playlist\/|spotify:playlist:)?([a-zA-Z0-9]{22})(?:[?#].*)?$/)?.[1];
      const sync = $("#syncCheck").checked;
      if ((link || sync) && !spotify) return toast("Enter a Spotify playlist URL.",true);
      if (sync && p.tracks.length && (!p.sync || spotify !== p.spotify) &&
          !confirm("Replace these playlist entries with Spotify’s track list?")) return;
      save({...details(), spotify:spotify||"", sync});
    };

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
