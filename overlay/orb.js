'use strict';
/* The floating orb: a living iris whose every state maps to a real assistant state.
   idle      mic off, nothing happening        slow iridescent drift
   listening voice daemon has the mic open     pupil dilates, violet ring (doubles as a mic-live light)
   thinking  a question is being answered      light wave travels round the fibres
   speaking  Iris is talking                   pupil pulses
   stopped   emergency stop just fired         colour drains, pupil constricts                          */
const $ = (id) => document.getElementById(id);
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const st = { mic: false, voice: 'not running', voiceState: null, chatBusy: false, stoppedUntil: 0 };

const eye = (() => {
  const cv = $('core'), ctx = cv.getContext('2d');
  let seed = 20261222;                                            // deterministic: same iris every launch
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const N = 156;
  const fibers = Array.from({ length: N }, (_, i) => ({
    a: (i / N) * Math.PI * 2 + (rnd() - 0.5) * 0.035, len: 0.72 + rnd() * 0.28, w: 0.55 + rnd() * 0.95,
    l: 0.45 + rnd() * 0.55, bend: (rnd() - 0.5) * 0.16, d: rnd() }));
  const MODES = {
    idle:      { pupil: 24, sat: 0.85, bright: 0.78, wave: 0, pulse: 0, halo: 0 },
    listening: { pupil: 28, sat: 1,    bright: 0.92, wave: 0, pulse: 0, halo: 0.75 },
    thinking:  { pupil: 21, sat: 1,    bright: 0.85, wave: 1, pulse: 0, halo: 0.5 },
    speaking:  { pupil: 26, sat: 1,    bright: 1,    wave: 0, pulse: 1, halo: 0.6 },
    stopped:   { pupil: 16, sat: 0,    bright: 0.5,  wave: 0, pulse: 0, halo: 0 },
  };
  const cur = { ...MODES.idle, grow: 0 };
  let target = MODES.idle, mode = 'idle', last = 0, S = 0;
  const t0 = performance.now();

  function resize() { const dpr = window.devicePixelRatio || 1; S = Math.round((cv.clientWidth || 140) * dpr); cv.width = cv.height = S; }
  function draw(now) {
    const t = (now - t0) / 1000, k = S / 200;
    ctx.setTransform(k, 0, 0, k, S / 2, S / 2);
    ctx.clearRect(-100, -100, 200, 200);
    ctx.globalCompositeOperation = 'source-over';
    const R = 76;
    const pr = Math.max(10, cur.pupil + cur.pulse * (1.7 * Math.sin(t * 9.3) + 1.2 * Math.sin(t * 14.1)));

    let g = ctx.createRadialGradient(0, 0, 40, 0, 0, 96);
    g.addColorStop(0, 'rgba(12,14,22,0.97)'); g.addColorStop(1, 'rgba(6,7,12,0.95)');
    ctx.beginPath(); ctx.arc(0, 0, 95, 0, Math.PI * 2); ctx.fillStyle = g; ctx.fill();
    ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(196,206,255,0.14)'; ctx.stroke();

    if (cur.halo > 0.01) {
      ctx.beginPath(); ctx.arc(0, 0, 87, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(167,139,250,${(0.2 + 0.12 * Math.sin(t * 2.2)) * cur.halo})`; ctx.lineWidth = 1.5; ctx.stroke();
    }
    if (cur.wave > 0.01) {
      const a = t * 3.4;
      for (let i = 0; i < 16; i++) {
        ctx.beginPath(); ctx.arc(0, 0, 87, a - (i + 1) * 0.07, a - i * 0.07);
        ctx.strokeStyle = `rgba(150,190,255,${cur.wave * 0.85 * (1 - i / 16)})`; ctx.lineWidth = 2.2; ctx.lineCap = 'round'; ctx.stroke();
      }
    }

    g = ctx.createRadialGradient(0, 0, pr, 0, 0, R);
    g.addColorStop(0, `hsla(235,${45 * cur.sat}%,20%,1)`); g.addColorStop(1, 'rgba(7,8,15,1)');
    ctx.beginPath(); ctx.arc(0, 0, R, 0, Math.PI * 2); ctx.fillStyle = g; ctx.fill();

    ctx.globalCompositeOperation = 'lighter'; ctx.lineCap = 'round';
    for (const f of fibers) {
      const grow = Math.min(1, Math.max(0, cur.grow * 1.7 - f.d * 0.7));
      if (grow <= 0) continue;
      const hue = 232 + 50 * Math.sin(f.a + t * 0.16) + 16 * Math.sin(f.a * 3 - t * 0.11);
      let I = f.l * cur.bright;
      if (cur.wave > 0.01) I += cur.wave * 1.2 * Math.pow(Math.max(0, Math.cos(f.a - t * 3.4)), 14);
      const r0 = pr + 1.2, r1 = r0 + (R - 3 - r0) * f.len * grow, am = f.a + f.bend, rm = (r0 + r1) / 2;
      ctx.strokeStyle = `hsla(${hue.toFixed(1)},${(82 * cur.sat).toFixed(0)}%,${(40 + 24 * Math.min(I, 1.4)).toFixed(0)}%,${(0.22 + 0.5 * Math.min(I, 1.3)).toFixed(3)})`;
      ctx.lineWidth = f.w;
      ctx.beginPath(); ctx.moveTo(Math.cos(f.a) * r0, Math.sin(f.a) * r0);
      ctx.quadraticCurveTo(Math.cos(am) * rm, Math.sin(am) * rm, Math.cos(f.a) * r1, Math.sin(f.a) * r1); ctx.stroke();
    }
    ctx.globalCompositeOperation = 'source-over';

    ctx.beginPath();
    for (let i = 0; i <= 72; i++) {
      const a = (i / 72) * Math.PI * 2, r = pr * 1.55 + 2 + 1.6 * Math.sin(a * 9 + t * 0.4);
      i ? ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r) : ctx.moveTo(Math.cos(a) * r, Math.sin(a) * r);
    }
    ctx.strokeStyle = `hsla(190,${70 * cur.sat}%,72%,${0.16 * cur.grow})`; ctx.lineWidth = 1.1; ctx.stroke();

    g = ctx.createRadialGradient(0, 0, R * 0.8, 0, 0, R);
    g.addColorStop(0, 'rgba(5,6,12,0)'); g.addColorStop(1, 'rgba(5,6,12,0.92)');
    ctx.beginPath(); ctx.arc(0, 0, R, 0, Math.PI * 2); ctx.fillStyle = g; ctx.fill();

    g = ctx.createRadialGradient(0, 0, pr * 0.6, 0, 0, pr + 1.5);
    g.addColorStop(0, '#020207'); g.addColorStop(0.85, '#04040b'); g.addColorStop(1, 'rgba(4,4,11,0)');
    ctx.beginPath(); ctx.arc(0, 0, pr + 1.5, 0, Math.PI * 2); ctx.fillStyle = g; ctx.fill();
    ctx.beginPath(); ctx.ellipse(-pr * 0.42, -pr * 0.48, 5.2, 3.6, -0.6, 0, Math.PI * 2);
    ctx.fillStyle = `rgba(255,255,255,${0.62 * cur.grow})`; ctx.fill();
    ctx.beginPath(); ctx.arc(pr * 0.3, pr * 0.36, 1.5, 0, Math.PI * 2);
    ctx.fillStyle = `rgba(255,255,255,${0.35 * cur.grow})`; ctx.fill();
  }
  function frame(now) {
    const dt = Math.min(0.1, (now - (last || now)) / 1000);
    const active = mode !== 'idle' && mode !== 'listening' || Math.abs(cur.pupil - target.pupil) > 0.2 || cur.grow < 1;
    // Power: 60 fps while something is happening, ~20 fps for the idle drift (it runs all day).
    if (!active && now - last < 48) { requestAnimationFrame(frame); return; }
    last = now;
    const e = Math.min(1, dt * 5);
    for (const key of Object.keys(target)) cur[key] += (target[key] - cur[key]) * e;
    cur.grow = Math.min(1, cur.grow + dt / 1.2);       // startup bloom: fibres grow out from the pupil
    draw(now);
    requestAnimationFrame(frame);
  }
  return {
    start() {
      resize(); window.addEventListener('resize', resize);
      if (reduced) { Object.assign(cur, target, { grow: 1 }); draw(performance.now()); return; }
      cur.pupil = 34; requestAnimationFrame(frame);
    },
    setMode(m) {
      if (!MODES[m] || m === mode) return;
      mode = m; target = MODES[m];
      if (reduced) { Object.assign(cur, target, { grow: 1 }); draw(performance.now()); }
    },
  };
})();

function refresh() {
  const voiceUp = st.mic && st.voice !== 'not running' && st.voice !== 'stopped';
  const m = Date.now() < st.stoppedUntil ? 'stopped'
    : st.chatBusy || st.voiceState === 'thinking' ? 'thinking'
    : st.voiceState === 'speaking' ? 'speaking'
    : voiceUp ? 'listening' : 'idle';
  eye.setMode(m);
}

/* Drag vs click: main tracks the cursor while the button is held; no movement = click = toggle chat. */
const wrap = $('wrap');
wrap.addEventListener('pointerdown', (e) => {
  if (e.button !== 0) return;
  wrap.setPointerCapture(e.pointerId); window.iris.orbDown();
});
wrap.addEventListener('pointerup', (e) => { if (e.button === 0) window.iris.orbUp(); });
wrap.addEventListener('pointercancel', () => window.iris.orbUp());
wrap.addEventListener('contextmenu', (e) => { e.preventDefault(); window.iris.orbMenu(); });

window.iris.on('core:state', (s) => { st.mic = s.mic; st.voice = s.voice; if (!s.voice || s.voice === 'not running') st.voiceState = null; refresh(); });
window.iris.on('mic', (m) => { st.mic = m.on; if (!m.on) st.voiceState = null; refresh(); });
window.iris.on('busy', (b) => { st.chatBusy = b.on; refresh(); });
window.iris.on('core:stopped', () => { st.stoppedUntil = Date.now() + 4000; refresh(); setTimeout(refresh, 4100); });
window.iris.on('core:events', (evs) => {
  for (const ev of evs) {
    if (ev.kind === 'voice') { st.voiceState = ev.state; st.voice = ev.state; }
    if (ev.kind === 'stopped') st.stoppedUntil = Date.now() + 4000;
  }
  refresh();
});

(async () => {
  const info = await window.iris.info();
  st.mic = info.mic;
  eye.start();
  requestAnimationFrame(() => wrap.classList.remove('dormant'));
  refresh();
})();
