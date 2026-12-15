/* Experimental v2-only dashboard display; never changes v1 or snapshot. */
(() => {
  'use strict';
  const root = document.getElementById('pressure-v2-shadow');
  if (!root) return;
  const get = id => document.getElementById(id);
  const num = value => value === null || value === undefined ? NaN : Number(value);
  const fmt = value => Number.isFinite(num(value)) ? num(value).toFixed(2) : '—';
  const usd = value => Number.isFinite(num(value)) ? `$${num(value).toFixed(1)}B` : '—';
  const factorNames = [
    'Funding Conditions', 'System Liquidity', 'Repo Market Pressure',
    'Treasury Intermediation', 'Treasury Market Activity',
    'Commercial Paper', 'Bank Funding', 'Global Dollar Funding'
  ];
  function cell(row, value) {
    const td = document.createElement('td');
    td.textContent = value;
    row.append(td);
  }
  function factors(c) {
    const table = get('pressure-v2-factors');
    table.replaceChildren();
    for (const name of factorNames) {
      const tr = document.createElement('tr');
      cell(tr, name);
      cell(tr, Number.isFinite(num(c.factor_weights?.[name])) ?
        `${(100 * num(c.factor_weights[name])).toFixed(0)}%` : '—');
      cell(tr, fmt(c.factor_scores?.[name]));
      cell(tr, fmt(c.factor_contributions?.[name]));
      const dates = c.factor_source_dates?.[name] || {};
      cell(tr, Object.entries(dates).map(([k, v]) => `${k}: ${v}`).join(' · ') || '—');
      table.append(tr);
    }
  }
  function alerts(items) {
    const container = get('pressure-v2-alerts');
    container.replaceChildren();
    if (!Array.isArray(items) || !items.length) {
      container.hidden = true;
      return;
    }
    for (const item of items) {
      const p = document.createElement('p');
      const bold = document.createElement('strong');
      bold.textContent = item.title || 'Diagnostic';
      p.append(bold);
      if (item.detail) p.append(document.createTextNode(` — ${item.detail}`));
      container.append(p);
    }
    container.hidden = false;
  }
  async function load() {
    try {
      const response = await fetch('/api/pressure/v2', {
        headers: {Accept: 'application/json'}, cache: 'no-store'
      });
      if (!response.ok) throw Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (data.mode !== 'shadow' || !data.calibration || !data.treasury_cash_flow) {
        throw Error('Unrecognized v2 response');
      }
      const c = data.calibration;
      const complete = c.complete === true && Number.isFinite(num(c.score));
      const label = complete ? c.classification : 'Unavailable';
      get('pressure-v2-badge').textContent = label;
      get('pressure-v2-badge').dataset.status = label;
      get('pressure-v2-score').textContent = complete ? fmt(c.score) : '—';
      get('pressure-v2-coverage').textContent = Number.isFinite(num(c.coverage)) ?
        `${Math.round(num(c.coverage) * 100)}%` : '—';
      const delta = num(data.comparison?.v2_minus_v1);
      get('pressure-v2-delta').textContent = Number.isFinite(delta) ?
        `${delta >= 0 ? '+' : ''}${delta.toFixed(2)} points` : '—';
      get('pressure-v2-status').textContent = complete ?
        'Model D uses the same seven other factor scores and weights as v1. Shadow only.' :
        `Unavailable: missing ${Array.isArray(c.missing_factors) ? c.missing_factors.join(', ') : 'factor data'}. No classification published.`;
      factors(c);
      alerts(complete ? c.alerts : []);

      const cash = data.treasury_cash_flow;
      get('pressure-v2-joint4').textContent = usd(cash.joint_4w_billions);
      get('pressure-v2-joint13').textContent = usd(cash.joint_13w_billions);
      get('pressure-v2-cash-status').textContent = cash.available === true ?
        (cash.cash_flow_flag === true ? 'Treasury cash-flow co-movement flagged — not an automatic score escalation.' :
          'No Treasury cash-flow co-movement flag at the provisional thresholds.') :
        (cash.interpretation || 'Weekly-average TGA observations unavailable.');
      const src = cash.source_dates || {};
      get('pressure-v2-cash-dates').textContent = src.current ?
        `Observation week: ${src.current} · Based on weekly-average WRESBAL and WTREGEN balances.` : '';
    } catch (err) {
      get('pressure-v2-badge').textContent = 'Unavailable';
      get('pressure-v2-score').textContent = '—';
      get('pressure-v2-status').textContent = `v2 request failed: ${err.message}. Existing dashboard unaffected.`;
    }
  }
  load();
})();
