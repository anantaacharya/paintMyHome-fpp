<?php
if (!function_exists('pmhAsset')) {
    // Versioned URL so browsers pick up a plugin update without a hard refresh.
    function pmhAsset($f) {
        $p = __DIR__ . '/' . $f;
        return 'plugin.php?plugin=fpp-paint-my-house&nopage=1&file=' . $f . '&v=' . (is_file($p) ? filemtime($p) : 0);
    }
}
?>
<link rel="stylesheet" href="<?= pmhAsset('www/owner.css') ?>">
<div id="pmh" class="pmh">
  <div class="pmh-head">
    <h2>Paint My House</h2>
    <div class="pmh-head-right">
      <span id="pmh-service" class="pmh-badge">connecting…</span>
      <button class="buttons" id="pmh-restart" title="Restart the Paint My House service">Restart service</button>
    </div>
  </div>

  <div id="pmh-alert" class="pmh-alert" hidden></div>

  <nav class="pmh-tabs" role="tablist">
    <button class="on" data-tab="paint">Paint</button>
    <button data-tab="songs">Songs &amp; AI 🎵</button>
    <button data-tab="visitors">Visitors &amp; security</button>
    <button data-tab="settings">Settings &amp; setup</button>
  </nav>

  <!-- ============================================================ PAINT -->
  <section class="pmh-tab" id="tab-paint">
    <div class="pmh-paint">
      <div class="pmh-stage">
        <canvas id="pmh-canvas" aria-label="House layout canvas"></canvas>
        <p class="pmh-hint" id="pmh-hint"></p>
      </div>
      <aside class="pmh-side">
        <div class="pmh-group">
          <h4>Tools</h4>
          <div class="pmh-tools" id="pmh-tools">
            <button data-tool="brush" class="on">Brush</button>
            <button data-tool="erase">Erase</button>
            <button data-tool="fillmodel">Fill prop</button>
            <button data-tool="line">Line</button>
            <button data-tool="rect">Box</button>
            <button data-tool="ellipse">Circle</button>
            <button data-tool="star">Star</button>
            <button data-tool="gradient">Fade</button>
            <button data-tool="text">Text</button>
            <button data-tool="image">Picture</button>
            <button data-tool="effect" class="pmh-fx-tool">Effects ✨</button>
          </div>
          <div class="pmh-row">
            <label>Color <input type="color" id="pmh-color" value="#ff2a2a"></label>
            <label id="pmh-color2-wrap" hidden>to <input type="color" id="pmh-color2" value="#2a6bff"></label>
            <label class="pmh-grow">Size <input type="range" id="pmh-size" min="2" max="80" value="14"></label>
            <label><input type="checkbox" id="pmh-fill" checked> Solid</label>
          </div>
        </div>

        <div class="pmh-group" id="pmh-fx-panel" hidden>
          <h4>Effects</h4>
          <div id="pmh-fx-list" class="pmh-fx-list"></div>
          <div class="pmh-row">
            <label class="pmh-grow">Speed <input type="range" id="pmh-fx-speed" min="1" max="100" value="50"></label>
            <label class="pmh-grow">Size <input type="range" id="pmh-fx-size" min="1" max="100" value="50"></label>
          </div>
          <div class="pmh-row"><button id="pmh-fx-all">Whole house</button></div>
          <p class="pmh-muted">Uses Color and "to" color. Tap a prop to apply. Painting over a pixel replaces its effect. Strobe and Police are owner-only.</p>
        </div>

        <div class="pmh-group" id="pmh-text-panel" hidden>
          <h4>Text <span class="pmh-muted">(owner only)</span></h4>
          <input type="text" id="pmh-text" maxlength="200" placeholder="Merry Christmas!" class="pmh-input">
          <div class="pmh-row">
            <label>Font
              <select id="pmh-font">
                <option value="bold {s}px sans-serif">Sans bold</option>
                <option value="{s}px sans-serif">Sans</option>
                <option value="bold {s}px serif">Serif bold</option>
                <option value="bold {s}px monospace">Mono bold</option>
                <option value="italic bold {s}px cursive">Script</option>
              </select>
            </label>
            <label>Height <input type="number" id="pmh-text-size" min="4" max="2000" value="120" class="pmh-num"></label>
          </div>
          <div class="pmh-row">
            <label>Color
              <select id="pmh-text-colormode">
                <option value="solid">Solid</option>
                <option value="rainbow">Rainbow</option>
                <option value="gradient">Fade (color → to)</option>
              </select>
            </label>
            <label>Motion
              <select id="pmh-text-motion">
                <option value="static">Still</option>
                <option value="left">Scroll left</option>
                <option value="right">Scroll right</option>
                <option value="up">Scroll up</option>
              </select>
            </label>
            <label>Speed <input type="number" id="pmh-text-speed" min="10" max="2000" value="150" class="pmh-num"></label>
          </div>
          <p class="pmh-muted">Tap the house where the text should be centered (for scrolling text, tap sets the line it scrolls on).</p>
        </div>

        <div class="pmh-group" id="pmh-image-panel" hidden>
          <h4>Picture <span class="pmh-muted">(owner only)</span></h4>
          <input type="file" id="pmh-image-file" accept="image/png,image/jpeg,image/gif,image/webp">
          <div class="pmh-row">
            <label><input type="checkbox" id="pmh-image-dark" checked> Let the show through dark areas</label>
          </div>
          <div class="pmh-row">
            <label>Fit
              <select id="pmh-image-fit">
                <option value="contain">Whole picture</option>
                <option value="cover">Fill the box</option>
                <option value="stretch">Stretch</option>
              </select>
            </label>
            <button id="pmh-image-whole" disabled>Put on whole house</button>
          </div>
          <p class="pmh-muted" id="pmh-image-info">Choose a picture, then drag a box on the house (or use the whole house). Animated GIFs play as a loop where your browser supports it.</p>
        </div>

        <div class="pmh-group">
          <h4>Lights</h4>
          <div class="pmh-row">
            <button id="pmh-all">Paint everything</button>
            <button id="pmh-clear">Clear my painting</button>
          </div>
          <div class="pmh-row">
            <button id="pmh-release" class="pmh-danger">Release all to show</button>
          </div>
        </div>

        <div class="pmh-group">
          <h4>Looks</h4>
          <div class="pmh-row">
            <input type="text" id="pmh-look-name" maxlength="40" placeholder="Look name" class="pmh-input pmh-grow">
            <button id="pmh-look-save">Save</button>
          </div>
          <ul id="pmh-looks" class="pmh-list"></ul>
        </div>
      </aside>
    </div>
  </section>

  <!-- ============================================================ SONGS -->
  <section class="pmh-tab" id="tab-songs" hidden>
    <div class="pmh-cards">
      <div class="pmh-card">
        <h3>Now playing</h3>
        <p id="pmh-now" class="pmh-state">Nothing</p>
        <div class="pmh-progress"><div id="pmh-now-bar"></div></div>
        <div class="pmh-row"><button id="pmh-song-stop" class="pmh-danger">Stop song</button></div>
        <h3>Up next</h3>
        <ol id="pmh-song-queue" class="pmh-list"></ol>
        <p id="pmh-player-error" class="pmh-muted"></p>
      </div>

      <div class="pmh-card">
        <h3>Add a song</h3>
        <label>YouTube link
          <input type="text" id="pmh-yt" class="pmh-input" placeholder="https://www.youtube.com/watch?v=…"></label>
        <div class="pmh-row"><button id="pmh-yt-add">Add</button></div>
        <p class="pmh-muted">The song's audio is downloaded only temporarily, to build the light sequence and play it on the house. It is deleted right after it plays (or within 24 hours if it doesn't play) and is never shared or published. Only the light-show timing (beats and sections) is kept. Replaying it later downloads the audio again (no extra AI tokens).</p>
        <label>Upload an MP3 you own <input type="file" id="pmh-mp3" accept="audio/mpeg,.mp3"></label>
        <label>Or from FPP's music folder
          <select id="pmh-music-file"><option value="">(choose)</option></select></label>
        <div class="pmh-row"><button id="pmh-file-add">Add</button></div>
        <p class="pmh-muted">Each song is downloaded or converted once, analyzed on this FPP (tempo, beats, sections), then given a light show plan by AI (if set up) or by the built-in automatic planner. YouTube downloads go against YouTube's terms of service; only play music you have the right to play publicly.</p>
        <p id="pmh-song-msg" class="pmh-muted"></p>
        <h4>Tools on this FPP</h4>
        <p id="pmh-song-tools" class="pmh-muted"></p>
        <div class="pmh-row">
          <button id="pmh-tools-install">Install song tools</button>
          <button id="pmh-ytdlp-install">Install YouTube downloader</button>
        </div>
        <pre id="pmh-tools-log" class="pmh-log" hidden></pre>
      </div>

      <div class="pmh-card pmh-wide">
        <h3>Waiting for your OK</h3>
        <ul id="pmh-song-waiting" class="pmh-list"></ul>
        <h3>Song library</h3>
        <table class="pmh-table">
          <thead><tr><th>Song</th><th>Status</th><th>Show</th><th>Visitors</th><th></th></tr></thead>
          <tbody id="pmh-song-lib"></tbody>
        </table>
      </div>

      <form class="pmh-card pmh-wide" id="pmh-ai-form">
        <h3>AI show designer</h3>
        <p class="pmh-muted">Audio analysis is free and local. AI only writes the choreography plan, once per song (a few thousand tokens), and never goes over the limits below. When the limit is used up, songs get the automatic plan instead.</p>
        <div class="pmh-grid">
          <label>Provider
            <select id="ai-provider">
              <option value="none">Off — automatic plans only</option>
              <option value="anthropic">Claude (Anthropic API)</option>
              <option value="openai">OpenAI-compatible endpoint</option>
            </select></label>
          <label>Model <input type="text" id="ai-model" class="pmh-input" placeholder="claude-opus-5-5"></label>
          <label id="ai-base-wrap">Endpoint URL <input type="text" id="ai-base" class="pmh-input" placeholder="https://api.openai.com/v1"></label>
          <label>API key <input type="password" id="ai-key" class="pmh-input" autocomplete="off" placeholder="leave blank to keep"></label>
          <label>Thinking effort
            <select id="ai-effort"><option value="low">Low (fewest tokens)</option><option value="medium">Medium</option><option value="high">High</option></select></label>
          <label>Max tokens per night <input type="number" id="ai-nightly" min="0" max="10000000" class="pmh-num"></label>
          <label>Max tokens per song <input type="number" id="ai-song" min="2000" max="200000" class="pmh-num"></label>
          <label>Night starts at (hour, 0–23) <input type="number" id="ai-reset" min="0" max="23" class="pmh-num"></label>
          <label><input type="checkbox" id="ai-visitors"> Use AI for visitors' songs too</label>
        </div>
        <p id="ai-usage" class="pmh-state"></p>
        <div class="pmh-meter"><div id="ai-meter"></div></div>
        <div class="pmh-row"><button type="submit" class="buttons btn-success">Save AI settings</button> <span id="ai-msg" class="pmh-muted"></span></div>
      </form>

      <form class="pmh-card pmh-wide" id="pmh-song-form">
        <h3>Song rules</h3>
        <div class="pmh-grid">
          <label><input type="checkbox" id="set-songs_enabled"> Songs on</label>
          <label>Visitor song requests
            <select id="set-visitor_songs"><option value="off">Off</option><option value="approve">Need my OK first</option><option value="auto">Play automatically</option></select></label>
          <label><input type="checkbox" id="set-visitor_youtube"> Visitors may paste YouTube links</label>
          <label><input type="checkbox" id="set-visitor_upload"> Visitors may upload MP3s</label>
          <label>Longest song (seconds) <input type="number" id="set-song_max_seconds" min="30" max="900" class="pmh-num"></label>
          <label>One request per phone every (s) <input type="number" id="set-song_cooldown_seconds" min="0" max="86400" class="pmh-num"></label>
          <label><input type="checkbox" id="set-song_pause_show"> Pause my running show during songs</label>
          <label>Audio delay (ms, + if lights are early) <input type="number" id="set-audio_latency_ms" min="-2000" max="3000" class="pmh-num"></label>
        </div>
        <div class="pmh-row"><button type="submit" class="buttons btn-success">Save song rules</button> <span id="song-rules-msg" class="pmh-muted"></span></div>
      </form>
    </div>
  </section>

  <!-- ========================================================= VISITORS -->
  <section class="pmh-tab" id="tab-visitors" hidden>
    <div class="pmh-cards">
      <div class="pmh-card">
        <h3>Visitor access</h3>
        <p id="pmh-open-state" class="pmh-state"></p>
        <div class="pmh-code" id="pmh-code-wrap">
          <div class="pmh-muted">Current code</div>
          <div id="pmh-code" class="pmh-code-digits">------</div>
          <div class="pmh-muted">changes in <span id="pmh-code-ttl">–</span></div>
        </div>
        <p class="pmh-muted">Visitor page: <a id="pmh-join-url" target="_blank" rel="noopener"></a></p>
        <div class="pmh-row">
          <a class="buttons" id="pmh-sign" target="_blank" rel="noopener">Open QR sign (for a TV / tablet)</a>
          <button id="pmh-toggle-visitors"></button>
        </div>
        <div class="pmh-row">
          <button id="pmh-regen" class="pmh-danger" title="New secret: all old codes, QR codes and visitor sessions stop working">Reset codes &amp; sign everyone out</button>
        </div>
      </div>

      <div class="pmh-card">
        <h3>Painting now</h3>
        <div id="pmh-active" class="pmh-muted">Nobody</div>
        <div class="pmh-row">
          <button id="pmh-extend">+1 minute</button>
          <button id="pmh-kick" class="pmh-danger">End their turn</button>
          <button id="pmh-clear-visitor">Clear visitor paint</button>
        </div>
        <h3>In line</h3>
        <ol id="pmh-queue" class="pmh-list"></ol>
        <button id="pmh-clear-queue">Clear the line</button>
      </div>

      <div class="pmh-card" id="pmh-net-card">
        <h3>Internet access</h3>
        <p class="pmh-muted">Let people paint from anywhere through a free Cloudflare Tunnel. Nothing is opened on your router.</p>
        <label>Mode
          <select id="pmh-tunnel-mode">
            <option value="off">Off — home network only</option>
            <option value="quick">Quick tunnel — free random https address</option>
            <option value="token">My Cloudflare tunnel — fixed address</option>
          </select>
        </label>
        <div id="pmh-tunnel-token-wrap" hidden>
          <label>Tunnel token <input type="password" id="pmh-tunnel-token" class="pmh-input" autocomplete="off" placeholder="paste from Cloudflare (leave blank to keep)"></label>
          <label>Public hostname <input type="text" id="pmh-tunnel-host" class="pmh-input" placeholder="paint.example.com"></label>
        </div>
        <label><input type="checkbox" id="pmh-visitor-lan"> Also allow visitors on my home network</label>
        <div class="pmh-row">
          <button id="pmh-tunnel-save">Apply</button>
          <button id="pmh-cf-install">Install Cloudflare connector</button>
          <button id="pmh-tunnel-restart">Restart tunnel</button>
        </div>
        <p id="pmh-tunnel-state" class="pmh-state"></p>
        <p class="pmh-muted" id="pmh-tunnel-url"></p>
        <p class="pmh-muted" id="pmh-tunnel-msg"></p>
      </div>

      <div class="pmh-card pmh-wide">
        <h3>Activity</h3>
        <ul id="pmh-events" class="pmh-list pmh-events"></ul>
      </div>
    </div>
  </section>

  <!-- ========================================================= SETTINGS -->
  <section class="pmh-tab" id="tab-settings" hidden>
    <div class="pmh-cards">
      <div class="pmh-card">
        <h3>1. House layout</h3>
        <p id="pmh-layout-info" class="pmh-muted"></p>
        <p class="pmh-muted">Comes from xLights: set up a Virtual Display / upload your layout with FPP Connect so FPP has <code>config/virtualdisplaymap</code>.</p>
        <button id="pmh-reload-layout">Reload layout</button>
      </div>
      <div class="pmh-card">
        <h3>2. Overlay model</h3>
        <p id="pmh-model-info" class="pmh-muted">Checking…</p>
        <label>Model name <input type="text" id="set-model_name" class="pmh-input" maxlength="40"></label>
        <button id="pmh-install-model">Create / update overlay model</button>
        <p class="pmh-muted">Adds one Pixel Overlay Model covering your layout's channels. FPP must restart (fppd) to load it.</p>
      </div>

      <form class="pmh-card pmh-wide" id="pmh-settings-form">
        <h3>Visitor rules</h3>
        <div class="pmh-grid">
          <label><input type="checkbox" id="set-visitor_enabled"> Visitors can paint</label>
          <label>Turn length (seconds) <input type="number" id="set-session_seconds" min="15" max="1800" class="pmh-num"></label>
          <label>Wait before painting again (s) <input type="number" id="set-cooldown_seconds" min="0" max="3600" class="pmh-num"></label>
          <label>Max people in line <input type="number" id="set-max_queue" min="1" max="500" class="pmh-num"></label>
          <label>Max visitor brightness (10–255) <input type="number" id="set-visitor_max_brightness" min="10" max="255" class="pmh-num"></label>
          <label>When a turn ends
            <select id="set-visitor_end"><option value="clear">Clear their painting</option><option value="keep">Keep it until the next person</option></select></label>
          <label>Unpainted lights
            <select id="set-background"><option value="show">Keep playing the show</option><option value="black">Turn off</option></select></label>
        </div>
        <h3>Hours</h3>
        <div class="pmh-grid">
          <label><input type="checkbox" id="set-hours_enabled"> Only during these hours</label>
          <label>From <input type="time" id="set-hours_start"></label>
          <label>Until <input type="time" id="set-hours_end"></label>
        </div>
        <h3>Security</h3>
        <div class="pmh-grid">
          <label><input type="checkbox" id="set-code_enabled"> Rotating code / QR</label>
          <label>Code changes every (s) <input type="number" id="set-code_period_seconds" min="30" max="86400" class="pmh-num"></label>
          <label><input type="checkbox" id="set-pin_enabled"> Static PIN also works</label>
          <label>New PIN <input type="password" id="pmh-pin" maxlength="32" autocomplete="new-password" placeholder="leave blank to keep" class="pmh-input"></label>
          <label><span id="pmh-pin-state" class="pmh-muted"></span> <button type="button" id="pmh-pin-clear">Remove PIN</button></label>
        </div>
        <h3>Network</h3>
        <div class="pmh-grid">
          <label>Visitor port <input type="number" id="set-visitor_port" min="1024" max="65535" class="pmh-num"></label>
          <label>Public URL for the QR (optional) <input type="text" id="set-public_url" class="pmh-input" placeholder="http://192.168.1.50:8099"></label>
          <label>Load this look at startup <select id="set-startup_look"></select></label>
        </div>
        <h3>Props visitors may paint</h3>
        <p class="pmh-muted">None ticked = all props.</p>
        <div id="pmh-models" class="pmh-models"></div>
        <div class="pmh-row">
          <button type="submit" class="buttons btn-success">Save settings</button>
          <span id="pmh-settings-msg" class="pmh-muted"></span>
        </div>
      </form>
    </div>
  </section>
</div>
<script src="<?= pmhAsset('www/paint.js') ?>"></script>
<script src="<?= pmhAsset('www/owner.js') ?>"></script>
<script src="<?= pmhAsset('www/owner-songs.js') ?>"></script>
