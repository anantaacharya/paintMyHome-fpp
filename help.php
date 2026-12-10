<div class="pmh-help" style="max-width: 860px">
<h2>Paint My House – Help</h2>

<h3>Set up (once)</h3>
<ol>
  <li><b>Get your layout onto FPP.</b> In xLights, upload your layout to this FPP (FPP Connect, or set up a Virtual Display) so FPP has <code>config/virtualdisplaymap</code>. Then open <i>Status/Control → Paint My House → Settings &amp; setup</i> and press <b>Reload layout</b>.</li>
  <li><b>Create the overlay model.</b> Press <b>Create / update overlay model</b>. It adds one Pixel Overlay Model (default name <code>PaintMyHouse</code>) that covers your layout's channels. Restart FPP when it asks.</li>
  <li><b>Choose visitor rules</b> (turn length, hours, brightness cap, which props visitors may paint) and <b>Save settings</b>.</li>
  <li><b>Put up the sign.</b> Open <i>Visitors &amp; security → Open QR sign</i> on a TV or tablet people can see, or print the visitor address and use a PIN.</li>
</ol>

<h3>Owner mode</h3>
<p>The <b>Paint</b> tab is yours: brush, eraser, fill a prop, line, box, circle, star and fade, plus two tools only you have:</p>
<ul>
  <li><b>Text</b> – type, pick a font, height and colors (solid, rainbow or fade), then tap the house to place it. Choose a scroll direction to make it move.</li>
  <li><b>Picture</b> – choose a PNG, JPEG, GIF or WebP, then drag a box on the house or press <i>Put on whole house</i>. Animated GIFs loop (in browsers with ImageDecoder, e.g. Chrome/Edge). Tick “let the show through dark areas” so black parts of the picture don't blank the lights.</li>
</ul>
<p><b>Effects ✨</b> – animated, WLED-style: Rainbow, Rainbow wave, Color waves, Breathe, Color wipe, Chase, Meteor, Twinkle, Sparkle, Fire, Candy cane, Snowfall, plus Strobe and Police (owner only, because they flash). Pick one, set speed/size and the two colors, then tap a prop or press <i>Whole house</i>. Effects follow your real layout: waves sweep across the house, chases run along each prop's wiring, fire burns hotter near the ground. Painting over a pixel replaces its effect. Visitors get every effect except the flashing ones.</p>
<p>Save what you made as a <b>Look</b> to bring it back later or load it at startup. <b>Release all to show</b> clears everything and hands the lights back to your sequence. Visitors paint on top of your painting; clearing theirs never touches yours.</p>

<h3>Songs &amp; AI light shows 🎵</h3>
<p>Add a song by YouTube link, by uploading an MP3, or from FPP's music folder (<i>Songs &amp; AI</i> tab). The plugin then:</p>
<ol>
  <li>downloads/converts it once into FPP's music folder (<code>pmh-….mp3</code>);</li>
  <li><b>analyzes it on the FPP</b> – tempo, beats, bar lines, sections (verse/chorus repeats) and loudness – free, no internet needed;</li>
  <li>designs the show: if AI is set up, the AI turns that analysis into a choreography plan (which effect and colors each prop gets in each section, and whether it pumps with the bass, kicks on beats or sparkles on drum hits); otherwise the built-in automatic planner does it.</li>
</ol>
<p>When a song plays, FPP plays the audio (your speakers or FM transmitter) and the plugin renders the show live, in time with the music. Your running playlist is paused and resumed afterwards. If the lights look early or late, adjust <i>Audio delay</i>. Visitors' painting still goes on top.</p>
<p><b>First time:</b> press <b>Install song tools</b> on the Songs tab. It installs ffmpeg and numpy (and the Claude library if you chose Claude) and shows its progress. These are optional so that the plugin itself always installs; if the official Claude library can't be installed on your board (common on 32-bit Raspberry Pi images), Claude still works through the plugin's built-in connection, with the same token limits.</p>
<p><b>YouTube audio is temporary.</b> It is downloaded only to build the light sequence and play the song on the house, deleted right after it plays (or within 24 hours if it never plays), and never shared or published. Only the light-show timing (beats, sections, loudness curves) and the show plan are kept, so replaying a YouTube song downloads it again but costs no AI tokens. Uploaded MP3s and songs from FPP's music folder stay until you delete them.</p>
<p><b>YouTube</b>: press <i>Install YouTube downloader</i> once (yt-dlp from GitHub; press it again if YouTube downloads start failing – it needs updates now and then). Downloading from YouTube is against YouTube's terms of service, and playing music in public may need a licence: only play songs you have the right to play.</p>
<p><b>Visitors</b> can, during their painting turn, pick a song from your library (tick <i>Visitors</i> on a song), paste a YouTube link, or upload an MP3 they say they own. With <i>Need my OK first</i> (the default) nothing is downloaded or played until you press Approve – you see the title and link first. Limits: one request per phone per 20 minutes, 5 songs being prepared at once, songs up to 6 minutes, uploads up to 25 MB (re-encoded before FPP touches them).</p>
<h4>AI and your token limit</h4>
<ul>
  <li>Choose <b>Claude</b> (paste an Anthropic API key; default model <code>claude-opus-5-5</code>) or any <b>OpenAI-compatible</b> endpoint (OpenAI, Google Gemini's OpenAI endpoint, a local Ollama at <code>http://…:11434/v1</code>, …).</li>
  <li>The AI only sees the song title, tempo, section timings and your prop names – never the audio. A plan costs a few thousand tokens and is made once per song, then kept.</li>
  <li><b>Hard limits:</b> <i>Max tokens per night</i> (the night starts at the hour you choose) and <i>Max tokens per song</i>. Before each call the plugin counts the request exactly (Claude) or estimates it high (others), caps the reply so the total fits both limits, and reserves that worst case before sending. If it doesn't fit, no call is made and the song gets the automatic plan. For OpenAI-compatible services that report more usage than estimated, the real number is recorded, so the next songs get less room.</li>
  <li>The usage meter on the Songs tab shows tonight's total and each call.</li>
</ul>

<h3>Visitor mode and security</h3>
<ul>
  <li>Visitors use their phone at <code>http://&lt;this FPP&gt;:8099</code> on your network, or at your public address if Internet access is on (below). They never see FPP's own pages.</li>
  <li><b>Rotating code / QR:</b> a 6-digit code changes every few minutes (default 5). The QR sign always shows the current one, so only people who can see your house can join. The previous code keeps working for one extra period.</li>
  <li><b>Static PIN:</b> optional, for when you'd rather tell people a PIN. Stored only as a salted hash.</li>
  <li>One person paints at a time; others wait in line and watch live. Turns end automatically, and there's a wait before the same phone can join again.</li>
  <li>Five wrong codes from one address lock it out for 5 minutes; requests are rate-limited; visitors can only use the basic tools, only on the props you allow, and only up to your brightness cap.</li>
  <li><b>Reset codes &amp; sign everyone out</b> makes a new secret: old QR codes stop working at once.</li>
  <li>Owner controls run through FPP's own web server. If other people share your network, set a UI password in FPP (<i>Settings → UI</i>).</li>
  <li>On your home network the visitor page is plain HTTP. Through the Cloudflare Tunnel it is HTTPS.</li>
</ul>

<h3>Internet access (free Cloudflare Tunnel)</h3>
<p>Lets people paint from their phone's mobile data – no need to join your Wi-Fi – without opening any ports on your router. The FPP needs an internet connection.</p>
<ol>
  <li>Open <i>Visitors &amp; security → Internet access</i> and press <b>Install Cloudflare connector</b> (one-time download of Cloudflare's <code>cloudflared</code> from GitHub).</li>
  <li><b>Quick tunnel</b> (no account): choose it and press <b>Apply</b>. You get a free address like <code>https://three-random-words.trycloudflare.com</code>. It changes whenever the tunnel or FPP restarts – that's fine for the QR sign, which always shows the current address, but don't print it.</li>
  <li><b>Fixed address</b> (free Cloudflare account + a domain you own on Cloudflare): in the Cloudflare dashboard go to <i>Zero Trust → Networks → Tunnels → Create a tunnel</i> (type Cloudflared), copy the <b>token</b>, and add a <b>public hostname</b> such as <code>paint.yourdomain.com</code> pointing to <code>http://localhost:8099</code>. Paste the token and hostname here, choose <i>My Cloudflare tunnel</i> and press Apply.</li>
  <li>Untick <b>Also allow visitors on my home network</b> if you only want the internet address (then press Restart service).</li>
</ol>
<p><b>With internet access on, the code is what keeps strangers out.</b> Anyone who sees your sign – or a photo of it posted online – can join for one code period, so consider a shorter period (e.g. 120 seconds) and use <b>Reset codes</b> if a code leaks. Wrong codes are limited per visitor, and if many addresses guess at once joining pauses for a minute. Don't publish the PIN online.</p>

<h3>Troubleshooting</h3>
<ul>
  <li><b>“Service is not running”</b> – press <i>Restart service</i>, or check <code>logs/fpp-paint-my-house.log</code>.</li>
  <li><b>Painting shows on the canvas but not on the lights</b> – create the overlay model and restart FPP. If you changed your layout in xLights, press Reload layout and then Create / update overlay model again.</li>
  <li><b>Tunnel says “Problem”</b> – check the FPP has internet, press Restart tunnel, and for a fixed address re-check the token. The plugin log has cloudflared's messages.</li>
  <li><b>Effects look jerky on the lights</b> – very large layouts can be slow to animate on a Raspberry Pi; the plugin drops to 10 frames per second automatically. Apply effects to fewer props for smoother motion.</li>
  <li><b>A song shows “Error”</b> – read the message under it. YouTube errors usually mean the downloader needs updating (press Update YouTube downloader) or the video is too long. Press Retry after fixing.</li>
  <li><b>Song plays but the lights don't follow</b> – the overlay model must exist (Settings &amp; setup). Use Audio delay to line them up.</li>
  <li><b>Painted black does nothing</b> – with “Unpainted lights: keep playing the show”, black means “let the show through”. Choose “Turn off” to make unpainted lights dark instead.</li>
</ul>
</div>
