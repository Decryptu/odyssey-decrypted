(() => {
  'use strict';

  const STORAGE_KEY = 'odyssey-decrypted-setup-v1';
  const RELEASES_URL = 'https://github.com/Decryptu/odyssey-decrypted/releases';
  const AP_URL = 'https://github.com/ArchipelagoMW/Archipelago/releases/latest';

  const CHOICES = {
    role: ['join', 'host', 'solo'],
    platform: ['eden', 'ryujinx', 'switch'],
    hosting: ['web', 'local'],
    tracker: ['builtin', 'poptracker']
  };

  const state = {
    role: 'join',
    platform: 'eden',
    hosting: 'web',
    tracker: 'builtin',
    done: {}
  };

  let storageOk = true;
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (saved && typeof saved === 'object') {
      for (const key of Object.keys(CHOICES)) {
        if (CHOICES[key].includes(saved[key])) state[key] = saved[key];
      }
      if (saved.done && typeof saved.done === 'object') {
        for (const [k, v] of Object.entries(saved.done)) {
          if (v === true) state.done[k] = true;
        }
      }
    }
  } catch {
    storageOk = false;
  }

  function save() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch {
      storageOk = false;
    }
    const warn = document.getElementById('setup-storage');
    if (warn) warn.hidden = storageOk;
  }

  function stepDefs() {
    return {
      dump: [
        'Prepare your Super Mario Odyssey v1.4.0 / v1.4.1 dump & keys',
        'Have your own legally dumped Super Mario Odyssey <strong>Base NSP</strong>, <strong>v1.4.0 or v1.4.1 Update NSP</strong>, and Switch <code>prod.keys</code> ready on your PC. These stay local and are used to extract moon/capture names.'
      ],
      archipelago: [
        'Install Archipelago Launcher',
        `Install the latest <a href="${AP_URL}">Archipelago Launcher</a> (0.6.8 or newer) on your PC.`
      ],
      apworld: [
        'Install odyssey_decrypted.apworld',
        `Download <code>odyssey_decrypted.apworld</code> from <a href="${RELEASES_URL}">Releases</a> and drop it into Archipelago's <code>custom_worlds/</code> folder (or drag it onto the Launcher), then restart the Launcher.`
      ],
      yaml_join: [
        'Create your player YAML and send it to your host',
        'Open the <a href="./yaml.html">Odyssey Decrypted YAML Generator</a>, pick a preset or customize your options, download your <code>.yaml</code>, and send it to your host.'
      ],
      yaml_host: [
        'Collect every player YAML',
        'Use the <a href="./yaml.html">Odyssey Decrypted YAML Generator</a> for your own slot and collect a <code>.yaml</code> from every other player. Place all YAMLs in Archipelago\'s <code>Players/</code> folder (each needs a unique player name; move out old YAMLs).'
      ],
      yaml_solo: [
        'Create your solo YAML',
        'Use the <a href="./yaml.html">Odyssey Decrypted YAML Generator</a> to customize your options, download your <code>.yaml</code>, and place it in Archipelago\'s <code>Players/</code> folder (remove any other YAMLs you do not want in this seed).'
      ],
      generate: [
        'Generate the Archipelago seed',
        'In Archipelago Launcher, click <strong>Generate</strong>. Wait for it to finish and locate the new <code>AP_*.zip</code> in Archipelago\'s <code>output/</code> folder. Do not unzip it.'
      ],
      host_web: [
        'Open an online room on archipelago.gg',
        'Upload the generated <code>AP_*.zip</code> at <a href="https://archipelago.gg/uploads">archipelago.gg/uploads</a> and click <strong>Create New Room</strong>. Share the room address (e.g. <code>archipelago.gg:38281</code>) and slot names with players.'
      ],
      host_local: [
        'Start the local Archipelago server',
        'In Archipelago Launcher, click <strong>Host</strong> and pick the generated <code>AP_*.zip</code>. Keep the server window open while playing; connect to <code>127.0.0.1</code> and the port printed in the window (default <code>38281</code>).'
      ],
      platform_eden: [
        'Install the mod in Eden',
        'Open <strong>Odyssey Decrypted Client</strong> from the Archipelago Launcher and run <code>/setup</code> to extract moon/capture tables and build the v1.4.0 / v1.4.1 <code>subsdk9</code> mod. Deploy the <code>0100000000010000</code> mod folder into Eden\'s Atmosphere/mod directory (right-click Super Mario Odyssey in Eden → <strong>Open Mod Data Location</strong>).'
      ],
      platform_ryujinx: [
        'Install the mod in Ryujinx',
        'Open <strong>Odyssey Decrypted Client</strong> from the Archipelago Launcher and run <code>/setup</code> to extract moon/capture tables, build the v1.4.0 / v1.4.1 mod, and deploy it to Ryujinx\'s Atmosphere/mods folder for title <code>0100000000010000</code>.'
      ],
      platform_switch: [
        'Deploy the mod to your Switch SD card',
        'Make sure your Switch (Atmosphere CFW) is on the same LAN as your PC. Open <strong>Odyssey Decrypted Client</strong> from the Archipelago Launcher, run <code>/setup</code> to bake your PC\'s LAN subnet and build the v1.4.0 / v1.4.1 <code>subsdk9</code> mod, then copy <code>atmosphere/contents/0100000000010000/</code> onto your Switch SD card.'
      ],
      poptracker: [
        'Install the PopTracker pack',
        `Download <a href="https://github.com/black-sliver/PopTracker/releases">PopTracker</a> and grab the latest SMO PopTracker pack from <a href="${RELEASES_URL}">Releases</a>. Load it and click the AP icon to connect with the same room address and slot name.`
      ],
      new_save: [
        'Boot SMO and start a fresh save BEFORE opening Odyssey Decrypted Client',
        '<strong>Important:</strong> Launch Super Mario Odyssey (v1.4.0 / v1.4.1) and start a brand-new save file first. Loading a save with existing progress while the client is listening can replay old moons as fresh checks.'
      ],
      connect: [
        'Connect in Odyssey Decrypted Client and play',
        'Open <strong>Odyssey Decrypted Client</strong> from the Archipelago Launcher, enter the room address (host:port), your slot name, and password if any, then click <strong>Connect</strong>. Once Cappy joins you in Cap Kingdom, he will pop a <em>"Connected to Archipelago"</em> bubble.'
      ]
    };
  }

  function activeStepIds() {
    const ids = ['dump', 'archipelago', 'apworld'];
    if (state.role === 'join') {
      ids.push('yaml_join');
    } else if (state.role === 'host') {
      ids.push('yaml_host', 'generate', state.hosting === 'web' ? 'host_web' : 'host_local');
    } else {
      ids.push('yaml_solo', 'generate', state.hosting === 'web' ? 'host_web' : 'host_local');
    }
    ids.push(`platform_${state.platform}`);
    if (state.tracker === 'poptracker') ids.push('poptracker');
    ids.push('new_save', 'connect');
    return ids;
  }

  function updateProgress() {
    const ids = activeStepIds();
    const completed = ids.filter(id => state.done[id]).length;
    const countEl = document.getElementById('setup-count');
    const fillEl = document.getElementById('setup-fill');
    const doneEl = document.getElementById('setup-done');
    if (countEl) countEl.textContent = `${completed} / ${ids.length}`;
    if (fillEl) fillEl.style.width = ids.length ? `${(completed / ids.length) * 100}%` : '0%';
    if (doneEl) doneEl.hidden = ids.length === 0 || completed !== ids.length;
    document.querySelectorAll('#setup-steps input[data-step]').forEach(cb => {
      cb.closest('li').classList.toggle('is-done', cb.checked);
    });
  }

  function render() {
    for (const key of Object.keys(CHOICES)) {
      document.querySelectorAll(`input[name="${key}"]`).forEach(el => {
        el.checked = el.value === state[key];
      });
    }
    const hostingGroup = document.getElementById('group-hosting');
    if (hostingGroup) hostingGroup.hidden = state.role === 'join';

    const defs = stepDefs();
    const ids = activeStepIds();
    const listEl = document.getElementById('setup-steps');
    if (listEl) {
      listEl.innerHTML = ids.map((id, idx) => {
        const [title, body] = defs[id];
        const checked = state.done[id] ? 'checked' : '';
        const doneCls = state.done[id] ? ' is-done' : '';
        return `<li class="step-item${doneCls}">
          <label class="step-label">
            <input type="checkbox" data-step="${id}" ${checked}>
            <div>
              <span class="step-num">Step ${idx + 1}</span>
              <span class="step-title">${title}</span>
              <p class="step-body">${body}</p>
            </div>
            <span class="step-status" aria-hidden="true">Done</span>
          </label>
        </li>`;
      }).join('');
    }
    updateProgress();
  }

  document.addEventListener('change', event => {
    const t = event.target;
    if (t.matches('#setup-wizard input[type="radio"]')) {
      state[t.name] = t.value;
      render();
      save();
    } else if (t.matches('#setup-steps input[data-step]')) {
      state.done[t.dataset.step] = t.checked;
      updateProgress();
      save();
    }
  });

  const resetBtn = document.getElementById('setup-reset');
  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      state.done = {};
      render();
      save();
    });
  }

  render();
  save();
})();
