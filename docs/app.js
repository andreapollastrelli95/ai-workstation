'use strict';
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const store = {
  get: (k, d) => { try { return JSON.parse(localStorage.getItem('aiws.' + k)) ?? d; } catch (e) { return d; } },
  set: (k, v) => localStorage.setItem('aiws.' + k, JSON.stringify(v))
};
let session = store.get('session', null), devices = [], remote = null, target = store.get('target', 'auto'),
  phoneChat = [], mode = '', waiting = null, hidden = store.get('hidden', ''), lastDraw = '';

function say(text, bad) {
  $('msg').textContent = text; $('msg').classList.remove('hide'); $('msg').style.borderColor = bad ? '#d93d3d' : '#4f8cff';
  clearTimeout(say.t); say.t = setTimeout(() => $('msg').classList.add('hide'), 10000); scrollTo(0, 0);
}
const guard = fn => async (...a) => { try { await fn(...a); } catch (e) { say(e.message || String(e), true); } };

// --- Supabase (senza librerie) ---
async function http(path, {method = 'GET', body, token, prefer} = {}) {
  const headers = {apikey: AIWS.key, Authorization: 'Bearer ' + (token || AIWS.key), 'Content-Type': 'application/json'};
  if (prefer) headers.Prefer = prefer;
  const r = await fetch(AIWS.url + path, {method, headers, body: body ? JSON.stringify(body) : undefined});
  const text = await r.text(), data = text ? JSON.parse(text) : null;
  if (!r.ok) {
    if (r.status === 404 && text.includes('aiws_')) throw new Error('Il servizio non è ancora configurato (mancano le tabelle).');
    throw new Error((data && (data.msg || data.error_description || data.message)) || 'Errore ' + r.status);
  }
  return data;
}
function keep(s) { session = {access: s.access_token, refresh: s.refresh_token, expires: Date.now() + s.expires_in * 1000, email: s.user.email}; store.set('session', session); }
async function token() {
  if (Date.now() > session.expires - 60000) {
    try { keep(await http('/auth/v1/token?grant_type=refresh_token', {method: 'POST', body: {refresh_token: session.refresh}})); }
    catch (e) { if (navigator.onLine) logout(); throw new Error('Sessione scaduta: accedi di nuovo.'); }
  }
  return session.access;
}
const db = async (path, opts = {}) => http('/rest/v1/' + path, {...opts, token: await token()});

// --- firma: il codice di abbinamento non lascia mai il telefono ---
const clean = code => code.toUpperCase().replace(/[^ABCDEFGHJKLMNPQRSTUVWXYZ23456789]/g, '');
async function sign(code, ...parts) {
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(clean(code)), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const mac = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(parts.join('\n')));
  return [...new Uint8Array(mac)].map(b => b.toString(16).padStart(2, '0')).join('');
}
async function command(kind, data) {
  const device = store.get('device', ''), code = store.get('code', '');
  if (!device || clean(code).length !== 20) { open('settings'); throw new Error('Scegli il PC e scrivi il codice di abbinamento.'); }
  const payload = JSON.stringify({...data, ts: Math.floor(Date.now() / 1000), n: crypto.randomUUID()});
  const rows = await db('aiws_commands', {method: 'POST', prefer: 'return=representation',
    body: {device_id: device, kind, payload, signature: await sign(code, device, kind, payload)}});
  waiting = {id: rows[0].id, since: Date.now()};
}

// --- destinazione ---
function route(text) {
  if (/\b(sul|nel|al)\s+(mio\s+)?(pc|computer)\b/i.test(text)) return 'pc';
  if (/\b(sul|nel|al)\s+(mio\s+)?(iphone|telefono|cellulare|smartphone|android)\b/i.test(text)) return 'phone';
  return target === 'auto' ? mode || '' : target;
}
const strip = text => text.replace(/\b(agisci\s+)?(sul|nel)\s+(mio\s+)?(pc|computer|iphone|telefono|cellulare|smartphone|android)\b\s*(e\s+|,\s*|:\s*)?/i, '').trim() || text;

const send = guard(async () => {
  const raw = $('text').value.trim();
  if (!raw) return;
  const where = route(raw);
  if (!where) return say('Dove devo agire? Scrivi «sul PC …» o «sul telefono …», oppure scegli un pulsante in alto.', true);
  const text = strip(raw);
  if (where !== mode) { phoneChat = []; $('actions').replaceChildren(); }
  mode = where; lastDraw = '';
  if (where === 'phone') {
    phoneChat.push({who: 'tu', text}); $('text').value = ''; draw(phoneChat); $('actions').replaceChildren();
    const out = await Phone.plan(phoneChat, store.get('gkey', ''));
    phoneChat.push({who: 'ai', text: String(out.reply || '')}); draw(phoneChat); showActions(out.actions || []);
  } else {
    const task = remote && remote.task;
    // si continua la conversazione solo se il modulo scelto è lo stesso
    if (task && task.id !== hidden && (task.module || 'computer') === $('module').value) await command('reply', {task: task.id, text});
    else await command('prompt', {module: $('module').value, text});
    $('text').value = ''; say('Inviato al PC.'); await poll();
  }
});

function showActions(list) {
  $('actions').replaceChildren(...list.map(Phone.build).filter(Boolean).map(a => el('button', {className: 'primary', textContent: a.label, onclick: guard(async () => {
    if (a.url) location.href = a.url;
    else if (a.copy) { await navigator.clipboard.writeText(a.copy); say('Copiato.'); }
    else if (a.share) { if (navigator.share) await navigator.share({text: a.share}); else { await navigator.clipboard.writeText(a.share); say('Copiato.'); } }
    else { const link = el('a', {href: URL.createObjectURL(new Blob([a.ics], {type: 'text/calendar'})), download: 'evento.ics'}); document.body.append(link); link.click(); link.remove(); }
  })})));
}

function pretty(box, text) {
  box.replaceChildren(...text.replace(/^#{1,4} +(.*)$/gm, '**$1**').replace(/^(\s*)[*-] +/gm, '$1• ').split(/(\*\*[^*\n]+\*\*)/)
    .map(x => x.length > 4 && x.startsWith('**') && x.endsWith('**') ? el('b', {textContent: x.slice(2, -2)}) : document.createTextNode(x)));
}

function draw(turns, extra) {
  const key = JSON.stringify([turns, extra]);
  if (key === lastDraw) return;
  lastDraw = key;
  $('thread').replaceChildren(...turns.map(t => { const d = el('div', {className: 'turn ' + (t.who === 'tu' ? 'tu' : 'ai')}); if (t.who === 'tu') d.textContent = t.text; else pretty(d, t.text); return d; }), ...(extra ? [el('div', {className: 'dim', textContent: extra})] : []));
  scrollTo(0, document.body.scrollHeight);
}

// --- stato del PC ---
async function poll() {
  if (!session || document.hidden) return;
  devices = await db('aiws_devices?select=*&order=last_seen.desc');
  fillDevices();
  const device = devices.find(d => d.id === store.get('device', ''));
  if (!device) { $('pcState').textContent = devices.length ? 'Scegli il PC nelle Impostazioni.' : 'Nessun PC collegato: nell\'app sul PC apri Impostazioni › Telefono.'; return; }
  const online = Date.now() - Date.parse(device.last_seen) < 60000;
  let label = device.name + (online ? ' · acceso' : ' · non raggiungibile (PC spento o app chiusa)');
  let state = null;
  const code = store.get('code', '');
  if (device.state && clean(code).length === 20) {
    if (await sign(code, device.id, 'state', device.state) === device.state_signature) state = JSON.parse(device.state);
    else label += ' · codice di abbinamento errato';
  }
  $('pcState').textContent = label;
  remote = state;
  if (waiting) {
    const [row] = await db('aiws_commands?select=done,outcome&id=eq.' + waiting.id);
    if (row && row.outcome) { if (row.outcome !== 'ok') say('PC: ' + row.outcome, true); waiting = null; }
    else if (Date.now() - waiting.since > 30000) { say('Il PC non ha ancora risposto: è acceso con AI Workstation aperta?', true); waiting = null; }
  }
  const task = state && state.task && state.task.id !== hidden ? state.task : null;
  const busy = !!(task && state.running);
  $('stop').classList.toggle('hide', !busy);
  const pending = task && state.pending;
  $('confirm').classList.toggle('hide', !pending);
  const fresh = pending && $('confirm').dataset.id !== pending.id;
  if (pending) { $('ctitle').textContent = pending.title; $('cdetail').textContent = pending.detail; $('confirm').dataset.id = pending.id; }
  if (fresh) { if (navigator.vibrate) navigator.vibrate(200); setTimeout(() => $('confirm').scrollIntoView({block: 'center'}), 100); }
  if (mode === 'phone') return;
  if (task) {
    mode = 'pc';
    draw([{who: 'tu', text: task.request}, ...task.chat, ...(task.result ? [{who: 'ai', text: task.result}] : [])],
      busy ? 'Sul PC: ' + (task.steps[task.steps.length - 1] || 'sto lavorando…') : task.status + (task.model ? ' · ' + task.model : ''));
  }
}

function fillDevices() {
  const current = store.get('device', '') || (devices[0] && devices[0].id) || '';
  if (current && !store.get('device', '')) store.set('device', current);
  if (document.activeElement !== $('device')) {
    $('device').replaceChildren(...devices.map(d => el('option', {value: d.id, textContent: d.name + ' (' + new Date(d.last_seen).toLocaleDateString('it-IT') + ')'})));
    $('device').value = current;
  }
}

function open(page) {
  for (const id of ['auth', 'chatPage', 'settings']) $(id).classList.toggle('hide', id !== page);
  $('composer').classList.toggle('hide', page !== 'chatPage');
  $('setBtn').classList.toggle('hide', page === 'auth');
  $('newBtn').classList.toggle('hide', page !== 'chatPage');
  if (page === 'settings') { $('code').value = store.get('code', ''); $('gkey').value = store.get('gkey', ''); fillDevices(); }
}
function logout() { localStorage.clear(); session = null; remote = null; devices = []; phoneChat = []; mode = ''; lastDraw = ''; $('thread').replaceChildren(); $('actions').replaceChildren(); open('auth'); }

const enter = signup => guard(async () => {
  const body = {email: $('email').value.trim(), password: $('password').value};
  if (!body.email || body.password.length < 8) return say('Scrivi e-mail e una password di almeno 8 caratteri.', true);
  const r = await http(signup ? '/auth/v1/signup?redirect_to=' + encodeURIComponent(location.origin + location.pathname) : '/auth/v1/token?grant_type=password', {method: 'POST', body});
  if (!r.access_token) return say('Account creato. Apri l\'e-mail di conferma e poi premi Accedi.');
  keep(r); $('password').value = ''; open('chatPage'); await poll();
});
$('login').onclick = enter(false);
$('signup').onclick = enter(true);
$('send').onclick = send;
$('text').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !('ontouchstart' in window)) { e.preventDefault(); send(); } });
$('stop').onclick = guard(async () => { await command('stop', {}); say('STOP inviato.'); });
const decide = approved => guard(async () => { $('confirm').classList.add('hide'); await command('confirm', {id: $('confirm').dataset.id, approved}); });
$('yes').onclick = decide(true);
$('no').onclick = decide(false);
$('setBtn').onclick = () => open($('settings').classList.contains('hide') ? 'settings' : 'chatPage');
$('newBtn').onclick = () => {
  if (remote && remote.running && mode === 'pc') return say('Il PC sta lavorando: premi prima STOP.', true);
  hidden = (remote && remote.task && remote.task.id) || ''; store.set('hidden', hidden);
  phoneChat = []; mode = ''; lastDraw = ''; $('thread').replaceChildren(); $('actions').replaceChildren(); $('text').value = ''; $('confirm').classList.add('hide');
};
$('save').onclick = () => { store.set('device', $('device').value); store.set('code', $('code').value.trim()); store.set('gkey', $('gkey').value.trim()); open('chatPage'); say('Salvato.'); poll().catch(() => {}); };
$('logout').onclick = logout;
$('module').value = store.get('module', 'computer');
$('module').onchange = () => { store.set('module', $('module').value); if (!(remote && remote.running)) $('newBtn').onclick(); };
for (const b of $('targets').children) {
  b.classList.toggle('on', b.dataset.t === target);
  b.onclick = () => { target = b.dataset.t; store.set('target', target); mode = target === 'auto' ? mode : target; for (const x of $('targets').children) x.classList.toggle('on', x === b); };
}
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
open(session ? 'chatPage' : 'auth');
poll().catch(e => say(e.message, true));
setInterval(() => poll().catch(() => {}), 3000);
document.addEventListener('visibilitychange', () => poll().catch(() => {}));
