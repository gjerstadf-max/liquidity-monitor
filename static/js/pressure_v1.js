/* Shadow panel: no changes to /api/snapshot or production classifications. */
(() => {
  'use strict';
  const root = document.getElementById('pressure-v1-shadow');
  if (!root) return;
  const el = id => document.getElementById(id);
  const orderedFactors = [
    'Funding Conditions', 'System Liquidity', 'Repo Market Pressure',
    'Treasury Intermediation', 'Treasury Market Activity',
    'Commercial Paper', 'Bank Funding', 'Global Dollar Funding'
  ];
  const fmt = value => Number.isFinite(value) ? value.toFixed(2) : '—';
  const pct = value => Number.isFinite(value) ? (value * 100).toFixed(0) + '%' : '—';

  function addCell(row, content, className) {
    const td = document.createElement('td');
    if (className) td.className = className;
    td.textContent = content;
    row.append(td);
    return td;
  }

  function showFactors(c) {
    const body = el('pressure-v1-factor-rows');
    body.replaceChildren();
    const scores = c.factor_scores || {};
    const weights = c.factor_weights || {};
    const contributions = c.factor_contributions || {};
    const sources = c.factor_source_dates || {};
    const obsDates = c.factor_observation_dates || {};
    orderedFactors.forEach(name => {
      const tr = document.createElement('tr');
      const numericScore = scores[name] == null ? NaN : Number(scores[name]);
      const numericWeight = weights[name] == null ? NaN : Number(weights[name]);
      const numericContribution = contributions[name] == null ? NaN : Number(contributions[name]);
      addCell(tr, name);
      addCell(tr, pct(numericWeight));
      addCell(tr, fmt(numericScore));
      addCell(tr, fmt(numericContribution));
      const srcCell = addCell(tr, '');
      srcCell.className = 'pressure-v1-sources';
      const dated = sources[name] || {};
      const entries = Object.entries(dated);
      if (entries.length) {
        entries.forEach(([key, day], idx) => {
          if (idx) srcCell.append(document.createTextNode(' · '));
          srcCell.append(document.createTextNode(`${key}: ${day}`));
        });
      } else {
        srcCell.textContent = obsDates[name] || '—';
      }
      body.append(tr);
    });
  }

  function showAlerts(alerts) {
    const target = el('pressure-v1-alerts');
    target.replaceChildren();
    if (!Array.isArray(alerts) || alerts.length === 0) {
      target.hidden = true;
      return;
    }
    for (const a of alerts) {
      const p = document.createElement('p');
      const strong = document.createElement('strong');
      strong.textContent = a.title || 'Diagnostic';
      p.append(strong);
      if (a.detail) p.append(document.createTextNode(' — ' + a.detail));
      target.append(p);
    }
    target.hidden = false;
  }

  function show(c, generated) {
    const complete = c.complete === true && Number.isFinite(Number(c.score));
    const label = complete ? c.classification : 'Unavailable';
    const score = complete ? Number(c.score) : NaN;
    el('pressure-v1-score').textContent = fmt(score);
    const badge = el('pressure-v1-classification');
    badge.textContent = label;
    badge.dataset.classification = label;
    const marker = el('pressure-v1-marker');
    if (complete) {
      marker.style.left = Math.max(0, Math.min(100, score)) + '%';
      marker.hidden = false;
    } else {
      marker.hidden = true;
    }
    const coverage = Number(c.coverage);
    const stamp = generated ? ` · Generated ${generated.replace('T', ' ').slice(0, 16)} UTC` : '';
    const missing = Array.isArray(c.missing_factors) && c.missing_factors.length
      ? ` · Missing: ${c.missing_factors.join(', ')}` : '';
    el('pressure-v1-status').textContent = complete
      ? `Coverage ${pct(coverage)} · All eight factors available${stamp}`
      : `Score unavailable · Coverage ${pct(coverage)}${missing}${stamp}`;
    showFactors(c);
    showAlerts(complete ? c.alerts : []);
  }

  async function load() {
    try {
      const response = await fetch('/api/pressure/v1', {
        method: 'GET',
        headers: { Accept: 'application/json' },
        cache: 'no-store'
      });
      if (!response.ok) throw new Error(`API returned HTTP ${response.status}`);
      const data = await response.json();
      if (data.mode !== 'shadow' || !data.calibration) throw new Error('Unexpected API response');
      show(data.calibration, data.generated_at);
    } catch (error) {
      el('pressure-v1-classification').textContent = 'Unavailable';
      el('pressure-v1-score').textContent = '—';
      el('pressure-v1-status').textContent = `Shadow calculation could not load: ${error.message}. Existing dashboard is unaffected.`;
      el('pressure-v1-marker').hidden = true;
    }
  }
  load();
})();
