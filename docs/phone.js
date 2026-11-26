'use strict';
// Azioni "sul telefono": l'AI (o le regole) propone, l'utente esegue con un tocco. Solo tipi ammessi.
const Phone = (() => {
  const enc = encodeURIComponent;
  const num = v => String(v || '').replace(/[^\d+*#]/g, '');
  const stamp = v => String(v || '').replace(/[-:]/g, '').slice(0, 15);

  // Trasforma un'azione proposta in {label, url} oppure {label, copy|share|ics}. Ritorna null se non ammessa.
  function build(a) {
    if (!a || typeof a !== 'object') return null;
    const t = String(a.text || '');
    switch (a.type) {
      case 'call': return num(a.number) ? {label: '📞 Chiama ' + num(a.number), url: 'tel:' + num(a.number)} : null;
      case 'sms': return {label: '💬 Prepara SMS' + (num(a.number) ? ' a ' + num(a.number) : ''), url: 'sms:' + num(a.number) + '?&body=' + enc(t)};
      case 'whatsapp': return {label: '🟢 Prepara messaggio WhatsApp', url: 'https://wa.me/' + num(a.number).replace(/\D/g, '') + '?text=' + enc(t)};
      case 'email': return {label: '✉️ Prepara e-mail', url: 'mailto:' + enc(a.to || '').replace('%40', '@') + '?subject=' + enc(a.subject || '') + '&body=' + enc(t)};
      case 'map': return a.query ? {label: '🗺 Apri mappa: ' + a.query, url: 'https://www.google.com/maps/search/?api=1&query=' + enc(a.query)} : null;
      case 'search': return a.query ? {label: '🔎 Cerca: ' + a.query, url: 'https://www.google.com/search?q=' + enc(a.query)} : null;
      case 'web': {
        let u; try { u = new URL(a.url); } catch (e) { return null; }
        return u.protocol === 'https:' ? {label: '🌐 Apri ' + u.hostname, url: u.href} : null;
      }
      case 'shortcut': return a.name ? {label: '⚡ Esegui il Comando Rapido «' + a.name + '» (iPhone)', url: 'shortcuts://run-shortcut?name=' + enc(a.name) + (t ? '&input=text&text=' + enc(t) : '')} : null;
      case 'copy': return t ? {label: '📋 Copia il testo', copy: t} : null;
      case 'share': return t ? {label: '📤 Condividi il testo', share: t} : null;
      case 'event': {
        if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(a.start || '')) return null;
        const esc = v => String(v || '').replace(/([\\;,])/g, '\\$1').replace(/\r?\n/g, '\\n');
        const start = stamp(a.start.length === 16 ? a.start + ':00' : a.start);
        const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//AI Workstation//IT', 'BEGIN:VEVENT',
          'UID:' + Date.now() + '@aiws', 'DTSTAMP:' + stamp(new Date().toISOString()) + 'Z', 'DTSTART:' + start, 'DURATION:PT1H',
          'SUMMARY:' + esc(a.title || 'Promemoria'), 'DESCRIPTION:' + esc(t), 'BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Promemoria', 'TRIGGER:-PT10M', 'END:VALARM', 'END:VEVENT', 'END:VCALENDAR'];
        return {label: '📅 Aggiungi al calendario: ' + (a.title || 'Promemoria'), ics: lines.join('\r\n')};
      }
      default: return null;
    }
  }

  // Senza chiave AI: comandi semplici
  function rules(text) {
    const s = text.trim();
    let m;
    if ((m = s.match(/^(?:chiama|telefona(?: a)?)\s+([+\d][\d\s.-]{3,})$/i))) return {reply: 'Pronto: tocca per chiamare.', actions: [{type: 'call', number: m[1]}]};
    if ((m = s.match(/^(?:manda|invia|scrivi)\s+(?:un\s+)?(?:sms|messaggio)\s+a\s+([+\d][\d\s.-]{3,})\s*[:,]\s*(.+)$/is))) return {reply: 'Messaggio preparato.', actions: [{type: 'sms', number: m[1], text: m[2]}]};
    if ((m = s.match(/^(?:portami a|naviga (?:verso|a)|mappa(?: di)?)\s+(.+)$/i))) return {reply: 'Ecco la mappa.', actions: [{type: 'map', query: m[1]}]};
    if ((m = s.match(/^(?:cerca)\s+(.+)$/i))) return {reply: 'Ricerca pronta.', actions: [{type: 'search', query: m[1]}]};
    if ((m = s.match(/^(?:esegui|avvia)\s+(?:il\s+)?comando(?: rapido)?\s+(.+)$/i))) return {reply: 'Tocca per avviarlo.', actions: [{type: 'shortcut', name: m[1]}]};
    return {reply: 'Senza chiave Gemini capisco solo: «chiama 333…», «manda un messaggio a 333…: testo», «mappa di …», «cerca …», «esegui il comando rapido …». Aggiungi la chiave nelle Impostazioni per le richieste libere.', actions: []};
  }

  const SYSTEM = `Sei l'assistente di AI Workstation sul telefono dell'utente. Non puoi controllare il telefono: proponi azioni che l'utente esegue con un tocco.
Rispondi SOLO con JSON: {"reply":"testo breve in italiano","actions":[...]}. Tipi ammessi:
call{number}, sms{number,text}, whatsapp{number,text}, email{to,subject,text}, map{query}, search{query}, web{url https}, shortcut{name,text}, copy{text}, share{text}, event{title,start:"AAAA-MM-GGTHH:MM",text}.
Non inventare numeri, indirizzi o nomi di comandi rapidi: se mancano chiedili in reply. Non dire di aver fatto qualcosa: l'hai solo preparato. Mai pagamenti o password.`;

  async function plan(history, key) {
    if (!key) return rules(history[history.length - 1].text);
    const models = ['gemini-3.5-flash-lite', 'gemini-3.1-flash-lite', 'gemini-flash-lite-latest'];
    const body = {
      system_instruction: {parts: [{text: SYSTEM + '\nOra: ' + new Date().toString()}]},
      contents: history.slice(-10).map(h => ({role: h.who === 'tu' ? 'user' : 'model', parts: [{text: h.text}]})),
      generationConfig: {responseMimeType: 'application/json', temperature: 0.2}
    };
    let problem = 'nessuna risposta';
    for (const model of models) {
      const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`,
        {method: 'POST', headers: {'Content-Type': 'application/json', 'x-goog-api-key': key}, body: JSON.stringify(body)});
      if (r.ok) {
        const d = await r.json();
        try { return JSON.parse(d.candidates[0].content.parts[0].text); } catch (e) { problem = 'risposta non leggibile'; continue; }
      }
      problem = r.status === 429 ? 'quota Gemini esaurita' : r.status === 400 || r.status === 403 ? 'chiave Gemini non valida' : 'errore ' + r.status;
      if (r.status === 400 || r.status === 403) break;
    }
    throw new Error('Gemini: ' + problem + '.');
  }

  return {build, rules, plan};
})();
if (typeof module !== 'undefined') module.exports = Phone;
