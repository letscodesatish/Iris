// Iris desktop app - main process.
// Two small windows instead of a full-screen overlay (which blocked clicks to other apps):
//   orb  : 150 px floating, draggable, always-on-top eye showing real state; never takes focus.
//   chat : normal window, opened by clicking the orb / tray / Ctrl+Alt+Space; streams answers.
// The main process also supervises the Python core and the voice daemon (restarts them if they die),
// so Iris keeps listening for as long as the laptop is on. The API token never reaches a renderer.
'use strict';
const { app, BrowserWindow, globalShortcut, ipcMain, screen, Tray, Menu, nativeImage, shell } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const http = require('http');

const ROOT = path.resolve(__dirname, '..');
const DATA = path.join(ROOT, 'data');
const TOKEN_FILE = path.join(DATA, 'token');
const PREFS_FILE = path.join(DATA, 'ui.json');
const ICON = path.join(__dirname, 'assets', 'iris.ico');
const VOICE_PY = path.join(ROOT, '.venv-voice', 'Scripts', 'python.exe');
const CAPTURE = process.argv.includes('--capture-evidence');
const ORB = 150;

let CONFIG = {};
try { CONFIG = JSON.parse(fs.readFileSync(path.join(DATA, 'config.json'), 'utf8')); } catch { /* core writes defaults */ }
const PORT = CONFIG.SERVER_PORT || 47821;

let prefs = { mic: true, autostart: null, orb: null };
try { prefs = { ...prefs, ...JSON.parse(fs.readFileSync(PREFS_FILE, 'utf8')) }; } catch { /* first run */ }
const savePrefs = () => { if (CAPTURE) return; try { fs.writeFileSync(PREFS_FILE, JSON.stringify(prefs, null, 2)); } catch { /* ignore */ } };

let orb = null, chat = null, tray = null, quitting = false;
let chatBusy = 0;

if (!CAPTURE && !app.requestSingleInstanceLock()) { app.exit(0); }
app.on('second-instance', () => showChat());
app.setAppUserModelId('Iris');

/* ------------------------------------------------------------------ core API */
function token() { try { return fs.readFileSync(TOKEN_FILE, 'utf8').trim(); } catch { return ''; } }

function api(method, p, body, timeoutMs = 120000) {
  return new Promise((resolve) => {
    const data = body ? Buffer.from(JSON.stringify(body)) : null;
    const req = http.request({ host: '127.0.0.1', port: PORT, path: p, method, timeout: timeoutMs,
      headers: { 'X-Iris-Token': token(), 'Content-Type': 'application/json', ...(data ? { 'Content-Length': data.length } : {}) } },
      (res) => { let s = ''; res.on('data', (c) => (s += c)); res.on('end', () => { try { resolve(JSON.parse(s)); } catch { resolve({ ok: false, text: 'bad response' }); } }); });
    req.on('error', (e) => resolve({ ok: false, offline: true, text: `Core offline: ${e.code || e.message}` }));
    req.on('timeout', () => { req.destroy(); resolve({ ok: false, text: 'Core timed out' }); });
    if (data) req.write(data);
    req.end();
  });
}

// Streaming ask: NDJSON lines {"delta"} ... {"done": true, ...reply}
function apiStream(text, onDelta, onStatus = () => {}) {
  return new Promise((resolve) => {
    const data = Buffer.from(JSON.stringify({ text, source: 'owner.text', stream: true }));
    let final = null, buf = '';
    const req = http.request({ host: '127.0.0.1', port: PORT, path: '/command', method: 'POST', timeout: 120000,
      headers: { 'X-Iris-Token': token(), 'Content-Type': 'application/json', 'Content-Length': data.length } }, (res) => {
      res.setEncoding('utf8');
      res.on('data', (c) => {
        buf += c;
        let i;
        while ((i = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, i); buf = buf.slice(i + 1);
          if (!line.trim()) continue;
          try {
            const d = JSON.parse(line);
            if ('delta' in d) onDelta(d.delta); else if (d.status) onStatus(d.status); else if (d.done) final = d;
          } catch { /* partial */ }
        }
      });
      res.on('end', () => resolve(final || { ok: false, text: 'No reply from the core.' }));
    });
    req.on('error', (e) => resolve({ ok: false, offline: true, text: `Core offline: ${e.code || e.message}` }));
    req.on('timeout', () => { req.destroy(); resolve({ ok: false, text: 'The answer took too long.' }); });
    req.write(data); req.end();
  });
}

async function coreUp() { const s = await api('GET', '/state', null, 1500); return !s.offline && s.uptime_s !== undefined; }

/* ------------------------------------------------------------------ process supervision */
function logFd(name) {
  const f = path.join(DATA, name);
  try { if (fs.statSync(f).size > 2 * 1024 * 1024) fs.truncateSync(f, 0); } catch { /* new file */ }
  return fs.openSync(f, 'a');
}

class Supervised {
  constructor(name, cmd, args, log, stdin = 'ignore') { Object.assign(this, { name, cmd, args, log, stdin }); this.proc = null; this.backoff = 2000; this.enabled = false; }
  start() {
    this.enabled = true;
    if (this.proc) return;
    const fd = logFd(this.log);
    const started = Date.now();
    this.proc = spawn(this.cmd, this.args, { cwd: ROOT, windowsHide: true, stdio: [this.stdin, fd, fd],
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });
    this.proc.on('exit', () => {
      this.proc = null;
      try { fs.closeSync(fd); } catch { /* closed */ }
      if (!this.enabled || quitting) return;
      // Crash loops back off (2 s doubling to 60 s); a long healthy run resets the delay.
      this.backoff = Date.now() - started > 60000 ? 2000 : Math.min(60000, this.backoff * 2);
      setTimeout(() => this.enabled && !quitting && this.start(), this.backoff);
    });
    this.proc.on('error', () => { /* exit handler restarts */ });
  }
  send(line) { if (this.proc && this.proc.stdin) { try { this.proc.stdin.write(line + '\n'); } catch { /* restarting */ } } }
  stop() { this.enabled = false; if (this.proc) { try { this.proc.kill(); } catch { /* gone */ } } }
  get running() { return !!this.proc; }
}

const core = new Supervised('core', 'python', ['-m', 'iris', 'serve'], 'core.log');
const voice = new Supervised('voice', VOICE_PY, ['-W', 'ignore', '-m', 'iris_voice', 'listen'], 'voice.log', 'pipe');

// Push-to-talk: the next sentence is taken without the wake word (turns the mic on if it was off).
function listenNow() {
  if (!prefs.mic) setMic(true);
  voice.send('listen');
}

async function ensureCore() {
  if (await coreUp()) return 'existing';        // a core is already serving; the watchdog covers it dying
  core.start();
  for (let i = 0; i < 60; i++) { await new Promise((r) => setTimeout(r, 250)); if (await coreUp()) return 'started'; }
  return 'failed';
}

// Ollama (the local AI model server) normally starts from its own Startup shortcut, but that can lag
// far behind login or not happen at all. If it is not answering, start Ollama's own tray app, which
// runs the server. Started detached so Ollama keeps running on its own, like a normal launch.
const OLLAMA_APP = path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Ollama', 'ollama app.exe');
let ollamaLaunchedAt = 0;
function ollamaUp() {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port: 11434, path: '/api/tags', timeout: 3000 }, (res) => { res.resume(); resolve(res.statusCode === 200); });
    req.on('timeout', () => { req.destroy(); resolve(false); });
    req.on('error', () => resolve(false));
  });
}
async function ensureOllama() {
  if (CAPTURE || await ollamaUp()) return;
  if (Date.now() - ollamaLaunchedAt < 60000 || !fs.existsSync(OLLAMA_APP)) return;  // give a launch a minute to come up
  ollamaLaunchedAt = Date.now();
  try { spawn(OLLAMA_APP, [], { detached: true, stdio: 'ignore', windowsHide: true }).unref(); } catch { /* not installed */ }
}

function setMic(on) {
  prefs.mic = on; savePrefs();
  if (on && fs.existsSync(VOICE_PY)) voice.start(); else voice.stop();
  broadcast('mic', { on: on && fs.existsSync(VOICE_PY) });
  rebuildMenus();
}

/* ------------------------------------------------------------------ windows */
function broadcast(channel, payload) {
  for (const w of [orb, chat]) if (w && !w.isDestroyed()) w.webContents.send(channel, payload);
}

function onScreen(x, y) {
  return screen.getAllDisplays().some((d) => { const a = d.workArea; return x >= a.x - 20 && y >= a.y - 20 && x + ORB <= a.x + a.width + 20 && y + ORB <= a.y + a.height + 20; });
}

const secure = { contextIsolation: true, sandbox: true, nodeIntegration: false, preload: path.join(__dirname, 'preload.js') };

function lockDown(win) {
  win.webContents.setWindowOpenHandler(({ url }) => { if (/^https?:/.test(url)) shell.openExternal(url); return { action: 'deny' }; });
  win.webContents.on('will-navigate', (e) => e.preventDefault());
}

function createOrb() {
  const wa = screen.getPrimaryDisplay().workArea;
  let { x, y } = prefs.orb || {};
  if (x === undefined || !onScreen(x, y)) { x = wa.x + wa.width - ORB - 24; y = wa.y + wa.height - ORB - 24; }
  orb = new BrowserWindow({ width: ORB, height: ORB, x, y, transparent: true, frame: false, resizable: false,
    maximizable: false, minimizable: false, fullscreenable: false, skipTaskbar: true, alwaysOnTop: true,
    hasShadow: false, focusable: false, show: false, backgroundColor: '#00000000', icon: ICON, title: 'Iris',
    webPreferences: { ...secure, backgroundThrottling: false } });
  orb.setAlwaysOnTop(true, 'floating');
  orb.setMinimumSize(ORB, ORB); orb.setMaximumSize(ORB, ORB);
  // Moving to a monitor with different scaling must not change the orb's size either.
  orb.on('resize', () => { const [w, h] = orb.getSize(); if (w !== ORB || h !== ORB) { const [x, y] = orb.getPosition(); orb.setBounds({ x, y, width: ORB, height: ORB }); } });
  lockDown(orb);
  orb.loadFile(path.join(__dirname, 'orb.html'));
  orb.once('ready-to-show', () => orb.showInactive());       // never steals focus
}

function createChat() {
  chat = new BrowserWindow({ width: 440, height: 640, minWidth: 360, minHeight: 420, show: false, icon: ICON, title: 'Iris',
    backgroundColor: '#0b0d14', titleBarStyle: 'hidden',
    titleBarOverlay: { color: '#0b0d14', symbolColor: '#a3a9bd', height: 44 },
    webPreferences: secure });
  lockDown(chat);
  chat.loadFile(path.join(__dirname, 'chat.html'));
  chat.on('close', (e) => { if (!quitting) { e.preventDefault(); chat.hide(); } });   // closing just hides
}

function placeChatNearOrb() {
  const [ox, oy] = orb.getPosition();
  const d = screen.getDisplayNearestPoint({ x: ox, y: oy }).workArea;
  const [w, h] = chat.getSize();
  let x = ox - w - 12, y = oy + ORB - h;
  if (x < d.x) x = ox + ORB + 12;
  x = Math.max(d.x, Math.min(x, d.x + d.width - w));
  y = Math.max(d.y, Math.min(y, d.y + d.height - h));
  chat.setPosition(Math.round(x), Math.round(y));
}

function showChat() {
  if (!chat) return;
  if (!chat.isVisible()) placeChatNearOrb();
  chat.show(); chat.focus();
  chat.webContents.send('chat:focus');
}
function toggleChat() { if (chat && chat.isVisible() && chat.isFocused()) chat.hide(); else showChat(); }
function toggleOrb() { if (orb) { if (orb.isVisible()) orb.hide(); else orb.showInactive(); } }

/* ------------------------------------------------------------------ menus, autostart */
function loginArgs() { return { path: process.execPath, args: [__dirname] }; }
function autostartOn() { return app.getLoginItemSettings(loginArgs()).openAtLogin; }
function setAutostart(on) {
  app.setLoginItemSettings({ openAtLogin: on, ...loginArgs() });
  prefs.autostart = on; savePrefs(); rebuildMenus();
}

async function emergencyStop() {
  const r = await api('POST', '/stop', {}, 3000);
  broadcast('core:stopped', r);
}

function menuTemplate() {
  return [
    { label: 'Open chat', accelerator: 'Control+Alt+Space', click: showChat },
    { label: 'Listen now (no wake word)', accelerator: 'Control+Alt+I', click: listenNow },
    { label: 'Microphone on', type: 'checkbox', checked: !!prefs.mic, accelerator: 'Control+Alt+M', click: (m) => setMic(m.checked) },
    { label: 'Hide / show orb', accelerator: 'Control+Alt+H', click: toggleOrb },
    { type: 'separator' },
    { label: 'Start with Windows', type: 'checkbox', checked: autostartOn(), click: (m) => setAutostart(m.checked) },
    { label: 'Emergency stop', accelerator: 'Control+Alt+Backspace', click: emergencyStop },
    { type: 'separator' },
    { label: 'Quit Iris', click: () => app.quit() },
  ];
}
function rebuildMenus() { if (tray) tray.setContextMenu(Menu.buildFromTemplate(menuTemplate())); }

/* ------------------------------------------------------------------ IPC */
let drag = null;
ipcMain.on('orb:down', () => {
  if (!orb || drag) return;
  const c = screen.getCursorScreenPoint(), [x, y] = orb.getPosition();
  drag = { c, x, y, moved: false };
  drag.timer = setInterval(() => {
    const p = screen.getCursorScreenPoint(), dx = p.x - drag.c.x, dy = p.y - drag.c.y;
    if (!drag.moved && Math.hypot(dx, dy) > 4) drag.moved = true;
    // setBounds with an explicit size: repeated setPosition on a transparent window at 125%/150% display
    // scaling grows it by a rounding pixel each call (the orb got bigger while dragging).
    if (drag.moved) orb.setBounds({ x: drag.x + dx, y: drag.y + dy, width: ORB, height: ORB });
  }, 16);
});
ipcMain.on('orb:up', () => {
  if (!drag) return;
  clearInterval(drag.timer);
  const moved = drag.moved; drag = null;
  if (moved) {
    const [x, y] = orb.getPosition();
    orb.setBounds({ x, y, width: ORB, height: ORB });
    prefs.orb = { x, y }; savePrefs();
  } else toggleChat();
});
ipcMain.on('orb:menu', () => Menu.buildFromTemplate(menuTemplate()).popup({ window: orb }));

ipcMain.handle('chat:ask', async (e, text) => {
  const id = Math.random().toString(36).slice(2);
  chatBusy++; broadcast('busy', { on: true });
  apiStream(String(text).slice(0, 2000), (delta) => e.sender.send('chat:delta', { id, delta }),
    (status) => e.sender.send('chat:status', { id, status })).then((r) => {
    chatBusy--; broadcast('busy', { on: chatBusy > 0 });
    // "stop" typed in the chat: silence Iris's voice (and the Windows fallback voice).
    if (r && r.hush) { voice.send('hush'); e.sender.send('chat:speak', { stop: true }); }
    // "Read this to me" typed in the chat: Iris's own voice reads it (or Windows' voice if the mic is off).
    if (r && r.ok && r.read_aloud && r.text) {
      if (voice.running) voice.send('say ' + JSON.stringify({ text: r.text })); else e.sender.send('chat:speak', { text: r.text });
    }
    e.sender.send('chat:done', { id, reply: r });
  });
  return id;
});
ipcMain.handle('chat:approve', () => api('POST', '/approve', {}));
ipcMain.on('voice:hush', () => voice.send('hush'));
ipcMain.handle('chat:reset', () => api('POST', '/reset', { channel: 'chat' }));
ipcMain.handle('app:info', () => ({ mic: !!prefs.mic && fs.existsSync(VOICE_PY), capture: CAPTURE }));
ipcMain.on('mic:toggle', () => setMic(!prefs.mic));

/* ------------------------------------------------------------------ event relay (one poller for both windows) */
let seq = 0;
async function pollEvents() {
  const evs = await api('GET', `/events?since=${seq}`, null, 3000);
  if (Array.isArray(evs) && evs.length) {
    for (const ev of evs) seq = Math.max(seq, ev.seq);
    broadcast('core:events', evs);
  }
  setTimeout(pollEvents, 300);
}
async function pollState() {
  const s = await api('GET', '/state', null, 2000);
  if (!s.offline && s.uptime_s !== undefined && s.uptime_s < 5) seq = 0;     // core restarted: its event counter reset
  broadcast('core:state', { up: !s.offline, voice: s.voice || 'not running', stopped: !!s.stopped, mic: !!prefs.mic });
  setTimeout(pollState, 3000);
}

/* ------------------------------------------------------------------ lifecycle */
app.whenReady().then(async () => {
  const coreState = await ensureCore();
  createOrb();
  createChat();
  // Watchdog: keep a core alive no matter who started it.
  setInterval(async () => { if (!quitting && !core.running && !(await coreUp())) core.start(); }, 10000);
  ensureOllama();
  setInterval(() => { if (!quitting) ensureOllama(); }, 15000);

  if (!CAPTURE) {
    tray = new Tray(nativeImage.createFromPath(ICON));
    tray.setToolTip('Iris');
    tray.on('click', showChat);
    rebuildMenus();
    // First run: start with Windows (the owner asked for Iris to run whenever the laptop is on). Toggle in the tray.
    if (prefs.autostart === null) setAutostart(true);
    globalShortcut.register('Control+Alt+Space', toggleChat);
    globalShortcut.register('Control+Alt+Backspace', emergencyStop);
    globalShortcut.register('Control+Alt+M', () => setMic(!prefs.mic));
    globalShortcut.register('Control+Alt+I', listenNow);
    globalShortcut.register('Control+Alt+H', toggleOrb);
    if (prefs.mic) setMic(true);
  }
  pollEvents(); pollState();

  if (CAPTURE) {
    // Evidence: snapshot the orb and the chat window, then exit. No mic, no tray, no autostart, no hotkeys.
    const snap = async (w, name) => {
      const img = await w.webContents.capturePage();
      const out = path.join(ROOT, 'docs', 'evidence', `iris-${name}.png`);
      fs.writeFileSync(out, img.toPNG()); console.log('captured', out, coreState);
    };
    setTimeout(() => { showChat(); chat.webContents.send('chat:demo', process.env.IRIS_DEMO_Q || ''); }, 2500);
    setTimeout(() => snap(orb, 'orb'), 4000);
    setTimeout(() => snap(chat, 'chat'), 16000);
    setTimeout(() => app.quit(), 17000);
  }
});

app.on('before-quit', () => { quitting = true; });
app.on('will-quit', () => {
  globalShortcut.unregisterAll();
  voice.stop(); core.stop();
  if (tray) tray.destroy();
});
app.on('window-all-closed', () => { if (quitting) app.quit(); });
