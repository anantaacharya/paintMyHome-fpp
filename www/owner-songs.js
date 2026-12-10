/* Paint My House – owner "Songs & AI" tab. */
(function () {
  "use strict";
  var API = "/api/plugin/fpp-paint-my-house/";
  var $ = function (id) { return document.getElementById(id); };
  var data = null, formsLoaded = false, statusSettings = null;

  function req(method, path, body) {
    var o = { method: method, headers: {}, credentials: "same-origin" };
    if (body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(body); }
    return fetch(API + path, o).then(function (r) {
      return r.text().then(function (t) {
        var j;
        try { j = JSON.parse(t); } catch (x) { j = null; }
        if (!j || typeof j !== "object") j = { ok: false, error: "HTTP " + r.status + ": " + (t || "").replace(/<[^>]*>/g, " ").trim().slice(0, 200) };
        j._status = r.status;
        if (!r.ok && j.ok === undefined) j.ok = false;
        return j;
      });
    }, function (e) { return { ok: false, error: "Network error: " + e.message }; });
  }
  // Always a readable reason, whatever the server sent back.
  function errText(r) {
    var m = r.error || r.message || r.Message;
    if (!m) return "HTTP " + r._status + ": " + JSON.stringify(r).slice(0, 200);
    try {
      var j = JSON.parse(m);
      if (j && typeof j === "object") return Object.keys(j).map(function (k) { return k + ": " + j[k]; }).join("; ");
    } catch (x) {}
    return String(m);
  }
  function num(id, label, problems) {
    var v = parseInt($(id).value, 10);
    if (isNaN(v)) problems.push(label + " needs a number");
    return v;
  }
  function el(tag, text, cls) { var e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
  function fmt(sec) { sec = Math.max(0, Math.round(sec || 0)); return Math.floor(sec / 60) + ":" + ("0" + sec % 60).slice(-2); }
  function msg(id, text) { $(id).textContent = text || ""; }
  function song(action, id, arg) {
    return req("POST", "song", { action: action, id: id || "", arg: arg }).then(function (r) {
      if (!r.ok) msg("pmh-song-msg", errText(r));
      refresh();
      return r;
    });
  }

  var STATUS = { queued: "Queued", waiting: "Needs your OK", downloading: "Downloading…", analyzing: "Analyzing…",
    planning: "Designing show…", ready: "Ready", error: "Error" };

  function render() {
    var p = data.player, lib = data.library, byId = {};
    lib.forEach(function (m) { byId[m.id] = m; });
    // now playing
    if (p.playing) {
      $("pmh-now").textContent = "♪ " + p.playing.title + " — " + fmt(p.playing.t) + " / " + fmt(p.playing.duration);
      $("pmh-now-bar").style.width = Math.min(100, 100 * p.playing.t / p.playing.duration) + "%";
    } else { $("pmh-now").textContent = "Nothing playing"; $("pmh-now-bar").style.width = "0"; }
    $("pmh-song-stop").disabled = !p.playing;
    var q = $("pmh-song-queue"); q.textContent = "";
    p.queue.forEach(function (id) { var m = byId[id]; q.appendChild(el("li", (m ? m.title : id) + (m && m.status !== "ready" ? " (" + STATUS[m.status] + ")" : ""))); });
    if (!p.queue.length) q.appendChild(el("li", "Empty", "pmh-muted"));
    msg("pmh-player-error", p.error);
    // tools
    var t = data.tools;
    $("pmh-song-tools").textContent = "ffmpeg: " + (t.ffmpeg ? "✓" : "missing") + " · numpy: " + (t.numpy ? "✓" : "missing") +
      " · YouTube downloader: " + (t.ytdlp ? "✓" : "not installed") + " · Claude library: " + (t.anthropic ? "✓" : "not installed") +
      (t.running ? " · installing…" : t.ok === false ? " · last install had problems (see below)" : "");
    var need = !t.ffmpeg || !t.numpy || (!t.anthropic && $("ai-provider").value === "anthropic");
    $("pmh-tools-install").disabled = t.running;
    $("pmh-tools-install").textContent = t.running ? "Installing…" : need ? "Install song tools" : "Song tools installed ✓";
    $("pmh-tools-log").hidden = !t.log;
    if (t.log && $("pmh-tools-log").textContent !== t.log) { $("pmh-tools-log").textContent = t.log; $("pmh-tools-log").scrollTop = 1e9; }
    $("pmh-ytdlp-install").textContent = t.ytdlp ? "Update YouTube downloader" : "Install YouTube downloader";
    // music files
    var sel = $("pmh-music-file"), key = data.musicFiles.join("|");
    if (sel.dataset.key !== key) {
      sel.dataset.key = key; sel.textContent = ""; sel.appendChild(new Option("(choose)", ""));
      data.musicFiles.forEach(function (f) { sel.appendChild(new Option(f, f)); });
    }
    // waiting
    var w = $("pmh-song-waiting"); w.textContent = "";
    lib.filter(function (m) { return m.status === "waiting"; }).forEach(function (m) {
      var li = el("li");
      li.appendChild(el("span", "“" + m.title + "” from " + (m.requested_by || "a visitor") + (m.url ? " — " : ""), "pmh-grow"));
      if (m.url) { var a = el("a", "open link"); a.href = m.url; a.target = "_blank"; a.rel = "noopener noreferrer"; li.firstChild.appendChild(a); }
      var ok = el("button", "Approve"), no = el("button", "Reject", "pmh-danger");
      ok.onclick = function () { song("approve", m.id); };
      no.onclick = function () { song("reject", m.id); };
      li.appendChild(ok); li.appendChild(no); w.appendChild(li);
    });
    if (!w.children.length) w.appendChild(el("li", "Nothing waiting.", "pmh-muted"));
    // library
    var tb = $("pmh-song-lib"); tb.textContent = "";
    lib.filter(function (m) { return m.status !== "waiting"; }).forEach(function (m) {
      var tr = el("tr"), c1 = el("td"), c2 = el("td"), c3 = el("td"), c4 = el("td"), c5 = el("td");
      c1.appendChild(el("div", m.title));
      c1.appendChild(el("div", (m.duration ? fmt(m.duration) + " · " : "") + (m.bpm ? Math.round(m.bpm) + " BPM · " : "") +
        m.source + (m.source === "youtube" ? (m.audio ? " (temporary audio)" : " (audio deleted; re-downloads when played)") : "") +
        (m.requested_by ? " · from " + m.requested_by : ""), "pmh-muted"));
      c2.appendChild(el("span", STATUS[m.status] || m.status, "pmh-tag" + (m.status === "error" ? " err" : m.status === "ready" ? " ok" : "")));
      if (m.error) c2.appendChild(el("div", m.error, "pmh-muted"));
      if (m.status === "ready") {
        c3.appendChild(el("div", m.planner === "ai" ? "AI · " + m.tokens + " tokens" : "Automatic"));
        if (m.mood) c3.appendChild(el("div", m.mood, "pmh-muted"));
        if (m.note) c3.appendChild(el("div", m.note, "pmh-muted"));
      }
      var pub = el("input"); pub.type = "checkbox"; pub.checked = !!m.public; pub.title = "Visitors can pick this song";
      pub.onchange = function () { song(pub.checked ? "public" : "private", m.id); };
      c4.appendChild(pub);
      function btn(label, action, cls, confirmText) {
        var b = el("button", label, cls);
        b.onclick = function () { if (!confirmText || confirm(confirmText)) song(action, m.id); };
        c5.appendChild(b);
      }
      if (m.status === "ready") { btn("▶ Play now", "play"); btn("Queue", "queue"); btn("Redo with AI", "replan_ai"); btn("Redo automatic", "replan_rules"); }
      if (m.status === "error") btn("Retry", "retry");
      btn("Delete", "delete", "pmh-danger", "Delete '" + m.title + "'?");
      [c1, c2, c3, c4, c5].forEach(function (c) { tr.appendChild(c); });
      tb.appendChild(tr);
    });
    // AI usage
    var ai = data.ai;
    $("ai-usage").textContent = "Tonight (since " + ai.night.replace("T", " ") + "): " + ai.used.toLocaleString() + " of " +
      ai.limit.toLocaleString() + " tokens used" + (ai.reserved ? " (+" + ai.reserved + " in progress)" : "") +
      " · " + ai.remaining.toLocaleString() + " left";
    $("ai-meter").style.width = Math.min(100, ai.limit ? 100 * (ai.used + ai.reserved) / ai.limit : 100) + "%";
    if (!formsLoaded && statusSettings) fillForms(ai);
  }

  function fillForms(ai) {
    var s = statusSettings;
    $("ai-provider").value = s.ai_provider; $("ai-model").value = s.ai_model; $("ai-base").value = s.ai_base_url;
    $("ai-effort").value = s.ai_effort; $("ai-nightly").value = s.ai_nightly_tokens; $("ai-song").value = s.ai_song_tokens;
    $("ai-reset").value = s.ai_reset_hour; $("ai-visitors").checked = s.ai_for_visitor_songs;
    $("ai-key").placeholder = ai.keySet ? "key saved (paste to replace)" : "paste your API key";
    $("ai-base-wrap").hidden = s.ai_provider !== "openai";
    ["songs_enabled", "visitor_youtube", "visitor_upload", "song_pause_show"].forEach(function (k) { $("set-" + k).checked = !!s[k]; });
    ["visitor_songs", "song_max_seconds", "song_cooldown_seconds", "audio_latency_ms"].forEach(function (k) { $("set-" + k).value = s[k]; });
    formsLoaded = true;
  }

  function refresh() {
    return Promise.all([req("GET", "songs"), req("GET", "status")]).then(function (r) {
      if (r[0] && r[0].library) { statusSettings = r[1].settings; data = r[0]; render(); }
    }).catch(function () {});
  }
  var tabBtn = document.querySelector('.pmh-tabs button[data-tab="songs"]');
  if (tabBtn) tabBtn.addEventListener("click", function () { refresh(); });

  function loop() {
    var on = !$("tab-songs").hidden;
    (on ? refresh() : Promise.resolve()).then(function () { setTimeout(loop, on ? 1000 : 3000); });
  }

  $("ai-provider").addEventListener("change", function () {
    $("ai-base-wrap").hidden = this.value !== "openai";
    if (this.value === "anthropic" && !/^claude-/.test($("ai-model").value)) $("ai-model").value = "claude-opus-5-5";
  });
  $("pmh-ai-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var problems = [];
    var ch = {
      ai_provider: $("ai-provider").value, ai_model: $("ai-model").value.trim(), ai_base_url: $("ai-base").value.trim(),
      ai_effort: $("ai-effort").value, ai_nightly_tokens: num("ai-nightly", "Max tokens per night", problems),
      ai_song_tokens: num("ai-song", "Max tokens per song", problems), ai_reset_hour: num("ai-reset", "Night starts at", problems),
      ai_for_visitor_songs: $("ai-visitors").checked,
    };
    if (problems.length) { msg("ai-msg", "Not saved — " + problems.join("; ")); return; }
    var key = $("ai-key").value.trim();
    if (key) ch.ai_key = key;
    msg("ai-msg", "Saving…");
    req("PUT", "settings", ch).then(function (r) {
      if (!r.ok) { msg("ai-msg", "Not saved — " + errText(r)); return; }
      $("ai-key").value = ""; msg("ai-msg", "Saved."); formsLoaded = false; refresh();
    });
  });
  $("pmh-song-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var ch = {};
    ["songs_enabled", "visitor_youtube", "visitor_upload", "song_pause_show"].forEach(function (k) { ch[k] = $("set-" + k).checked; });
    ch.visitor_songs = $("set-visitor_songs").value;
    ["song_max_seconds", "song_cooldown_seconds", "audio_latency_ms"].forEach(function (k) { ch[k] = parseInt($("set-" + k).value, 10); });
    req("PUT", "settings", ch).then(function (r) { msg("song-rules-msg", r.ok ? "Saved." : "Not saved — " + errText(r)); formsLoaded = false; });
  });
  $("pmh-yt-add").addEventListener("click", function () {
    var u = $("pmh-yt").value.trim(); if (!u) return;
    msg("pmh-song-msg", "Adding…");
    song("add_youtube", "", u).then(function (r) { if (r.ok) { $("pmh-yt").value = ""; msg("pmh-song-msg", "Added — preparing."); } });
  });
  $("pmh-file-add").addEventListener("click", function () {
    var f = $("pmh-music-file").value;
    if (f) song("add_file", "", f).then(function (r) { if (r.ok) msg("pmh-song-msg", "Added — preparing."); });
  });
  $("pmh-mp3").addEventListener("change", function () {
    var f = this.files[0]; if (!f) return;
    if (f.size > 25 * 1024 * 1024) { msg("pmh-song-msg", "MP3 must be under 25 MB."); return; }
    msg("pmh-song-msg", "Uploading…");
    var rd = new FileReader();
    rd.onload = function () {
      var b64 = String(rd.result).split(",")[1] || "";
      song("upload", "", { name: f.name, data: b64 }).then(function (r) { if (r.ok) msg("pmh-song-msg", "Uploaded — preparing."); });
    };
    rd.readAsDataURL(f);
    this.value = "";
  });
  $("pmh-song-stop").addEventListener("click", function () { song("stop"); });
  $("pmh-tools-install").addEventListener("click", function () {
    msg("pmh-song-msg", "Installing ffmpeg and numpy" + ($("ai-provider").value === "anthropic" ? " and the Claude library" : "") + " — this can take several minutes on a Pi.");
    song("install_tools", "", $("ai-provider").value === "anthropic");
  });
  $("pmh-ytdlp-install").addEventListener("click", function () {
    var b = this; b.disabled = true; msg("pmh-song-msg", "Downloading yt-dlp from GitHub…");
    song("install_ytdlp").then(function (r) { b.disabled = false; if (r.ok) msg("pmh-song-msg", "Installed yt-dlp " + (r.version || "")); });
  });
  loop();
})();
