(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var screens = ["loading", "closed", "join", "queue", "paint", "bye"];
  var painter = null, polling = false, pollTimer = null, frameV = -1, animating = false, current = "loading", wasActive = false, lastFrame = null, fails = 0;
  var SWATCHES = ["#ff2a2a", "#ff8a00", "#ffd400", "#2ad04b", "#00c8ff", "#2a6bff", "#9b3cff", "#ff3cc8", "#ffffff", "#ffb36b"];

  function show(name) {
    current = name;
    screens.forEach(function (s) { $("screen-" + s).hidden = s !== name; });
    document.body.classList.toggle("painting", name === "paint");
    if (name === "paint" && painter) painter.fit();
  }

  function api(path, body) {
    var o = { credentials: "same-origin", headers: {} };
    if (body !== undefined) {
      o.method = "POST";
      o.headers["Content-Type"] = "application/json";
      o.headers["X-PMH"] = "1";
      o.body = JSON.stringify(body);
    }
    return fetch(path, o).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) { j._status = r.status; return j; });
    });
  }

  function fmt(sec) {
    sec = Math.max(0, sec | 0);
    var m = Math.floor(sec / 60), s = sec % 60;
    return m + ":" + (s < 10 ? "0" : "") + s;
  }

  function onStatus(st) {
    if (st.state === "active") {
      wasActive = true;
      $("timer").hidden = false;
      $("timer").textContent = fmt(st.timeLeft) + " left";
      $("timer").classList.toggle("warn", st.timeLeft <= 15);
      if (current !== "paint") startPainting();
    } else if (st.state === "queued") {
      $("timer").hidden = true;
      $("queue-pos").textContent = "#" + st.position;
      $("queue-wait").textContent = st.position <= 1 ? "You're next!" : "About " + Math.ceil(st.waitSeconds / 60) + " min to go";
      if (current !== "queue") show("queue");
    } else {
      $("timer").hidden = true;
      stopPolling();
      if (wasActive) { wasActive = false; show("bye"); } else if (current === "queue" || current === "paint") show("bye");
    }
  }

  // Poll instead of a live stream: works through Cloudflare and any proxy.
  function connect() {
    if (polling) return;
    polling = true; fails = 0;
    tick();
  }
  function stopPolling() { polling = false; clearTimeout(pollTimer); }
  function tick() {
    if (!polling) return;
    api("/api/poll?v=" + frameV).then(function (r) {
      if (r._status === 401) { onStatus({ state: "none" }); return; }
      if (r._status !== 200) throw new Error("poll " + r._status);
      fails = 0;
      animating = !!r.animating;
      if (r.frame) { frameV = r.frame.v; lastFrame = r.frame; if (painter) painter.setFrame(lastFrame); }
      onStatus(r.status);
    }).catch(function () { fails++; }).then(function () {
      if (!polling) return;
      var wait = current === "paint" ? (animating ? 200 : 400) : 1000;
      if (document.hidden) wait = 3000;
      if (fails) wait = Math.min(15000, 1000 * Math.pow(2, fails));
      pollTimer = setTimeout(tick, wait);
    });
  }

  function startPainting() {
    if (painter) { show("paint"); return; }
    api("/api/layout").then(function (L) {
      if (L._status !== 200) { show("join"); return; }
      show("paint");
      painter = PMH.createPainter($("house"), {
        layout: L,
        fitAspect: true,
        maxBrightness: L.maxBrightness,
        send: function (ops) {
          return api("/api/paint", { ops: ops }).then(function (r) {
            if (r._status === 409 || r._status === 401) onStatus({ state: "none" });
          });
        },
      });
      if (lastFrame) painter.setFrame(lastFrame);
      wireTools();
    });
  }

  function wireTools() {
    var st = painter.state;
    var sw = $("swatches");
    SWATCHES.forEach(function (c) {
      var b = document.createElement("button");
      b.style.background = c; b.title = c; b.setAttribute("aria-label", "color " + c);
      b.addEventListener("click", function () { st.color = c; $("color").value = c; mark(); });
      sw.appendChild(b);
    });
    function mark() {
      Array.prototype.forEach.call(sw.children, function (b) { b.classList.toggle("on", b.title === st.color); });
    }
    mark();
    Array.prototype.forEach.call($("tools").querySelectorAll("button"), function (b) {
      b.addEventListener("click", function () {
        st.tool = b.dataset.tool;
        Array.prototype.forEach.call($("tools").children, function (x) { x.classList.toggle("on", x === b); });
        $("color2-wrap").hidden = st.tool !== "gradient" && st.tool !== "effect";
        $("fx-panel").hidden = st.tool !== "effect";
      });
    });
    $("color").addEventListener("input", function (e) { st.color = e.target.value; mark(); });
    $("color2").addEventListener("input", function (e) { st.color2 = e.target.value; });
    $("size").addEventListener("input", function (e) { st.size = +e.target.value; });
    st.size = +$("size").value;
    $("fill").addEventListener("change", function (e) { st.fill = e.target.checked; });
    $("all").addEventListener("click", function () { painter.fillAll(); });
    $("clear").addEventListener("click", function () { painter.clear(); });
    $("done").addEventListener("click", leave);
    // effects
    var fxBox = $("fx-list");
    (painter.layout.effects || []).forEach(function (fx, k) {
      var b = document.createElement("button");
      b.textContent = fx.label; b.dataset.fx = fx.id;
      if (k === 0) { b.classList.add("on"); st.fx = fx.id; }
      b.addEventListener("click", function () {
        st.fx = fx.id;
        Array.prototype.forEach.call(fxBox.children, function (x) { x.classList.toggle("on", x === b); });
      });
      fxBox.appendChild(b);
    });
    $("fx-speed").addEventListener("input", function (e) { st.fxSpeed = +e.target.value; });
    $("fx-size").addEventListener("input", function (e) { st.fxSize = +e.target.value; });
    $("fx-all").addEventListener("click", function () { painter.effectAll(); });
    wireSongs();
  }

  // ------------------------------------------------------------- songs
  var songTimer = null;
  function wireSongs() {
    $("song-open").addEventListener("click", function () {
      var p = $("song-panel"); p.hidden = !p.hidden;
      songTick();  // refresh now and switch to the fast/slow timer
    });
    $("song-yt-go").addEventListener("click", function () {
      var u = $("song-yt").value.trim(); if (!u) return;
      requestSong({ kind: "youtube", value: u });
    });
    $("song-file").addEventListener("change", function () {
      var f = this.files[0]; this.value = "";
      if (!f) return;
      $("song-err").textContent = "";
      if (!$("song-rights").checked) { $("song-err").textContent = "Please confirm you have the right to play this song."; return; }
      if (f.size > 25 * 1024 * 1024) { $("song-err").textContent = "MP3 must be under 25 MB."; return; }
      $("song-note").textContent = "Uploading…";
      fetch("/api/song/upload", { method: "POST", credentials: "same-origin", body: f,
        headers: { "Content-Type": "audio/mpeg", "X-PMH": "1", "X-PMH-Rights": "1", "X-PMH-Filename": f.name.replace(/[^\w .,'()&-]/g, "").slice(0, 100) } })
        .then(function (r) { return r.json(); }).then(songResult)
        .catch(function () { $("song-err").textContent = "Upload failed."; $("song-note").textContent = ""; });
    });
    songTick();
  }
  function songResult(r) {
    $("song-note").textContent = "";
    if (!r.ok) { $("song-err").textContent = r.error || "Couldn't add that song."; return; }
    $("song-err").textContent = "";
    $("song-yt").value = "";
    songTick();
  }
  function requestSong(body) { $("song-err").textContent = ""; api("/api/song", body).then(songResult); }
  function loadSongs() {
    return api("/api/songs").then(function (d) {
      if (d._status !== 200) return;
      $("song-open").hidden = !d.enabled;
      $("song-now").textContent = d.nowPlaying ? "Now playing: " + d.nowPlaying : "";
      var mine = d.mine, txt = "";
      if (mine) {
        txt = { waiting: "“" + mine.title + "” is waiting for the owner's OK.", queued: "Getting “" + mine.title + "” ready…",
          downloading: "Downloading “" + mine.title + "”…", analyzing: "Listening to “" + mine.title + "”…",
          planning: "Designing the light show for “" + mine.title + "”…",
          ready: "“" + mine.title + "” is ready" + (mine.position ? " — #" + mine.position + " in the song line." : "."),
          playing: "▶ Your song “" + mine.title + "” is playing on the house!", error: "Sorry, “" + mine.title + "” didn't work: " + mine.error }[mine.status] || "";
      }
      $("song-mine").textContent = txt;
      var can = d.canRequest && !mine;
      $("song-pick-wrap").hidden = !can || !d.library.length;
      $("song-yt-wrap").hidden = !can || !d.youtube;
      $("song-up-wrap").hidden = !can || !d.upload;
      if (can && (d.youtube || d.upload)) $("song-note").textContent = "Songs up to " + d.maxMinutes + " min." + (d.approval ? " The owner OKs new songs first." : "");
      else if (!mine) $("song-note").textContent = d.canRequest ? "" : "You can pick a song during your painting turn.";
      var box = $("song-list"), key = d.library.map(function (x) { return x.id; }).join("|");
      if (box.dataset.key !== key) {
        box.dataset.key = key; box.textContent = "";
        d.library.forEach(function (x) {
          var b = document.createElement("button");
          b.textContent = "♪ " + x.title + (x.duration ? "  (" + fmt(x.duration) + ")" : "");
          b.addEventListener("click", function () { requestSong({ kind: "pick", value: x.id }); });
          box.appendChild(b);
        });
      }
    });
  }
  function songTick() {
    clearTimeout(songTimer);
    var open = !$("song-panel").hidden;
    (open || current === "paint" ? loadSongs() : Promise.resolve()).catch(function () {}).then(function () {
      songTimer = setTimeout(songTick, open ? 3000 : 15000);
    });
  }

  function leave() {
    api("/api/leave", {}).then(function () { wasActive = false; onStatus({ state: "none" }); show("bye"); });
  }
  $("leave-q").addEventListener("click", leave);

  $("join-form").addEventListener("submit", function (e) {
    e.preventDefault();
    $("join-error").textContent = "";
    var btn = e.target.querySelector("button");
    btn.disabled = true;
    api("/api/join", { code: $("code").value.trim(), pin: $("pin").value.trim(), nick: $("nick").value.trim() })
      .then(function (r) {
        btn.disabled = false;
        if (!r.ok) { $("join-error").textContent = r.error || "Couldn't join."; return; }
        history.replaceState(null, "", "/");
        onStatus(r);
        connect();
      })
      .catch(function () { btn.disabled = false; $("join-error").textContent = "Network problem — try again."; });
  });

  function boot() {
    var q = new URLSearchParams(location.search);
    var c = q.get("c");
    if (c && /^\d{6}$/.test(c)) $("code").value = c;
    api("/api/status").then(function (st) {
      if (st.state === "active" || st.state === "queued") { onStatus(st); connect(); return; }
      if (!st.open) { $("closed-msg").textContent = st.closedReason || "Painting isn't open right now."; show("closed"); return; }
      $("code-wrap").hidden = !st.needCode;
      $("pin-wrap").hidden = !st.pinAllowed;
      if (!st.needCode) $("pin").placeholder = "PIN from the sign";
      show("join");
      // QR code already carried the code: join in one tap
      if (c && st.needCode) $("nick").focus();
    }).catch(function () { $("closed-msg").textContent = "Can't reach the lights right now. Try again in a moment."; show("closed"); });
  }
  boot();
})();
