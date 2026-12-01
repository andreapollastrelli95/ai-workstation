// CU Avanzato: strumenti (PC Doctor, programmi, procedure, memoria, nuovo progetto) e proposta di salvataggio.
// Usa le funzioni comuni di index.html solo quando viene chiamato. Il testo esterno entra solo come testo.
window.cuTools = function (fill) {
  const button = (text, action, cls = '') => el('button', { textContent: text, onclick: action, className: cls });
  const dim = text => el('div', { className: 'dim', textContent: text });
  const row = (...kids) => el('div', { className: 'row' }, ...kids);
  const input = (placeholder, value = '') => el('input', { type: 'text', placeholder, value });
  const post = body => api('/api/cu', body);
  const panel = el('div', { id: 'cuPanel' });
  const show = (...kids) => panel.replaceChildren(...kids);

  // --- PC Doctor ---
  const doctor = guard(async () => {
    show(dim('Controllo il PC (sola lettura, senza AI, può servire mezzo minuto)…'));
    const r = await api('/api/cu?what=doctor');
    const line = (label, text) => el('div', {}, el('b', { textContent: label + ': ' }), text);
    show(el('h3', { textContent: r.problemi.length ? `${r.problemi.length} cose da guardare` : 'Nessun problema rilevato' }),
      ...r.problemi.map(p => el('div', { className: 'card cuproblem' },
        el('strong', { textContent: `[${p.gravita.toUpperCase()}] ${p.rilevato}` }),
        line('Prove', p.prove), line('Probabile (ipotesi)', p.probabile), line('Proposta', p.proposta), line('Rischio', p.rischio),
        row(button('Approfondisci con l\'agente', () => fill(`Approfondisci questo problema del mio PC senza modificare nulla: ${p.rilevato}. Dati: ${p.prove}. Poi proponi cosa fare.`))))),
      dim('Controllato: ' + r.controllati.join(', ') + '.'),
      r.non_letti.length ? dim('Non è stato possibile leggere: ' + r.non_letti.join(', ') + '.') : '',
      dim('PC Doctor non modifica nulla.'));
  });

  // --- programmi ---
  function software() {
    const q = input('Nome o tipo di programma, es. pdf, 7zip, video editor');
    const out = el('div', { id: 'cuSoftware' });
    const search = guard(async () => {
      out.replaceChildren(dim('Cerco nel catalogo winget di Microsoft…'));
      const list = await api('/api/cu?what=software&q=' + encodeURIComponent(q.value));
      out.replaceChildren(...(list.length ? list.map(p => {
        const info = el('pre', { className: 'hide' });
        return el('div', { className: 'card' }, el('strong', { textContent: p.nome }), dim(`${p.id} · versione ${p.versione}`),
          row(button('Dettagli (editore, licenza, sito)', guard(async () => { info.classList.remove('hide'); info.textContent = 'Leggo…'; info.textContent = (await api('/api/cu?what=details&id=' + encodeURIComponent(p.id))).text; })),
            button('Installa (chiede conferma)', guard(async () => { await post({ action: 'install', package: p.id }); await poll(); scrollTo(0, 0); }))),
          info);
      }) : [dim('Nessun risultato nel catalogo.')]));
    });
    q.addEventListener('keydown', e => { if (e.key === 'Enter') search(); });
    show(dim('Catalogo ufficiale di Windows. Controlla sempre editore e licenza: «gratuito» non è garantito.'), q, row(button('Cerca', search, 'primary')), out);
    q.focus();
  }

  // --- procedure ---
  function editor(w = { title: '', data: { goal: '', steps: [], at: '' } }) {
    const name = input('Nome', w.title), goal = el('textarea', { rows: 3, placeholder: 'Obiettivo', value: w.data.goal });
    const steps = el('textarea', { rows: 5, placeholder: 'Un passo per riga (facoltativo)', value: w.data.steps.join('\n') });
    const at = input('Orario ogni giorno, es. 18:30 (vuoto = mai)', w.data.at);
    show(el('h3', { textContent: w.id ? 'Modifica procedura' : 'Nuova procedura' }), name, goal, steps, at,
      dim('L\'orario vale solo mentre AI Workstation è aperta; le conferme restano.'),
      row(button('Salva', guard(async () => { await post({ action: 'save_workflow', id: w.id, title: name.value, goal: goal.value, steps: steps.value.split('\n'), at: at.value }); await workflows(); }), 'primary'),
        button('Indietro', () => workflows())));
  }
  const workflows = guard(async () => {
    const list = await api('/api/cu?what=workflows');
    const act = (action, id) => guard(async () => { await post({ action, id }); await poll(); if (action === 'run_workflow') scrollTo(0, 0); else await workflows(); });
    show(row(button('Nuova procedura', () => editor()), button('Automazioni classiche', () => go('automations'))),
      ...(list.length ? list.map(w => el('div', { className: 'card cuflow' }, el('strong', { textContent: w.title }),
        dim(`${w.data.steps.length} passi${w.data.at ? ' · ogni giorno alle ' + w.data.at : ''}`),
        row(button('Esegui', act('run_workflow', w.id), 'primary'), button('In coda', act('queue_workflow', w.id)),
          button('Modifica', () => editor(w)), button('Duplica', act('duplicate', w.id)),
          button('Elimina', guard(async () => { if (confirm('Eliminare questa procedura?')) { await post({ action: 'delete_workflow', id: w.id }); await workflows(); } })))))
        : [dim('Nessuna procedura. Dopo un obiettivo riuscito ti propongo di salvarla.')]));
  });

  // --- memoria ---
  const memory = guard(async () => {
    const m = await api('/api/cu?what=memory');
    const change = c => guard(async () => { await post({ action: 'memory', change: c }); await memory(); });
    const on = el('input', { type: 'checkbox', checked: m.on, onchange: () => change({ action: 'toggle', on: on.checked })() });
    const text = input('Es. Preferisco programmi open source');
    show(el('label', {}, on, ' Usa la memoria (le voci vengono inviate al modello insieme alle richieste)'),
      ...(m.items.length ? m.items.map(i => { const field = input('', i.text); return el('div', { className: 'row cumemory' }, Object.assign(field, { style: 'flex:1;width:auto' }), button('Salva', () => change({ action: 'update', id: i.id, text: field.value })()), button('Dimentica', change({ action: 'delete', id: i.id }))); }) : [dim('Memoria vuota. Salvo solo ciò che aggiungi tu.')]),
      text, row(button('Ricorda', guard(async () => { await post({ action: 'memory', change: { action: 'add', text: text.value } }); await memory(); }), 'primary'),
        button('Aggiungi le informazioni di questo PC', change({ action: 'pc' })),
        button('Esporta memoria e procedure', guard(async () => {
          const data = await api('/api/cu?what=export');
          const link = el('a', { href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })), download: 'ai-workstation-memoria.json' });
          link.click(); say('Esportazione salvata nei Download.');
        }))));
  });

  // --- nuovo progetto ---
  function project() {
    const name = input('Nome della cartella nuova in Documenti, es. sito-prova');
    const goal = el('textarea', { rows: 3, placeholder: 'Che cosa deve fare il progetto?' });
    show(name, goal, dim('Si apre il modulo Crea Software, che lavora solo in quella cartella e chiede conferma prima di eseguire codice.'),
      row(button('Crea il progetto', guard(async () => { await post({ action: 'project', name: name.value, goal: goal.value }); go('code'); await poll(); }), 'primary')));
  }

  const TOOLS = [
    ['🔧 PC Doctor', 'diagnosi senza modifiche, senza AI', doctor],
    ['💻 Programmi', 'cerca, confronta, installa con conferma', software],
    ['⚙️ Procedure', 'salva, modifica, esegui, programma', workflows],
    ['🧠 Memoria', 'cosa ricorda di te: tutto visibile', memory],
    ['🛠️ Project Builder', 'nuovo progetto in Documenti', project],
    ['🌐 Ricerca', 'apre il modulo Ricerca Web', () => go('research')],
    ['👥 Team AI', 'apre i tre ruoli (più agenti)', () => go('team')]];
  const root = el('div', { className: 'card' }, el('h3', { textContent: 'Strumenti' }),
    el('div', { className: 'cutools' }, ...TOOLS.map(([title, hint, action]) => el('button', { onclick: action }, el('strong', { textContent: title }), el('small', { textContent: hint })))), panel);

  // --- «Vuoi salvare questa procedura?» ---
  const offer = el('div', { className: 'card hide', id: 'cuOffer' });
  let offered = '';
  function after(task, running) {
    const good = task && !running && task.status === 'completata' && (task.actions || 0) > 1 &&
      !(task.result || '').trim().endsWith('?') && !task.request.includes('procedura salvata');
    if (!good) { offer.classList.add('hide'); offered = ''; return; }
    if (offered === task.id) return;
    offered = task.id;
    const name = input('Nome della procedura', task.request.split('\n')[0].slice(0, 60));
    offer.replaceChildren(el('h3', { textContent: 'Vuoi salvare questa procedura?' }), name,
      row(button('Salva', guard(async () => {
        await post({ action: 'save_workflow', title: name.value, goal: task.request, steps: (task.steps || []).filter(s => s.status === 'fatto').map(s => s.text) });
        offer.classList.add('hide'); say('Salvata: la trovi in Strumenti > Procedure.');
      }), 'primary'), button('No', () => offer.classList.add('hide'))));
    offer.classList.remove('hide');
  }

  return { root, offer, after };
};
