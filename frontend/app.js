'use strict';

const $ = id => document.getElementById(id);
const names = { milp: 'MILP', hungarian: 'Hungarian', ga: 'Genetic Algorithm' };
const priorities = { 1: 'Lowest', 2: 'Low', 3: 'Medium', 4: 'High', 5: 'Highest' };
const state = {
  vms: [], currentRun: null, comparison: [], history: [], taskFilter: '', vmFilter: '',
  requests: [], requestFilter: '', priorityFilter: 'all', requestSeed: null,
  requestRunId: null, previewKey: null, busy: null,
};

function number(value, digits = 2) {
  if (value === null || value === undefined || value === '' || !Number.isFinite(Number(value))) return '—';
  return Number(value).toLocaleString(undefined, { maximumFractionDigits: digits });
}
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
async function api(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
  const type = response.headers.get('content-type') || '';
  const data = type.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(Array.isArray(detail) ? detail.map(e => e.msg).join('; ') : (detail || response.statusText || 'Request failed.'));
  }
  return data;
}
function showToast(message, isError = false) {
  const toast = $('toast');
  toast.textContent = message;
  toast.classList.remove('hidden');
  toast.classList.toggle('error', isError);
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.add('hidden'), 4200);
}
function setStatus(message, kind = '') {
  const box = $('run-status');
  box.textContent = message;
  box.classList.remove('hidden', 'error', 'success');
  if (kind) box.classList.add(kind);
}
function workloadSettings() {
  const requests = Number($('request-count').value), seed = Number($('seed').value);
  if ($('seed').value.trim() === '' || !Number.isInteger(seed) || seed < 0 || seed > 2147483647) {
    throw new Error('Enter a whole-number seed from 0 to 2,147,483,647.');
  }
  if (!Number.isInteger(requests) || requests < 1 || requests > 500) throw new Error('Choose 1 to 500 requests.');
  return { requests, seed };
}
function payloadForRun() {
  const { requests, seed } = workloadSettings();
  const gaPopulation = Number($('ga-population').value), gaGenerations = Number($('ga-generations').value);
  const timeLimit = Number($('milp-time-limit').value);
  if (!Number.isInteger(gaPopulation) || gaPopulation < 4 || gaPopulation > 200) throw new Error('GA population must be a whole number from 4 to 200.');
  if (!Number.isInteger(gaGenerations) || gaGenerations < 1 || gaGenerations > 500) throw new Error('GA generations must be a whole number from 1 to 500.');
  if (!Number.isFinite(timeLimit) || timeLimit <= 0 || timeLimit > 300) throw new Error('MILP time limit must be greater than 0 and at most 300 seconds.');
  const payload = { algorithm: $('algorithm').value === 'compare' ? 'milp' : $('algorithm').value,
    request_count: requests, seed, ga_population: gaPopulation, ga_generations: gaGenerations, milp_time_limit: timeLimit };
  // Submit the exact previewed inputs when the preview matches the controls.
  if (state.previewKey === `${requests}:${seed}`) payload.tasks = state.requests;
  return payload;
}
function setBusy(mode) {
  state.busy = mode;
  document.querySelectorAll('#run input, #run select, #run button').forEach(el => { el.disabled = Boolean(mode); });
  $('run-button-label').textContent = mode === 'run' ? 'Running experiment…' : 'Run experiment';
  $('preview-button').textContent = mode === 'preview' ? 'Loading requests…' : 'Preview requests';
  $('run').setAttribute('aria-busy', String(Boolean(mode)));
}

async function previewRequests(scroll = false) {
  if (state.busy) return;
  let settings;
  try { settings = workloadSettings(); } catch (error) { showToast(error.message, true); return; }
  setBusy('preview');
  try {
    const response = await api('/api/v1/workloads/generate', { method: 'POST', body: JSON.stringify(settings) });
    state.previewKey = `${settings.requests}:${settings.seed}`;
    setRequestData(response.tasks, settings.seed, null);
    if (scroll) $('requests').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) {
    $('request-context').textContent = `Preview unavailable: ${error.message}`;
    showToast(error.message, true);
  } finally { setBusy(null); }
}
function setRequestData(rows, seed, runId, legacy = false) {
  state.requests = rows;
  state.requestSeed = seed;
  state.requestRunId = runId;
  if (runId) state.previewKey = null;
  $('request-total').textContent = number(rows.length, 0);
  $('request-source').textContent = runId ? 'Selected run' : 'Workload preview';
  $('request-context').textContent = runId
    ? `Run ${runId} · seed ${seed}${legacy ? ' · Baseline runtimes were not stored in this older run.' : ' · Original scheduling inputs.'}`
    : `Seed ${seed} · ${number(rows.length, 0)} generated requests, ready to schedule.`;
  $('request-cpu').textContent = number(rows.reduce((sum, r) => sum + r.cpu_cores, 0), 0);
  $('request-memory').textContent = number(rows.reduce((sum, r) => sum + r.memory_gib, 0), 1);
  const baselines = rows.map(r => r.baseline_runtime_seconds).filter(v => v != null && Number.isFinite(v));
  $('request-runtime').textContent = baselines.length ? `${number(Math.min(...baselines), 1)}–${number(Math.max(...baselines), 1)}` : 'Not stored';
  $('request-priority').textContent = number(rows.filter(r => r.priority >= 4).length, 0);
  const types = new Map();
  rows.forEach(r => types.set(r.workload_type, (types.get(r.workload_type) || 0) + 1));
  $('workload-mix').innerHTML = [...types].sort((a, b) => b[1] - a[1]).map(([type, count]) => `<span class="workload-tag">${esc(type)} ${count}</span>`).join('');
  $('download-requests').disabled = !rows.length;
  renderRequests();
}
function renderRequests() {
  const query = state.requestFilter.toLowerCase().trim();
  const filtered = state.requests.map((row, index) => ({ row, index })).filter(({ row }) =>
    `${row.task_id} ${row.workload_type}`.toLowerCase().includes(query)
    && (state.priorityFilter === 'all' || row.priority === Number(state.priorityFilter)));
  $('request-rows').innerHTML = filtered.map(({ row: r, index }) => {
    const fit = state.vms.filter(vm => vm.vcpus >= r.cpu_cores && vm.ram_gib >= r.memory_gib).length;
    const assigned = state.requestRunId === state.currentRun?.run_id
      ? state.currentRun.assignments.find(a => a.task_id === r.task_id) : null;
    const baseline = r.baseline_runtime_seconds == null ? 'Its original baseline runtime is unavailable.'
      : `Its baseline runtime is ${number(r.baseline_runtime_seconds)} seconds on the model's reference 2-vCPU machine.`;
    const route = assigned ? `Assigned to ${esc(assigned.vm_id)} (${esc(assigned.vm_sku)}). Starts at ${number(assigned.started_at_seconds)} s and finishes at ${number(assigned.finished_at_seconds)} s.`
      : `${number(fit, 0)} of ${number(state.vms.length, 0)} VM profiles can fit this request individually.`;
    return `<tr class="request-row"><td><span class="task-code">${esc(r.task_id)}</span></td><td>${esc(r.workload_type)}</td><td>${number(r.cpu_cores, 0)}</td><td>${number(r.memory_gib)}</td><td>${number(r.baseline_runtime_seconds)}</td><td><span class="priority-pill ${r.priority >= 4 ? 'high' : ''}">P${esc(r.priority)} · ${esc(priorities[r.priority] || 'Unknown')}</span></td><td><button class="detail-button" data-request-detail="${index}" aria-expanded="false" aria-controls="request-detail-${index}" aria-label="Details for ${esc(r.task_id)}">Details</button></td></tr>
      <tr id="request-detail-${index}" class="request-detail hidden"><td colspan="7"><p><strong>${esc(r.task_id)}</strong> is a ${esc(r.workload_type)} request requiring <strong>${number(r.cpu_cores, 0)} CPU cores</strong> and <strong>${number(r.memory_gib)} GiB RAM</strong>, with priority ${esc(r.priority)} (${esc(priorities[r.priority] || 'unknown')}). ${baseline}</p><p>${route}</p></td></tr>`;
  }).join('') || '<tr><td colspan="7" class="empty-table">No requests match these filters.</td></tr>';
  $('request-footer').textContent = `Showing ${number(filtered.length, 0)} of ${number(state.requests.length, 0)} requests`;
}
async function runExperiment() {
  if (state.busy) return;
  let payload;
  try { payload = payloadForRun(); } catch (error) { showToast(error.message, true); return; }
  const compare = $('algorithm').value === 'compare';
  setBusy('run');
  setStatus(compare ? 'Comparing all three algorithms on the same requests…' : `Scheduling ${payload.request_count} requests…`);
  try {
    if (compare) {
      const response = await api('/api/v1/compare', { method: 'POST', body: JSON.stringify(payload) });
      state.comparison = response.runs;
      state.currentRun = response.runs.find(r => r.algorithm === 'milp') || response.runs[0];
    } else {
      state.currentRun = await api('/api/v1/assignments', { method: 'POST', body: JSON.stringify(payload) });
      state.comparison = [];
    }
    renderRun(state.currentRun);
    setStatus(compare ? 'Comparison saved. Select an algorithm below to inspect its results.' : 'Experiment complete. Results saved to history.', 'success');
    // A history refresh failure must not make a successful experiment look failed.
    try { await loadHistory(); } catch { showToast('Results saved. History could not refresh.', true); }
  } catch (error) { setStatus(error.message, 'error'); showToast(error.message, true); }
  finally { setBusy(null); }
}
function renderRun(run) {
  const m = run.metrics;
  $('stat-tasks').textContent = number(m.completed_task_count ?? run.task_count, 0);
  $('stat-tasks-caption').textContent = `${number(run.vm_count, 0)} VMs · ${names[run.algorithm]}`;
  $('stat-makespan').textContent = number(m.makespan_seconds, 2);
  $('stat-wait').textContent = number(m.average_wait_seconds, 2);
  $('stat-cpu').textContent = number(m.peak_aggregate_cpu_utilization_pct ?? m.aggregate_cpu_utilization_pct, 1);
  $('stat-solver').textContent = number(run.solver_time_seconds, 3);
  $('results-context').textContent = `${names[run.algorithm]} · ${number(run.task_count, 0)} requests · seed ${run.seed}`;
  $('assignment-count').textContent = number(run.assignments.length, 0);
  $('assignments-subtitle').textContent = `${names[run.algorithm]} · run ${run.run_id}`;
  $('export-button').disabled = false;
  renderAssignments(run.assignments);
  renderVMs(run.vm_summary || []);
  renderDistribution(run.vm_summary || []);
  $('distribution-subtitle').textContent = `${names[run.algorithm]} · how many requests each VM received, and which VM types took them.`;
  drawTimeline(run.timeline || []);
  $('timeline-subtitle').textContent = `${names[run.algorithm]} · CPU and memory usage`;
  $('timeline-range').textContent = `0–${number(m.makespan_seconds, 1)} s`;
  // Earlier saved runs lack original baselines: show known fields without inventing inputs.
  const rows = run.requests || run.assignments.map(r => ({ task_id: r.task_id, cpu_cores: r.cpu_cores,
    memory_gib: r.memory_gib, priority: r.priority, workload_type: r.workload_type, baseline_runtime_seconds: null }));
  setRequestData(rows, run.seed, run.run_id, !run.requests);
  renderComparison();
}
function renderComparison() {
  const rows = state.comparison.length ? state.comparison : (state.currentRun ? [state.currentRun] : []);
  if (!rows.length) return;
  const sorted = [...rows].sort((a, b) => a.metrics.total_objective_cost - b.metrics.total_objective_cost);
  $('algorithm-results').innerHTML = sorted.map(r => {
    const quality = r.algorithm === 'hungarian' ? 'Exact assignment' : r.algorithm === 'ga' ? 'Approximate search'
      : r.solver_metadata?.optimality_proven ? 'Optimality proven' : 'Feasible result';
    const selected = state.currentRun?.run_id === r.run_id;
    return `<button class="algo-row ${selected ? 'selected' : ''}" data-select-algorithm="${esc(r.algorithm)}" aria-pressed="${selected}"><span><span class="algo-name">${esc(names[r.algorithm])}</span><span class="algo-desc" style="display:block">${quality} · ${number(r.metrics.makespan_seconds)} s makespan</span></span><span class="algo-score">${number(r.metrics.total_objective_cost, 4)}<small>${number(r.solver_time_seconds, 3)} s solver</small></span></button>`;
  }).join('');
  $('comparison-subtitle').textContent = rows.length > 1 ? 'Same requests and seed. Select a method to inspect.' : 'Selected experiment';
}
function renderAssignments(rows) {
  const query = state.taskFilter.toLowerCase();
  const filtered = rows.filter(r => `${r.task_id} ${r.vm_id} ${r.vm_sku} ${r.workload_type}`.toLowerCase().includes(query));
  $('assignment-rows').innerHTML = filtered.map(r => `<tr>
    <td><span class="task-code">${esc(r.task_id)}</span><div class="cell-sub">${esc(r.workload_type || 'general')} · P${esc(r.priority ?? 1)}</div></td>
    <td><span class="vm-code">${esc(r.vm_id)}</span><div class="cell-sub">${esc(r.vm_sku)}</div></td>
    <td>${number(r.cpu_cores, 0)} vCPU<div class="cell-sub">${number(r.memory_gib)} GiB</div></td>
    <td>${number(r.runtime_seconds ?? r.estimated_runtime_seconds)} s</td><td>${number(r.started_at_seconds)} s</td><td>${number(r.finished_at_seconds)} s</td><td>${number(r.wait_seconds)} s</td>
    <td><span class="status-pill">${esc(r.status || 'assigned')}</span></td></tr>`).join('') || '<tr><td colspan="8" class="empty-table">No assignments match this search.</td></tr>';
  $('assignment-footer').textContent = `Showing ${number(filtered.length, 0)} of ${number(rows.length, 0)} assignments`;
}
function renderVMs(rows) {
  const query = state.vmFilter.toLowerCase();
  const filtered = rows.filter(r => `${r.vm_id} ${r.sku}`.toLowerCase().includes(query));
  $('vm-rows').innerHTML = filtered.map(vm => {
    const cpu = Number(vm.peak_cpu_utilization_pct || 0), mem = Number(vm.peak_memory_utilization_pct || 0);
    const assigned = Number(vm.assigned_task_count || 0);
    return `<tr><td><span class="task-code">${esc(vm.vm_id)}</span></td><td><span class="cell-main">${esc(vm.sku)}</span></td><td>${number(vm.vcpus, 0)}</td><td>${number(vm.ram_gib, 1)} GiB</td><td>${assigned}</td>
      <td><span class="mini-bar"><i style="width:${Math.max(0, Math.min(100, cpu))}%"></i></span><span class="util-text">${number(cpu, 1)}%</span></td>
      <td><span class="mini-bar memory"><i style="width:${Math.max(0, Math.min(100, mem))}%"></i></span><span class="util-text">${number(mem, 1)}%</span></td>
      <td><span class="status-pill ${assigned ? '' : 'idle'}">${assigned ? 'assigned' : 'idle'}</span></td></tr>`;
  }).join('') || '<tr><td colspan="8" class="empty-table">No VM profiles match this search.</td></tr>';
  $('vm-count').textContent = state.vms.length;
  $('vm-footer').textContent = `Showing ${number(filtered.length, 0)} of ${number(state.vms.length, 0)} VM profiles`;
}
function drawTimeline(points) {
  const canvas = $('timeline-chart');
  $('chart-empty').classList.toggle('hidden', Boolean(points.length));
  if (!points.length) return;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * dpr); canvas.height = Math.floor(rect.height * dpr);
  const ctx = canvas.getContext('2d'); ctx.scale(dpr, dpr);
  const w = rect.width, h = rect.height, pad = { l: 34, r: 8, t: 12, b: 22 };
  const cw = w - pad.l - pad.r, ch = h - pad.t - pad.b;
  ctx.clearRect(0, 0, w, h); ctx.font = '10px system-ui'; ctx.strokeStyle = '#edf0f6';
  for (let i = 0; i <= 4; i++) {
    const y = pad.t + ch * i / 4;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
    ctx.fillStyle = '#8490a4'; ctx.fillText(`${100 - i * 25}%`, 0, y + 3);
  }
  const maxT = Math.max(1, Number(points[points.length - 1].time_seconds) || 1);
  function line(key, color) {
    const xy = points.map(p => [pad.l + Number(p.time_seconds) / maxT * cw,
      pad.t + ch - Math.max(0, Math.min(100, Number(p[key]) || 0)) / 100 * ch]);
    const fill = ctx.createLinearGradient(0, pad.t, 0, pad.t + ch);
    fill.addColorStop(0, color + '2e'); fill.addColorStop(1, color + '00');
    ctx.beginPath(); xy.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.lineTo(xy[xy.length - 1][0], pad.t + ch); ctx.lineTo(xy[0][0], pad.t + ch); ctx.closePath();
    ctx.fillStyle = fill; ctx.fill();
    ctx.beginPath(); ctx.lineWidth = 2; ctx.lineJoin = 'round'; ctx.strokeStyle = color;
    xy.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.stroke();
  }
  line('cpu_utilization_pct', '#4e75f6'); line('memory_utilization_pct', '#14b88d');
  ctx.fillStyle = '#8490a4'; ctx.fillText('0s', pad.l, h - 3);
  ctx.textAlign = 'right'; ctx.fillText(`${number(maxT, 1)}s`, w - pad.r, h - 3);
}
// VM types (inventory "series") in fixed inventory order; colour follows the type, never its rank.
const SERIES = [
  ['Dsv5', 'Intel general purpose'], ['Dv5', 'Intel, standard storage'], ['Dplsv5', 'Arm, lower memory'],
  ['Dpsv5', 'Arm, higher memory'], ['Dldsv5', 'Intel, local disk'], ['Dasv5', 'AMD general purpose'],
  ['Bsv2', 'Burstable'], ['ECasv6', 'Confidential, memory-optimised'],
];
const SERIES_COLORS = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948'];
const OTHER_COLOR = '#9aa3b2';
function seriesInfo(series) {
  const i = SERIES.findIndex(([name]) => name === series);
  return i < 0 ? { name: series || 'Other', desc: 'Unclassified', color: OTHER_COLOR, order: 99 }
    : { name: SERIES[i][0], desc: SERIES[i][1], color: SERIES_COLORS[i], order: i };
}
function vmSeries(row) {
  return row.series || state.vms.find(v => v.vm_id === row.vm_id)?.series || null;
}
function renderDistribution(rows) {
  const total = rows.reduce((sum, r) => sum + Number(r.assigned_task_count || 0), 0);
  const used = rows.filter(r => r.assigned_task_count > 0);
  $('distribution-used').textContent = `${used.length} of ${rows.length} VMs used`;
  if (!total) {
    $('series-share').innerHTML = ''; $('series-total').textContent = '—';
    $('series-list').innerHTML = '<li class="dist-empty">Run an experiment to see which VM types were used.</li>';
    $('vm-bars').innerHTML = '<div class="dist-empty">Run an experiment to see requests per VM.</div>';
    $('vm-bars-footer').textContent = '—';
    return;
  }
  const groups = new Map();
  rows.forEach(r => {
    const info = seriesInfo(vmSeries(r));
    const g = groups.get(info.name) || { ...info, requests: 0, vmsUsed: 0, vmsTotal: 0 };
    g.requests += Number(r.assigned_task_count || 0); g.vmsTotal += 1; if (r.assigned_task_count > 0) g.vmsUsed += 1;
    groups.set(info.name, g);
  });
  const ordered = [...groups.values()].sort((a, b) => a.order - b.order);
  const pct = n => `${number(100 * n / total, 1)}%`;
  const tip = g => `<b>${esc(g.name)}</b> · ${esc(g.desc)}<br>${number(g.requests, 0)} requests (${pct(g.requests)})<br>${g.vmsUsed} of ${g.vmsTotal} VMs used`;
  $('series-total').textContent = `${number(total, 0)} requests`;
  $('series-share').innerHTML = ordered.filter(g => g.requests).map(g =>
    `<span style="flex-grow:${g.requests};background:${g.color}" data-tip="${esc(tip(g))}"></span>`).join('');
  $('series-share').setAttribute('aria-label', 'Share of requests by VM type: '
    + ordered.filter(g => g.requests).map(g => `${g.name} ${pct(g.requests)}`).join(', '));
  $('series-list').innerHTML = [...ordered].sort((a, b) => b.requests - a.requests || a.order - b.order).map(g => `
    <li class="series-row ${g.requests ? '' : 'muted'}" tabindex="0" data-tip="${esc(tip(g))}">
      <i class="swatch" style="background:${g.color}"></i>
      <span class="series-name"><b>${esc(g.name)}</b><small>${esc(g.desc)}</small></span>
      <span class="series-vms">${g.vmsUsed}/${g.vmsTotal} VMs</span>
      <span class="series-count"><b>${number(g.requests, 0)}</b><small>${pct(g.requests)}</small></span>
    </li>`).join('');
  const showIdle = $('show-idle').checked;
  const bars = (showIdle ? [...rows] : used).sort((a, b) => b.assigned_task_count - a.assigned_task_count || a.vm_id.localeCompare(b.vm_id));
  const max = Math.max(1, ...bars.map(r => r.assigned_task_count));
  $('vm-bars').innerHTML = bars.map(r => {
    const info = seriesInfo(vmSeries(r)), n = Number(r.assigned_task_count || 0);
    const t = `<b>${esc(r.vm_id)}</b> · ${esc(r.sku)}<br>${esc(info.name)} · ${esc(info.desc)}<br>${number(r.vcpus, 0)} vCPU · ${number(r.ram_gib, 1)} GiB<br>${number(n, 0)} requests (${pct(n)}) · peak CPU ${number(r.peak_cpu_utilization_pct, 1)}%`;
    return `<div class="vm-bar-row" role="listitem" tabindex="0" data-tip="${esc(t)}" aria-label="${esc(r.vm_id)} ${esc(r.sku)}: ${n} requests">
      <span class="vm-bar-label"><span class="vm-code">${esc(r.vm_id)}</span><small>${esc(r.sku.replace(/^Standard_/, ''))}</small></span>
      <span class="vm-bar-track"><i style="width:${n ? Math.max(1.5, 100 * n / max) : 0}%;background:${info.color}"></i></span>
      <span class="vm-bar-value">${number(n, 0)}</span></div>`;
  }).join('');
  $('vm-bars-footer').textContent = showIdle ? `All ${rows.length} VMs, most requests first`
    : `${used.length} VMs received requests · ${rows.length - used.length} idle hidden`;
}
function bindTooltip(root, tooltip) {
  const show = el => {
    tooltip.innerHTML = el.dataset.tip; tooltip.classList.remove('hidden');
    const box = root.getBoundingClientRect(), r = el.getBoundingClientRect();
    const left = Math.min(Math.max(8, r.left - box.left + r.width / 2 - tooltip.offsetWidth / 2), box.width - tooltip.offsetWidth - 8);
    const above = r.top - box.top - tooltip.offsetHeight - 8;
    tooltip.style.left = `${left}px`; tooltip.style.top = `${above > 0 ? above : r.bottom - box.top + 8}px`;
  };
  const hide = () => tooltip.classList.add('hidden');
  root.addEventListener('mouseover', e => { const el = e.target.closest('[data-tip]'); if (el) show(el); else hide(); });
  root.addEventListener('mouseleave', hide);
  root.addEventListener('focusin', e => { const el = e.target.closest('[data-tip]'); if (el) show(el); });
  root.addEventListener('focusout', hide);
}
function inventoryRows() {
  return state.currentRun?.vm_summary || state.vms.map(v => ({ ...v, assigned_task_count: 0 }));
}
async function loadVms() {
  const result = await api('/api/v1/vms'); state.vms = result.vms; renderVMs(inventoryRows());
}
async function loadHistory() {
  const result = await api('/api/v1/assignments?limit=10'); state.history = result.runs;
  $('history-rows').innerHTML = state.history.map(r => `<tr><td><span class="task-code">${esc(r.run_id)}</span></td><td>${esc(new Date(r.created_at).toLocaleString())}</td><td>${esc(names[r.algorithm] || r.algorithm)}</td><td>${number(r.task_count, 0)}</td><td>${number(r.makespan_seconds)} s</td><td>${number(r.objective_score, 4)}</td><td><button class="history-action" data-load-run="${esc(r.run_id)}" aria-label="Open run ${esc(r.run_id)}">Open</button></td></tr>`).join('') || '<tr><td colspan="7" class="empty-table">No saved runs yet.</td></tr>';
}
function download(content, type, filename) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement('a'); a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function init() {
  $('today-label').textContent = new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  $('today-label').dateTime = new Date().toISOString().slice(0, 10);
  $('toggle-advanced').addEventListener('click', () => {
    const open = $('advanced-row').classList.toggle('hidden') === false;
    $('toggle-advanced').setAttribute('aria-expanded', String(open));
    $('toggle-advanced').textContent = open ? 'Hide advanced settings' : 'Advanced settings';
  });
  $('run-button').addEventListener('click', runExperiment);
  $('preview-button').addEventListener('click', () => previewRequests(true));
  ['seed', 'request-count'].forEach(id => $(id).addEventListener('input', () => {
    state.previewKey = null;
    $('request-context').textContent = 'Settings changed. Preview requests or run an experiment to load the new workload.';
  }));
  $('request-search').addEventListener('input', e => { state.requestFilter = e.target.value; renderRequests(); });
  $('request-priority-filter').addEventListener('change', e => { state.priorityFilter = e.target.value; renderRequests(); });
  $('request-rows').addEventListener('click', e => {
    const button = e.target.closest('[data-request-detail]');
    if (!button) return;
    const detail = $(`request-detail-${button.dataset.requestDetail}`);
    const open = detail.classList.toggle('hidden') === false;
    button.setAttribute('aria-expanded', String(open)); button.textContent = open ? 'Hide' : 'Details';
  });
  $('download-requests').addEventListener('click', () => download(JSON.stringify({ seed: state.requestSeed,
    run_id: state.requestRunId, tasks: state.requests }, null, 2), 'application/json', `vm-requests-${state.requestRunId || 'seed-' + state.requestSeed}.json`));
  $('assignment-search').addEventListener('input', e => { state.taskFilter = e.target.value; if (state.currentRun) renderAssignments(state.currentRun.assignments); });
  $('vm-search').addEventListener('input', e => { state.vmFilter = e.target.value; renderVMs(inventoryRows()); });
  $('show-idle').addEventListener('change', () => { if (state.currentRun) renderDistribution(state.currentRun.vm_summary || []); });
  bindTooltip($('distribution'), $('dist-tooltip'));
  $('refresh-history').addEventListener('click', () => loadHistory().catch(e => showToast(e.message, true)));
  $('export-button').addEventListener('click', async () => {
    if (!state.currentRun) return;
    const runId = state.currentRun.run_id;
    try { download(await api(`/api/v1/assignments/${runId}/report.csv`), 'text/csv;charset=utf-8', `vm-schedule-${runId}.csv`); }
    catch (error) { showToast(error.message, true); }
  });
  $('algorithm-results').addEventListener('click', e => {
    const button = e.target.closest('[data-select-algorithm]');
    if (!button || state.busy) return;
    const run = state.comparison.find(r => r.algorithm === button.dataset.selectAlgorithm);
    if (run) { state.currentRun = run; renderRun(run); }
  });
  $('history-rows').addEventListener('click', async e => {
    const button = e.target.closest('[data-load-run]');
    if (!button || state.busy) return;
    setBusy('history');
    try {
      const run = await api(`/api/v1/assignments/${button.dataset.loadRun}`);
      state.currentRun = run; state.comparison = []; renderRun(run);
      $('requests').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (error) { showToast(error.message, true); }
    finally { setBusy(null); }
  });
  const navItems = [...document.querySelectorAll('.nav-item')];
  navItems.forEach(link => link.addEventListener('click', () => navItems.forEach(item => item.classList.toggle('active', item === link))));
  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      const visible = entries.filter(e => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
      if (visible) navItems.forEach(link => link.classList.toggle('active', link.hash === '#' + visible.target.id));
    }, { rootMargin: '-5% 0px -65% 0px' });
    ['run', 'requests', 'results', 'distribution', 'assignments', 'inventory', 'history'].forEach(id => observer.observe($(id)));
  }
  window.addEventListener('resize', () => { if (state.currentRun) drawTimeline(state.currentRun.timeline || []); });
  try {
    await api('/api/v1/health'); $('api-dot').style.background = '#15ae87'; $('api-status').textContent = 'Connected';
    await loadVms();
    await Promise.all([loadHistory().catch(e => showToast(e.message, true)), previewRequests()]);
  } catch (error) {
    $('api-dot').style.background = '#d75f5f'; $('api-status').textContent = 'Disconnected';
    $('request-context').textContent = 'The server is unavailable. Reconnect to load requests.';
    showToast(`Could not connect: ${error.message}`, true);
  }
}
document.addEventListener('DOMContentLoaded', init);
