(() => {
  'use strict';

  function yamlScalar(value) {
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    if (typeof value === 'number') return String(value);
    const s = String(value);
    if (s === '' || /[:#\[\]{}&*!|>'"%@`,?\n\r]|^\s|\s$/.test(s) || /^(true|false|null|yes|no|on|off|\d+(\.\d+)?)$/i.test(s)) {
      return JSON.stringify(s);
    }
    return s;
  }

  function sanitizeFilename(name) {
    const clean = (name || 'Mario').trim().replace(/[<>:"/\\|?*\x00-\x1f]/g, '_');
    return (clean || 'Mario') + '.yaml';
  }

  function validate(schema, state) {
    const errors = [];
    const warnings = [];
    const name = (state.name || '').trim();

    if (!name) {
      errors.push('Player name cannot be empty.');
    } else {
      if (name.length > 16) errors.push('Player name must be 16 characters or fewer for Archipelago.');
      if (/[{}]/.test(name)) errors.push('Player name cannot contain curly braces ({ or }).');
    }

    const v = state.values;
    const disabledInclude = schema.options.filter(o => o.key.startsWith('include_') && v[o.key] === false);
    if (disabledInclude.length >= 6) {
      warnings.push(`${disabledInclude.length} moon categories are disabled. Turning off too many moon pools can cause Archipelago generation to fail.`);
    }

    if (v.goal === 'festival') {
      const postMetro = ['snow_moon_count', 'seaside_moon_count', 'luncheon_moon_count', 'ruined_moon_count', 'bowsers_moon_count'];
      const changedPost = postMetro.filter(k => {
        const opt = schema.options.find(o => o.key === k);
        return opt && v[k] !== opt.default;
      });
      if (changedPost.length > 0) {
        warnings.push('Goal is set to Festival: post-Metro kingdom moon caps are ignored by the world.');
      }
    }

    const goalMoons = {
      dark_side: ['dark_side_moons'],
      darker_side: ['dark_side_moons', 'darker_side_moons'],
      moon_hunt: ['moon_hunt_moons']
    };
    const used = goalMoons[v.goal] || [];
    const ignored = schema.options.filter(o => o.group === 'goal_moons' && !used.includes(o.key) && v[o.key] !== o.default);
    if (ignored.length > 0) {
      warnings.push(`The selected goal ignores: ${ignored.map(o => o.display_name).join(', ')}.`);
    }
    if (v.goal === 'darker_side' && v.darker_side_moons < v.dark_side_moons) {
      warnings.push('Darker Side Moons is below Dark Side Moons, so it is raised to match.');
    }

    if (v.filler_traps > 0 && v.shop_checks === false) {
      warnings.push('Traps replace filler items, and most settings leave almost no filler. Turn on Shop Checks to make room for traps.');
    }

    if (v.talkatoo_mode === true) {
      warnings.push('Talkatoo Mode shows non-AP moons as already collected and blocks moons Talkatoo has not named. Use a dedicated fresh save file.');
    }

    return { errors, warnings };
  }

  function countOverrides(schema, values) {
    let count = 0;
    for (const opt of schema.options) {
      if (values[opt.key] !== opt.default) count += 1;
    }
    return count;
  }

  function buildYaml(schema, state, opts = {}) {
    const includeDefaults = Boolean(opts.includeDefaults);
    const includeComments = opts.includeComments !== false;
    const lines = [];

    if (includeComments) {
      lines.push(`# Odyssey Decrypted — ${schema.game} (world v${schema.world_version}, SMO v${schema.target_smo_version})`);
      lines.push('# Generated with https://decryptu.github.io/odyssey-decrypted/yaml.html');
      lines.push('');
    }

    lines.push(`name: ${yamlScalar((state.name || 'Mario').trim() || 'Mario')}`);
    const desc = (state.description || '').trim();
    lines.push(`description: ${yamlScalar(desc || `Odyssey Decrypted (${schema.game})`)}`);
    lines.push(`game: ${yamlScalar(schema.game)}`);
    lines.push(`${yamlScalar(schema.game)}:`);

    let wroteAny = false;
    for (const opt of schema.options) {
      const val = state.values[opt.key];
      if (!includeDefaults && val === opt.default) continue;
      lines.push(`  ${opt.key}: ${yamlScalar(val)}`);
      wroteAny = true;
    }

    if (!wroteAny) {
      const goalOpt = schema.options.find(o => o.key === 'goal');
      lines.push(`  goal: ${yamlScalar(goalOpt ? state.values.goal : 'mushroom_kingdom')}`);
    }

    return lines.join('\n') + '\n';
  }

  function parseSimpleYaml(text, schema) {
    const byKey = new Map(schema.options.map(o => [o.key, o]));
    const parsed = { name: null, description: null, values: {}, unknown: [] };
    const lines = text.replace(/\r\n?/g, '\n').split('\n');
    let inGameBlock = false;

    for (const rawLine of lines) {
      const line = rawLine.replace(/#.*$/, '');
      if (!line.trim()) continue;

      const indent = line.match(/^(\s*)/)[1].length;
      const match = line.trim().match(/^([^:]+):\s*(.*)$/);
      if (!match) continue;

      const key = match[1].trim().replace(/^["']|["']$/g, '');
      const rawVal = match[2].trim().replace(/^["']|["']$/g, '');

      if (indent === 0) {
        inGameBlock = key === schema.game;
        if (key === 'name' && rawVal) parsed.name = rawVal;
        else if (key === 'description' && rawVal) parsed.description = rawVal;
        continue;
      }

      if (!inGameBlock) continue;
      const opt = byKey.get(key);
      if (!opt) {
        parsed.unknown.push(key);
        continue;
      }
      if (opt.type === 'toggle') {
        if (/^(true|yes|on|1)$/i.test(rawVal)) parsed.values[key] = true;
        else if (/^(false|no|off|0)$/i.test(rawVal)) parsed.values[key] = false;
      } else if (opt.type === 'choice') {
        if (opt.choices.includes(rawVal)) parsed.values[key] = rawVal;
      } else if (opt.type === 'range') {
        const n = Number(rawVal);
        if (Number.isInteger(n) && n >= opt.min && n <= opt.max) parsed.values[key] = n;
      }
    }
    return parsed;
  }

  window.OdysseyYamlCore = {
    sanitizeFilename,
    validate,
    countOverrides,
    buildYaml,
    parseSimpleYaml
  };
})();
