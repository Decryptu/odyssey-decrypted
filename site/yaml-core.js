(() => {
  'use strict';

  function yamlScalar(value) {
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    if (typeof value === 'number') return String(value);
    const s = String(value);
    // Quote anything YAML could read as something other than this text.
    if (!/^[A-Za-z_][\w .()+-]*$/.test(s) || /\s$/.test(s) || /^(true|false|null|yes|no|on|off|y|n)$/i.test(s)) {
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

  /** The value of a one-line YAML scalar, without its quotes or trailing comment. */
  function parseScalar(raw) {
    const text = raw.trim();
    const double = text.match(/^"((?:[^"\\]|\\.)*)"/);
    if (double) {
      try { return JSON.parse(`"${double[1]}"`); } catch { return double[1]; }
    }
    const single = text.match(/^'((?:[^']|'')*)'/);
    if (single) return single[1].replace(/''/g, "'");
    return text.replace(/(^|\s)#.*$/, '').trim();
  }

  /** Returns undefined when the value isn't one this generator can represent. */
  function readOption(opt, raw) {
    if (opt.type === 'toggle') {
      if (/^(true|yes|on|1)$/i.test(raw)) return true;
      if (/^(false|no|off|0)$/i.test(raw)) return false;
    } else if (opt.type === 'choice') {
      if (opt.choices.includes(raw)) return raw;
    } else if (opt.type === 'range' && raw !== '') {
      const n = Number(raw);
      if (Number.isInteger(n) && n >= opt.min && n <= opt.max) return n;
    }
    return undefined;
  }

  /**
   * Reads the simple YAML that Archipelago players share. `skipped` lists known
   * options with a value that can't be imported, such as weighted choices.
   */
  function parseSimpleYaml(text, schema) {
    const byKey = new Map(schema.options.map(o => [o.key, o]));
    const parsed = { name: null, description: null, foundGame: false, values: {}, unknown: [], skipped: [] };
    let inGameBlock = false;
    let optionIndent = null;

    for (const line of text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').split('\n')) {
      const match = line.match(/^(\s*)("[^"]*"|'[^']*'|[^\s#:][^:]*):(?:\s+(.*))?$/);
      if (!match) continue;
      const indent = match[1].length;
      const key = parseScalar(match[2]);
      const value = parseScalar(match[3] ?? '');

      if (indent === 0) {
        inGameBlock = key === schema.game;
        parsed.foundGame ||= inGameBlock;
        optionIndent = null;
        if (key === 'name' && value) parsed.name = value;
        else if (key === 'description' && value) parsed.description = value;
        continue;
      }
      if (!inGameBlock) continue;
      optionIndent ??= indent;
      if (indent > optionIndent) continue; // Weights below an option.

      const opt = byKey.get(key);
      if (!opt) {
        parsed.unknown.push(key);
        continue;
      }
      const read = readOption(opt, value);
      if (read === undefined) parsed.skipped.push(key);
      else parsed.values[key] = read;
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
