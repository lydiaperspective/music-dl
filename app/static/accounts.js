const accountSettings = (() => {
  const panel = $("#accounts");
  const error = $("#accountError");
  const services = {spotify:"Spotify", youtube:"YouTube"};
  const remote = location.protocol === "http:" && !["127.0.0.1","localhost"].includes(location.hostname);
  const origin = location.protocol === "https:" ? location.origin : "http://127.0.0.1:"+location.port;
  let afterSpotify;

  async function render(focus) {
    const accounts = await api("/api/accounts");
    const desktop = !!document.documentElement.dataset.desktop;
    $("#providers").replaceChildren();
    for (const [key,name] of Object.entries(services)) {
      const spotify = key === "spotify";
      const redirect = origin+"/api/"+key+"/callback";
      const registered = desktop && spotify ? "http://127.0.0.1/api/spotify/callback" : redirect;
      const section = document.createElement("section");
      section.id = key+"Account";
      section.innerHTML = `
        <strong>${name} <span class="connected">${accounts[key]?"· Connected":""}</span></strong>
        <p>${spotify?"Read playlists for automatic sync.":"Read your YouTube channel using Google. Browser cookies are managed separately."}</p>
        <button class="signIn ${accounts[key]?"ghost small":""}">${accounts[key]?"Reconnect":"Sign in with"} ${name}</button>
        <div class="setup" hidden>
          ${remote ? "<p>Open Music DL through HTTPS or on the host at 127.0.0.1 for secure sign-in.</p>" :
          spotify ? `<p>Register this redirect URI in your <a href="https://developer.spotify.com/dashboard" target="_blank" rel="noopener">Spotify developer app</a>.</p>
            <code>${esc(registered)}</code>
            <input aria-label="Spotify client ID" placeholder="Spotify client ID" autocomplete="off">` :
          `<p>Enable YouTube Data API v3 in <a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noopener">Google Cloud</a>.
            ${desktop?"Create a Desktop app OAuth client.":"Create a Web application OAuth client and register this redirect URI."}</p>
            ${desktop?"":"<code>"+esc(redirect)+"</code>"}
            <label>Choose your Google OAuth client JSON
            <input type="file" accept=".json,application/json"></label>`}
          <button class="continue" ${remote?"disabled":""}>Continue to ${spotify?"Spotify":"Google"}</button>
        </div>
        <small role="status"></small>`;
      $("#providers").append(section);
      const setup = section.querySelector(".setup");
      const field = section.querySelector("input");
      const status = section.querySelector("small");
      const button = section.querySelector(".continue");
      const expand = () => {setup.hidden=false; field?.focus();};
      section.querySelector(".signIn").onclick = expand;
      if (key===focus) expand();
      if (!spotify && accounts.youtube) {
        api("/api/youtube/channel").then(data => status.textContent=data.title)
          .catch(e => status.textContent=e.message);
      }
      button.onclick = async () => {
        error.textContent="";
        let popup;
        try {
          const data = {redirect};
          if (spotify) {
            data.client_id = field.value.trim();
            if (!/^[a-f0-9]{32}$/i.test(data.client_id)) throw Error("Enter a 32-character Spotify client ID.");
          } else if (!field.files[0] || field.files[0].size>65536) {
            throw Error("Select a Google OAuth client JSON file.");
          }
          button.disabled=true;
          if (!desktop) popup=window.open("about:blank","_blank");
          if (!spotify) {
            const json=JSON.parse(await field.files[0].text());
            const client=desktop?json.installed:json.web;
            if (!client?.client_id || !client.client_secret)
              throw Error("Choose the correct OAuth client type for this installation.");
            data.client_id=client.client_id;
            data.client_secret=client.client_secret;
          }
          const {url,ticket}=await api("/api/"+key+"/login",{method:"POST",
            headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
          if (popup) {popup.opener=null; popup.location=url;}
          else if (desktop) window.open(url,"_blank","noopener");
          status.innerHTML=`<a target="_blank" rel="noopener" href="${esc(url)}">Continue in browser</a> · Waiting for permission…`;
          while (panel.open && section.isConnected) {
            await new Promise(resolve=>setTimeout(resolve,1500));
            const result=await api("/api/accounts/status?ticket="+encodeURIComponent(ticket));
            if (result.status==="connected") {
              if (spotify && afterSpotify) {
                const resume=afterSpotify;
                afterSpotify=null;
                panel.close();
                resume();
              } else if (panel.open) await render();
              return;
            }
            if (["failed","expired"].includes(result.status)) throw Error(name+" sign-in cancelled or expired. Try again.");
          }
        } catch (e) {
          if (popup && !status.querySelector("a")) popup.close();
          status.textContent=e.message;
        } finally {button.disabled=false;}
      };
    }
  }

  function open(resume) {
    afterSpotify=resume;
    error.textContent="";
    panel.showModal();
    render(resume?"spotify":null).catch(e=>error.textContent=e.message);
  }
  $("#desktopSettings").onclick=()=>open();
  $("#closeSettings").onclick=()=>panel.close();
  panel.onclose=()=>{afterSpotify=null;};
  return open;
})();
