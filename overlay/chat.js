'use strict';
/* Iris chat window. Text questions stream in as they are generated; voice turns (asked out loud,
   answered by voice) are also added here as a transcript, so you can see what Iris heard. */
const $ = (id) => document.getElementById(id);
const log = $('log'), input = $('input'), send = $('send');
const STORE = 'iris.chat.v1';
let messages = [];
let current = null;          // the Iris message currently streaming
let capture = false;         // evidence capture: never touch the saved history

/* ---------- safe mini-markdown: escape first, then add a fixed set of tags ---------- */
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const inline = (s) => s.replace(/`([^`\n]+)`/g, '<code>$1</code>')
  .replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>').replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<i>$2</i>');
function blocks(s) {
  let html = '';
  for (const para of s.split(/\n{2,}/)) {
    const lines = para.split('\n').filter((l) => l.trim());
    if (!lines.length) continue;
    if (lines.every((l) => /^\s*([-*•]|\d+[.)])\s+/.test(l))) {
      const tag = /^\s*\d/.test(lines[0]) ? 'ol' : 'ul';
      html += `<${tag}>` + lines.map((l) => `<li>${inline(l.replace(/^\s*([-*•]|\d+[.)])\s+/, ''))}</li>`).join('') + `</${tag}>`;
    } else {
      html += '<p>' + lines.map((l) => inline(l.replace(/^#{1,6}\s+(.*)$/, '<b>$1</b>'))).join('<br>') + '</p>';
    }
  }
  return html;
}
function md(src) {
  return src.split('```').map((part, i) => {
    if (i % 2 === 0) return blocks(esc(part));
    const nl = part.indexOf('\n');
    const code = nl >= 0 && /^[\w+#.-]*$/.test(part.slice(0, nl).trim()) ? part.slice(nl + 1) : part;
    return `<pre><code>${esc(code.replace(/\n$/, ''))}</code></pre>`;
  }).join('');
}

/* ---------- rendering ---------- */
function save() { if (capture) return; try { localStorage.setItem(STORE, JSON.stringify(messages.slice(-80))); } catch { /* full */ } }
function scroll() { log.scrollTop = log.scrollHeight; }
function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html !== undefined) e.innerHTML = html; return e; }

function renderMsg(m) {
  $('empty').style.display = 'none';
  const row = el('div', `msg ${m.role}`);
  const col = el('div');
  const bubble = el('div', 'bubble' + (m.error ? ' error' : ''));
  if (m.role === 'user') bubble.textContent = m.text; else bubble.innerHTML = m.text ? md(m.text) : '<span class="typing"><i></i><i></i><i></i></span>';
  col.appendChild(bubble);
  const meta = el('div', 'meta');
  if (m.voice) meta.appendChild(el('span', 'voice-tag', m.role === 'user' ? '🎙 heard' : '🔊 spoken'));
  if (m.meta) meta.appendChild(el('span', '', esc(m.meta)));
  if (meta.childNodes.length) col.appendChild(meta);
  if (m.sources && m.sources.length) col.appendChild(sourceList(m.sources));
  row.appendChild(col);
  log.appendChild(row);
  m._bubble = bubble; m._col = col;
  scroll();
  return m;
}
function add(m) { messages.push(m); renderMsg(m); save(); return m; }

function finish(m, reply) {
  m.text = reply.text || '(no answer)';
  m.error = !reply.ok && !reply.needs_approval;
  const bits = [];
  if (reply.latency_ms) bits.push(`${(reply.latency_ms / 1000).toFixed(1)} s`);
  if (reply.route === 'fast' || reply.route === 'control') bits.push('command');
  if (reply.web) bits.push(reply.web_error ? 'web search failed' : '🌐 searched the web');
  if (reply.screen) bits.push(`${reply.read_aloud ? '🔊 read aloud from' : '👁 read'} ${reply.screen.app.replace(/\.exe$/i, '')}`);
  m.meta = bits.join(' · ');
  m._bubble.className = 'bubble' + (m.error ? ' error' : '');
  m._bubble.innerHTML = md(m.text);
  const old = m._col.querySelector('.meta'); if (old) old.remove();
  if (m.meta || m.voice) {
    const meta = el('div', 'meta');
    if (m.voice) meta.appendChild(el('span', 'voice-tag', '🔊 spoken'));
    if (m.meta) meta.appendChild(el('span', '', esc(m.meta)));
    m._col.appendChild(meta);
  }
  const oldSrc = m._col.querySelector('.sources'); if (oldSrc) oldSrc.remove();
  m.sources = (reply.sources || []).filter((s) => /^https?:\/\//.test(s.url || '')).slice(0, 6);
  if (m.sources.length) m._col.appendChild(sourceList(m.sources));
  if (reply.read_aloud && reply.ok) {
    const b = el('button', 'approve', '⏹ Stop reading');
    b.onclick = () => { window.iris.hush(); if (window.speechSynthesis) speechSynthesis.cancel(); b.remove(); };
    m._col.appendChild(b);
  }
  if (reply.needs_approval) {
    const b = el('button', 'approve', 'Approve once');
    b.onclick = async () => { b.remove(); const r = await window.iris.approve(); add({ role: 'iris', text: r.text || '', error: !r.ok }); };
    m._col.appendChild(b);
  }
  save(); scroll();
}

// Numbered sources under a web answer; links open in the normal browser (main.js allows only http/https).
function sourceList(sources) {
  const box = el('div', 'sources');
  sources.forEach((s, i) => {
    const a = el('a', '', `<b>${i + 1}</b> ${esc(s.title || s.url)} <span>${esc([s.source, s.date].filter(Boolean).join(' · '))}</span>`);
    a.href = s.url; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.title = s.url;
    box.appendChild(a);
  });
  return box;
}

/* ---------- sending ---------- */
async function ask(text) {
  text = text.trim();
  if (!text || current) return;
  add({ role: 'user', text });
  current = add({ role: 'iris', text: '' });
  input.value = ''; autosize(); send.disabled = true;
  await window.iris.ask(text);
}
window.iris.on('chat:delta', ({ delta }) => {
  if (!current) return;
  current.text += delta;
  current._bubble.innerHTML = md(current.text);
  scroll();
});
window.iris.on('chat:status', ({ status }) => {
  const label = { searching: 'Searching the web', looking: 'Reading your screen', reading: 'Reading your screen aloud',
                  working: 'Working on it' }[status];
  if (!current || current.text || !label) return;
  current._bubble.innerHTML = `<span class="searching">${label}</span> <span class="typing"><i></i><i></i><i></i></span>`;
  scroll();
});
// Fallback when Iris's voice isn't running (mic off): Windows' own voice reads it.
window.iris.on('chat:speak', ({ text, stop }) => {
  if (!window.speechSynthesis) return;
  speechSynthesis.cancel();
  if (stop) return;
  for (const para of String(text).split(/\n\n+/)) {
    const u = new SpeechSynthesisUtterance(para);
    u.lang = 'en-IN';
    speechSynthesis.speak(u);
  }
});
window.iris.on('chat:done', ({ reply }) => {
  if (!current) return;
  finish(current, reply);
  current = null; send.disabled = !input.value.trim();
  input.focus();
});

// A quiet line in the conversation (not a message): what Iris just learned about the owner.
function note(text) {
  $('empty').style.display = 'none';
  log.appendChild(el('div', 'note', esc(text)));
  scroll();
}

/* ---------- voice turns from the always-on mic ---------- */
window.iris.on('core:events', (evs) => {
  for (const ev of evs) {
    if (ev.kind === 'agent' && current && !current.text) {        // a desktop task: show the step in progress
      current._bubble.innerHTML = `<span class="searching">Step ${ev.step}/${ev.total}: ${esc(ev.doing)}</span> <span class="typing"><i></i><i></i><i></i></span>`;
      scroll();
    }
    if (ev.kind === 'learned' && ev.facts && ev.facts.length) {
      note('🧠 Remembered: ' + ev.facts.map((f) => `${f.subject}: ${f.content}`).join(' · '));
    }
    if (ev.kind === 'reply' && ev.source === 'owner.voice') {
      if (ev.input) add({ role: 'user', text: ev.input, voice: true });
      const m = add({ role: 'iris', text: '', voice: true });
      finish(m, ev);
    }
  }
});

/* ---------- mic pill ---------- */
function setMic(on, voice) {
  const p = $('mic');
  p.classList.toggle('on', !!on);
  $('mic-label').textContent = !on ? 'Mic off' : voice === 'not running' ? 'Mic starting…' : 'Listening';
}
let micOn = false;
window.iris.on('mic', (m) => { micOn = m.on; setMic(micOn, 'not running'); });
window.iris.on('core:state', (s) => { micOn = s.mic; setMic(micOn, s.voice); });
$('mic').onclick = () => window.iris.micToggle();

/* ---------- composer ---------- */
function autosize() {
  input.style.height = 'auto';
  input.style.height = Math.min(160, input.scrollHeight) + 'px';
  input.style.overflowY = input.scrollHeight > 160 ? 'auto' : 'hidden';
}
input.addEventListener('input', () => { autosize(); send.disabled = !input.value.trim() || !!current; });
input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input.value); } });
$('composer').addEventListener('submit', (e) => { e.preventDefault(); ask(input.value); });
document.querySelectorAll('.chip').forEach((c) => (c.onclick = () => ask(c.textContent)));
$('new').onclick = async () => {
  if (current) return;
  await window.iris.reset();
  messages = []; save();
  log.querySelectorAll('.msg').forEach((n) => n.remove());
  $('empty').style.display = '';
  input.focus();
};
window.iris.on('chat:focus', () => setTimeout(() => input.focus(), 30));
window.iris.on('chat:demo', (q) => ask(q || 'What is an API? Answer in two short sentences, then give one tiny Python example.'));

/* ---------- restore ---------- */
(async () => {
  try { messages = JSON.parse(localStorage.getItem(STORE) || '[]'); } catch { messages = []; }
  messages = messages.filter((m) => m.text);
  for (const m of messages) renderMsg(m);
  send.disabled = true;
  const info = await window.iris.info();
  capture = !!info.capture;
  if (info.capture) { messages = []; log.querySelectorAll('.msg').forEach((n) => n.remove()); $('empty').style.display = ''; }
  micOn = info.mic; setMic(micOn, 'not running');
})();
