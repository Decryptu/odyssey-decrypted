(() => {
  'use strict';

  const core = window.OdysseyYamlCore;
  let schema = null;
  let activePreset = 'standard';
  const openGroups = {}; // What the player opened or closed, by group id.

  const state = {
    name: 'Mario',
    description: '',
    values: {}
  };

  const $ = id => document.getElementById(id);

  function resetToDefaults() {
    state.values = {};
    for (const opt of schema.options) state.values[opt.key] = opt.default;
  }

  function applyPreset(presetId) {
    const preset = schema.presets.find(p => p.id === presetId);
    if (!preset) return;
    activePreset = presetId;
    resetToDefaults();
    for (const [k, v] of Object.entries(preset.values || {})) {
      if (k in state.values) state.values[k] = v;
    }
    markActivePreset();
    renderGroups();
    updateSidebar();
  }

  function renderPresets() {
    const grid = $('preset-grid');
    grid.innerHTML = schema.presets.map(p => `
      <button type="button" class="preset-btn" data-preset="${p.id}">
        <strong>${p.name}</strong>
        <span>${p.summary}</span>
      </button>
    `).join('');
    markActivePreset();
  }

  function markActivePreset() {
    $('preset-grid').querySelectorAll('[data-preset]').forEach(b => {
      b.classList.toggle('active', b.dataset.preset === activePreset);
      b.setAttribute('aria-pressed', String(b.dataset.preset === activePreset));
    });
  }

  function renderControl(opt) {
    const val = state.values[opt.key];
    if (opt.type === 'toggle') {
      return `<label class="inline-check"><input type="checkbox" data-opt="${opt.key}" aria-label="${opt.display_name}" ${val ? 'checked' : ''}><span>${val ? 'On' : 'Off'}</span></label>`;
    }
    if (opt.type === 'choice') {
      const opts = opt.choices.map(c => `<option value="${c}"${c === val ? ' selected' : ''}>${c.replace(/_/g, ' ')}</option>`).join('');
      return `<select data-opt="${opt.key}" aria-label="${opt.display_name}">${opts}</select>`;
    }
    return `<div class="opt-control">
      <input type="range" data-opt="${opt.key}" aria-label="${opt.display_name}" min="${opt.min}" max="${opt.max}" value="${val}">
      <span class="range-val" data-range-val="${opt.key}">${val}</span>
    </div>`;
  }

  function renderGroups() {
    const query = ($('option-search').value || '').trim().toLowerCase();
    const changedOnly = $('filter-changed').checked;
    const container = $('groups-container');

    const html = schema.groups.map((group, idx) => {
      const opts = schema.options.filter(o => {
        if (o.group !== group.id) return false;
        if (changedOnly && state.values[o.key] === o.default) return false;
        if (query) {
          const hay = `${o.display_name} ${o.key} ${o.description}`.toLowerCase();
          if (!hay.includes(query)) return false;
        }
        return true;
      });
      if (opts.length === 0) return '';

      const changedCount = opts.filter(o => state.values[o.key] !== o.default).length;
      // A filter opens every group that has a match.
      const isOpen = Boolean(query) || changedOnly || (openGroups[group.id] ?? idx === 0);

      const rows = opts.map(o => {
        const changed = state.values[o.key] !== o.default;
        return `<div class="opt-row${changed ? ' is-changed' : ''}" data-row="${o.key}">
          <div>
            <span class="opt-name">${o.display_name}</span>
            <span class="opt-key">${o.key}</span>
          </div>
          ${renderControl(o)}
          <p class="opt-desc">${o.description}</p>
        </div>`;
      }).join('');

      return `<details class="opt-group" data-group="${group.id}" ${isOpen ? 'open' : ''}>
        <summary>
          <span>${group.title}</span>
          <span class="group-meta">${opts.length} option${opts.length === 1 ? '' : 's'}${changedCount ? ` · ${changedCount} changed` : ''}</span>
        </summary>
        <div class="opt-list">${rows}</div>
      </details>`;
    }).filter(Boolean).join('');

    container.innerHTML = html || '<p style="color:var(--smo-ink-muted)">No options match the current filter.</p>';
  }

  function updateSidebar() {
    const { errors, warnings } = core.validate(schema, state);
    const pill = $('validation-pill');
    const list = $('validation-list');

    if (errors.length) {
      pill.textContent = `${errors.length} error${errors.length > 1 ? 's' : ''}`;
      pill.className = 'status-pill err';
    } else if (warnings.length) {
      pill.textContent = `${warnings.length} warning${warnings.length > 1 ? 's' : ''}`;
      pill.className = 'status-pill warn';
    } else {
      pill.textContent = 'Ready';
      pill.className = 'status-pill ok';
    }

    const msgs = [
      ...errors.map(m => `<div class="val-msg err">${m}</div>`),
      ...warnings.map(m => `<div class="val-msg warn">${m}</div>`)
    ];
    list.innerHTML = msgs.length ? msgs.join('') : '<div class="val-msg ok">All options are valid and ready for Archipelago generation.</div>';

    const overrides = core.countOverrides(schema, state.values);
    $('export-filename').textContent = core.sanitizeFilename(state.name);
    $('override-count').textContent = `${overrides} override${overrides === 1 ? '' : 's'}`;
    $('download-yaml').disabled = errors.length > 0;
    $('copy-yaml').disabled = errors.length > 0;

    $('yaml-preview').textContent = core.buildYaml(schema, state, {
      includeDefaults: $('include-defaults').checked,
      includeComments: $('include-comments').checked
    });
  }

  function bindEvents() {
    $('preset-grid').addEventListener('click', e => {
      const btn = e.target.closest('[data-preset]');
      if (btn) applyPreset(btn.dataset.preset);
    });

    $('reset-defaults').addEventListener('click', () => applyPreset('standard'));

    $('player-name').addEventListener('input', e => {
      state.name = e.target.value;
      updateSidebar();
    });

    $('player-description').addEventListener('input', e => {
      state.description = e.target.value;
      updateSidebar();
    });

    $('option-search').addEventListener('input', renderGroups);
    $('filter-changed').addEventListener('change', renderGroups);
    $('include-defaults').addEventListener('change', updateSidebar);
    $('include-comments').addEventListener('change', updateSidebar);

    // `toggle` doesn't bubble. Only a click counts as the player's choice.
    $('groups-container').addEventListener('click', e => {
      const group = e.target.closest('summary')?.parentElement;
      if (group) openGroups[group.dataset.group] = !group.open;
    });

    const setAllOpen = open => {
      for (const group of schema.groups) openGroups[group.id] = open;
      $('groups-container').querySelectorAll('details').forEach(d => { d.open = open; });
    };
    $('expand-all').addEventListener('click', () => setAllOpen(true));
    $('collapse-all').addEventListener('click', () => setAllOpen(false));

    $('groups-container').addEventListener('input', e => {
      const el = e.target;
      const key = el.dataset.opt;
      if (!key) return;
      const opt = schema.options.find(o => o.key === key);
      if (!opt) return;

      if (opt.type === 'toggle') {
        state.values[key] = el.checked;
        const label = el.nextElementSibling;
        if (label) label.textContent = el.checked ? 'On' : 'Off';
      } else if (opt.type === 'range') {
        state.values[key] = Number(el.value);
        const span = document.querySelector(`[data-range-val="${key}"]`);
        if (span) span.textContent = el.value;
      } else {
        state.values[key] = el.value;
      }

      activePreset = null;
      markActivePreset();
      const row = el.closest('[data-row]');
      if (row) row.classList.toggle('is-changed', state.values[key] !== opt.default);
      updateSidebar();
    });

    $('download-yaml').addEventListener('click', () => {
      const yamlText = $('yaml-preview').textContent;
      const blob = new Blob([yamlText], { type: 'text/yaml;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = core.sanitizeFilename(state.name);
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });

    $('copy-yaml').addEventListener('click', async () => {
      const status = $('copy-status');
      try {
        await navigator.clipboard.writeText($('yaml-preview').textContent);
        status.textContent = 'Copied YAML to clipboard.';
      } catch {
        status.textContent = 'Clipboard unavailable — select and copy from the preview box below.';
      }
      status.hidden = false;
      setTimeout(() => { status.hidden = true; }, 2600);
    });

    $('import-file').addEventListener('change', async e => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const text = await file.text();
      e.target.value = '';
      const imported = core.parseSimpleYaml(text, schema);
      const status = $('import-status');
      status.hidden = false;
      if (!imported.foundGame) {
        status.textContent = `${file.name} has no ${schema.game} section, so nothing was imported.`;
        return;
      }
      resetToDefaults();
      if (imported.name) {
        state.name = imported.name;
        $('player-name').value = imported.name;
      }
      state.description = imported.description ?? '';
      $('player-description').value = state.description;
      for (const [k, v] of Object.entries(imported.values)) state.values[k] = v;
      activePreset = null;
      markActivePreset();
      renderGroups();
      updateSidebar();

      const count = Object.keys(imported.values).length;
      status.textContent = `Imported ${count} option${count === 1 ? '' : 's'} from ${file.name}` +
        (imported.unknown.length ? ` (${imported.unknown.length} unrecognized key${imported.unknown.length === 1 ? '' : 's'} skipped).` : '.') +
        (imported.skipped.length ? ` Set these yourself, their values can't be imported: ${imported.skipped.join(', ')}.` : '');
    });
  }

  async function init() {
    try {
      const res = await fetch('./yaml-schema.json');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      schema = await res.json();
      $('world-version').textContent = `v${schema.world_version} · SMO ${schema.target_smo_version}`;
      resetToDefaults();
      bindEvents();
      renderPresets();
      renderGroups();
      updateSidebar();
    } catch (err) {
      $('groups-container').innerHTML = `<p style="color:var(--smo-red)">Failed to load yaml-schema.json: ${err.message}</p>`;
    }
  }

  init();
})();
