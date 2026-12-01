// CU Avanzato: dashboard. Usa le funzioni comuni di index.html ($, el, api, guard, say, pretty).
// Il testo che arriva dal modello o dai siti entra solo come testo, mai come HTML.
(function () {
  const CSS = `
#cuStar{display:flex;align-items:center;gap:18px;width:100%;margin-top:18px;padding:18px 22px;text-align:left;border:1px solid #e6a93a;
 background:linear-gradient(120deg,#2a2414,#1d2a47);border-radius:16px;transition:transform .18s,box-shadow .18s}
#cuStar:hover{transform:translateY(-2px);box-shadow:0 6px 24px #e6a93a44}#cuStar:active{transform:scale(.985)}
#cuStar .star{font-size:44px;color:#ffc94d;line-height:1;transition:transform .5s}#cuStar:hover .star{transform:rotate(72deg) scale(1.12)}
#cuStar strong{display:block;font-size:19px;letter-spacing:.05em}#cuStar small{color:var(--dim)}
@media (prefers-reduced-motion:reduce){#cuStar,#cuStar .star{transition:none}}
#cuGoal{font-size:17px}.cubar{height:8px;background:#0b0f19;border-radius:99px;overflow:hidden;margin-top:10px}
.cubar i{display:block;height:100%;background:var(--ok);transition:width .4s}
.custep{display:flex;gap:10px;padding:4px 0}.custep b{width:34px;flex:none;font-family:Consolas,monospace}
.custep.fatto b{color:var(--ok)}.custep.errore b{color:#ff9a9a}.custep.permesso b,.custep.incorso b{color:var(--warn)}.custep.attesa{color:var(--dim)}
.cutools{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px}.cutools button{text-align:left}.cutools small{display:block;color:var(--dim)}
#cuShot{width:100%;border-radius:10px;border:1px solid var(--line);margin-top:10px}`;
  document.head.append(Object.assign(document.createElement('style'), { textContent: CSS }));

  const EXAMPLES = [
    ['Sistema il mio PC', 'Controlla lo stato del mio PC (memoria, disco, processi, errori recenti, rete, stampanti). Non modificare nulla: dimmi cosa hai rilevato e cosa proponi.'],
    ['Organizza i miei file', 'Guarda la cartella Download, proponi come ordinare i file per tipo e aspetta il mio sì prima di spostare qualcosa.'],
    ['Cerca un software', 'Trova un programma gratuito e open source per modificare i PDF: confronta le alternative e indica il sito ufficiale. Non installare nulla.'],
    ['Crea un progetto', 'Crea in Documenti una cartella "sito-prova" con una pagina web semplice di presentazione, poi controlla che i file ci siano.'],
    ['Risolvi un problema', 'La stampante non stampa: trova il problema raccogliendo le prove, senza modificare nulla.'],
    ['Ricerca approfondita', 'Cerca informazioni su un argomento (chiedimi quale), apri almeno due fonti diverse e prepara un rapporto in Documenti.'],
    ['Automatizza una procedura', 'Voglio automatizzare un lavoro ripetitivo: chiedimi quale, poi eseguilo una volta passo per passo.']];

  const box = (title, ...kids) => el('div', { className: 'card' }, el('h3', { textContent: title }), ...kids);
  const button = (text, action, cls = '') => el('button', { textContent: text, onclick: action, className: cls });
  let built = false, task = null, viewing = null, lastStatus = '', shotTimer = 0, shotUrl = '', pendingShown = '', cleared = '';
  const ui = {};

  function fill(text) { ui.goal.value = text; ui.goal.focus(); scrollTo(0, 0); }
  const busy = t => !!t && ['in corso', 'attende autorizzazione', 'in pausa'].includes(t.status);

  function build() {
    built = true;
    start = makeStart();
    ui.goal = el('textarea', { id: 'cuGoal', rows: 3, placeholder: 'Che cosa vuoi che faccia il tuo computer?' });
    ui.start = button('★ AVVIA', start, 'primary'); ui.start.id = 'cuStart';
    ui.pause = button('⏸ Pausa', guard(async () => { await api('/api/pause', { id: task.id, paused: !task.paused }); await poll(); }));
    ui.cancel = button('■ Annulla', () => stop(), 'stop');
    ui.resume = button('Riprendi attività', guard(async () => { viewing = null; await api('/api/start', { resume: task.id }); await poll(); }));
    ui.fresh = button('Nuovo task', () => { if (busy(task)) return say('C\'è un\'attività in corso: premi prima Annulla.', true); cleared = task ? task.id : ''; viewing = null; task = null; ui.goal.value = ''; draw(); ui.goal.focus(); });
    ui.status = el('span', { className: 'badge', textContent: 'pronto' });
    ui.enqueue = button('Metti in coda', guard(async () => { await api('/api/cu', { action: 'queue', request: ui.goal.value }); ui.goal.value = ''; say('Messo in coda: parte appena finisce quello in corso.'); await poll(); }));
    ui.queue = el('div', { id: 'cuQueue' }); ui.tools = cuTools(fill);
    ui.now = el('div', { className: 'dim' }); ui.bar = el('i'); ui.meta = el('div', { className: 'dim' });
    ui.confirmTitle = el('b'); ui.confirmDetail = el('div', { style: 'white-space:pre-wrap;word-break:break-word;margin-top:8px' });
    const reply = async ok => { ui.confirm.classList.add('hide'); await api('/api/confirm', { id: pendingShown, approved: ok }); await poll(); };
    ui.confirm = box('Serve la tua autorizzazione', ui.confirmTitle, ui.confirmDetail,
      el('div', { className: 'row' }, button('Autorizza', guard(() => reply(true)), 'primary'), button('Nega', guard(() => reply(false)))));
    ui.confirm.id = 'cuConfirm'; ui.confirm.style.borderColor = 'var(--warn)';
    ui.plan = el('div', { id: 'cuPlan' }); ui.editor = el('textarea', { rows: 6 });
    ui.editBox = el('details', {}, el('summary', { className: 'dim', textContent: 'Modifica il piano' }), ui.editor,
      el('div', { className: 'row' }, button('Applica il nuovo piano', guard(async () => { await api('/api/plan', { id: task.id, steps: ui.editor.value.split('\n') }); ui.editBox.open = false; await poll(); }))));
    ui.editBox.ontoggle = () => { if (ui.editBox.open && task) ui.editor.value = (task.steps || []).map(s => s.text).join('\n'); };
    ui.planCard = box('📋 Piano', ui.plan, ui.editBox);
    ui.result = el('div', { id: 'cuResult', style: 'white-space:pre-wrap' });
    ui.resultCard = box('Risultato', ui.result);
    ui.reply = el('textarea', { rows: 2, placeholder: 'Rispondi, correggi o aggiungi dettagli (non scrivere password)' });
    const send = guard(async () => { const text = ui.reply.value.trim(); if (!text) return say('Scrivi un messaggio.', true); await api('/api/reply', { id: task.id, text }); ui.reply.value = ''; viewing = null; await poll(); });
    ui.reply.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
    ui.replyCard = box('Rispondi', ui.reply, el('div', { className: 'row' }, button('Invia', send, 'primary')));
    ui.events = el('div', { id: 'cuEvents' }); ui.logCard = box('Cosa sta facendo', ui.events);
    ui.shot = el('img', { id: 'cuShot', alt: 'Schermo del computer', className: 'hide' });
    ui.live = el('input', { type: 'checkbox', id: 'cuLive', onchange: liveToggle });
    ui.liveCard = box('👁️ Schermo dal vivo', el('label', { style: 'margin:0' }, ui.live, ' Mostra lo schermo (resta sul PC: non viene salvato né inviato all\'AI)'), ui.shot);
    ui.report = el('div', { id: 'cuReport', style: 'white-space:pre-wrap' });
    ui.reportCard = box('📊 Report', ui.report, el('div', { className: 'row' },
      button('Copia', () => copyText(task.report)),
      button('Salva in Documenti (Word)', guard(async () => { const r = await api('/api/save_result', { id: task.id, format: 'docx', content: task.report }); say('Salvato in ' + r.path); }))));
    ui.history = el('div', { className: 'dim' });
    $('cu').replaceChildren(
      el('h1', { textContent: '⭐ CU AVANZATO' }),
      el('div', { className: 'dim', textContent: 'Scrivi un obiettivo. L\'agente pianifica, agisce, verifica e ti chiede il permesso prima delle cose importanti. Ctrl+Alt+Q ferma tutto.' }),
      el('div', { className: 'card' }, ui.goal,
        el('div', { className: 'row' }, ...EXAMPLES.map(([name, text]) => el('button', { className: 'badge', textContent: name, onclick: () => fill(text) }))),
        el('div', { className: 'row' }, ui.start, ui.enqueue, ui.pause, ui.cancel, ui.resume, ui.fresh, el('span', { style: 'flex:1' }), ui.status),
        el('div', { className: 'cubar' }, ui.bar), ui.now, ui.meta, ui.queue),
      ui.confirm, ui.planCard, ui.resultCard, ui.tools.offer, ui.replyCard, ui.liveCard, ui.logCard, ui.reportCard,
      ui.tools.root,
      box('📂 Task precedenti', ui.history));
    ui.goal.addEventListener('keydown', e => { if (e.ctrlKey && e.key === 'Enter') start(); });
    draw();
  }

  let start;
  const makeStart = () => guard(async () => {
    if (!ui.goal.value.trim()) return say('Scrivi prima che cosa vuoi ottenere.', true);
    viewing = null; cleared = '';
    await api('/api/start', { module: 'advanced', request: ui.goal.value });
    await poll(); await history();
  });

  function liveToggle() {
    clearInterval(shotTimer);
    ui.shot.classList.toggle('hide', !ui.live.checked);
    if (!ui.live.checked) return;
    const take = async () => {
      if ($('cu').classList.contains('hide') || document.hidden) return;
      const response = await fetch('/api/screen', { headers: { 'X-Token': token } });
      if (!response.ok) return;
      const url = URL.createObjectURL(await response.blob());
      ui.shot.src = url; if (shotUrl) URL.revokeObjectURL(shotUrl); shotUrl = url;
    };
    take().catch(() => {});
    shotTimer = setInterval(() => take().catch(() => {}), 1500);
  }

  const history = async () => {
    const list = await api('/api/history?module=advanced');
    if (!list.length) { ui.history.textContent = 'Nessuna attività.'; return; }
    ui.history.replaceChildren(...list.map(i => el('button', { className: 'h', onclick: guard(async () => {
      if (busy(task)) return say('Attendi la fine dell\'attività in corso.', true);
      const t = await api('/api/task?id=' + i.id);
      viewing = t.id; cleared = '';
      task = Object.assign(t, { progress: t.steps && t.steps.length ? Math.round(100 * t.steps.filter(s => s.status === 'fatto').length / t.steps.length) : 0, elapsed: t.seconds || 0 });
      ui.goal.value = t.request; draw(); scrollTo(0, 0);
    }) }, el('span', { textContent: i.request.slice(0, 90) }), el('span', { className: 'dim', textContent: i.created + ' · ' + i.status }))));
  };

  const MARK = { fatto: ['[✓]', 'fatto'], 'in corso': ['[…]', 'incorso'], errore: ['[✗]', 'errore'], attesa: ['[ ]', 'attesa'], permesso: ['[!]', 'permesso'] };
  const WORDS = { 'in corso': 'sto lavorando…', 'attende autorizzazione': 'aspetto il tuo permesso', 'in pausa': 'in pausa' };
  const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

  function draw() {
    const t = task, running = busy(t);
    ui.start.disabled = !!state.running; ui.cancel.disabled = !running; ui.pause.disabled = !running;
    ui.pause.textContent = t && t.paused ? '▶ Continua' : '⏸ Pausa';
    ui.resume.classList.toggle('hide', !t || running || !['interrotta', 'errore'].includes(t.status));
    ui.status.textContent = t ? WORDS[t.status] || t.status : 'pronto';
    const pending = running && state.pending;
    ui.confirm.classList.toggle('hide', !pending);
    if (pending && pending.id !== pendingShown) { pendingShown = pending.id; ui.confirmTitle.textContent = pending.title; ui.confirmDetail.textContent = pending.detail; ui.confirm.scrollIntoView({ block: 'nearest' }); }
    for (const part of ['planCard', 'resultCard', 'replyCard', 'logCard', 'reportCard']) ui[part].classList.add('hide');
    ui.bar.style.width = (t ? t.progress || 0 : 0) + '%';
    if (!t) { ui.now.textContent = ''; ui.meta.textContent = ''; return; }
    const steps = t.steps || [];
    const events = (t.events || []).filter(e => e.kind !== 'esito' || e.text.startsWith('Verificato'));
    const last = events[events.length - 1];
    ui.now.textContent = running && last ? 'Adesso: ' + last.text : '';
    ui.meta.textContent = `Tempo ${clock(t.elapsed || 0)} · ${steps.filter(s => s.status === 'fatto').length}/${steps.length} passi · ${t.actions || 0} azioni · ${t.interventions || 0} tuoi interventi` + (t.model ? ' · ' + t.model : '');
    ui.planCard.classList.toggle('hide', !steps.length);
    ui.editBox.classList.toggle('hide', !running);
    ui.plan.replaceChildren(...steps.map(s => { const [mark, cls] = MARK[pending && s.status === 'in corso' ? 'permesso' : s.status] || MARK.attesa; return el('div', { className: 'custep ' + cls }, el('b', { textContent: mark }), el('span', { textContent: s.text })); }));
    ui.resultCard.classList.toggle('hide', !t.result);
    if (t.result) pretty(ui.result, t.result);
    ui.replyCard.classList.remove('hide');
    ui.logCard.classList.toggle('hide', !events.length);
    ui.events.replaceChildren(...events.slice(-14).map(e => el('div', { className: 'ev ' + e.kind }, el('time', { textContent: e.time }), el('span', { textContent: e.text }))));
    ui.reportCard.classList.toggle('hide', !t.report || running);
    if (t.report && !running) pretty(ui.report, t.report);
  }

  let queueKey = '';
  function drawQueue() {
    const items = state.queue || [], key = items.join('\n');
    if (key === queueKey) return;
    queueKey = key;
    ui.queue.replaceChildren(...items.map((title, index) => el('div', { className: 'row' }, el('span', { className: 'dim', textContent: `In coda ${index + 1}: ${title}` }),
      button('Togli', guard(async () => { await api('/api/cu', { action: 'unqueue', index }); await poll(); })))));
  }

  window.cuOpen = () => { if (!built) build(); history().catch(() => {}); poll().catch(() => {}); };
  window.cuRender = s => {
    if (!built) return;
    const t = s.task;
    if (t && t.module === 'advanced' && (s.running || !viewing && t.id !== cleared)) {
      if (!ui.goal.value || task && ui.goal.value === task.request) ui.goal.value = t.request;  // mai sopra ciò che stai scrivendo
      task = t; viewing = null;
    }
    draw(); drawQueue(); ui.tools.after(task, s.running);
    const key = t ? t.id + t.status : '';
    if (key !== lastStatus) { lastStatus = key; history().catch(() => {}); }
  };
})();
