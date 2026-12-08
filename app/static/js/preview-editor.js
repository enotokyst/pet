(() => {
  'use strict';
  const entries = [...document.querySelectorAll('[data-slide-id]')].map(section => {
    const entry = {section, document: JSON.parse(section.querySelector('.slide-document').textContent), dirty: false, pending: null, revision: 0};
    const button = section.querySelector('.save-slide'), status = section.querySelector('.save-status');
    const message = (text, state) => {status.textContent = text; status.dataset.state = state;};
    section.querySelectorAll('[data-layer-id]').forEach(field => {
      field.addEventListener('input', () => {
        entry.document.layers.find(layer => layer.id === field.dataset.layerId).text = field.innerText.replace(/\r\n/g, '\n');
        entry.dirty = true; entry.revision++; button.disabled = false;
        message('Есть несохранённые изменения', 'dirty');
      });
    });
    entry.save = async () => {
      if (entry.pending) await entry.pending;
      if (!entry.dirty) return;
      const revision = entry.revision;
      button.disabled = true; message('Сохранение…', '');
      entry.pending = (async () => {
        const response = await fetch(`/api/slides/${section.dataset.slideId}/design`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({document:entry.document})});
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || 'Не удалось сохранить текст');
        if (revision === entry.revision) {entry.document = result.document; entry.dirty = false; message('Сохранено', 'saved');}
        else message('Есть новые несохранённые изменения', 'dirty');
      })();
      try {await entry.pending;} catch(error) {message(error.message, 'error'); throw error;}
      finally {entry.pending = null; button.disabled = !entry.dirty;}
    };
    button.addEventListener('click', () => entry.save().catch(() => {}));
    section.querySelector('a').addEventListener('click', async event => {
      if (!entry.dirty && !entry.pending) return;
      event.preventDefault();
      try {await entry.save(); if (!entry.dirty) window.location.assign(event.target.closest('a').href);} catch (_) {}
    });
    return entry;
  });
  window.addEventListener('beforeunload', event => {if (entries.some(e => e.dirty || e.pending)) {event.preventDefault(); event.returnValue = '';}});
  document.getElementById('preview-export').addEventListener('submit', async event => {
    if (!entries.some(e => e.dirty || e.pending)) return;
    event.preventDefault();
    try {await Promise.all(entries.map(e => e.save())); if (!entries.some(e => e.dirty)) event.target.submit();} catch (_) {}
  });
})();
