'use strict';

const $ = (id) => document.getElementById(id);
const state = { vms: [], currentRun: null, comparison: [], history: [], taskFilter: '', vmFilter: '', loading: false };

function number(value, digits = 2) {
  if (value === null || value === undefined || value === '' || !Number.isFinite(Number(value))) return '—';
  return Number(value).toLocaleString(undefined, { maximumFractionDigits: digits });
}
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function api(path, options = {}) {
  const response = await fetch(path, { headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }, ...options });
  const type = response.headers.get('content-type') || '';
  const data = type.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) throw new Error(typeof data === 'object' ? (data.detail || response.statusText) : (data || response.statusText));
  return data;
}
function showToast(message, isError = false) {
  const toast = $('toast'); toast.textContent = message; toast.classList.remove('hidden', 'error'); if (isError) toast.classList.add('error');
  clearTimeout(showToast.timer); showToast.timer = setTimeout(() => toast.classList.add('hidden'), 4200);
}
function setStatus(message, kind = '') {
  const box = $('run-status'); box.textContent = message; box.classList.remove('hidden', 'error', 'success'); if (kind) box.classList.add(kind);
}
function payloadForRun() {
  const count = Number($('request-count').value);
  const seed = Number($('seed').value);
  const gaPopulation = Number($('ga-population').value);
  const gaGenerations = Number($('ga-generations').value);
  const timeLimit = Number($('milp-time-limit').value);
  if (!Number.isInteger(seed) || seed < 0 || seed > 2147483647) throw new Error('Seed must be an integer between 0 and 2,147,483,647.');
  if (gaPopulation < 4 || gaPopulation > 200) throw new Error('GA population must be between 4 and 200.');
  if (gaGenerations < 1 || gaGenerations > 500) throw new Error('GA generations must be between 1 and 500.');
  if (timeLimit <= 0 || timeLimit > 300) throw new Error('MILP time limit must be between 1 and 300 seconds.');
  return { algorithm: $('algorithm').value === 'compare' ? 'milp' : $('algorithm').value, request_count: count, seed, ga_population: gaPopulation, ga_generations: gaGenerations, milp_time_limit: timeLimit };
}
function setLoading(loading) {
  state.loading = loading;
  $('run-button').disabled = loading;
  $('run-button-label').textContent = loading ? 'Running simulation…' : 'Run experiment';
  $('run-button').querySelector('.button-symbol').classList.toggle('spin', loading);
  $('run-button').querySelector('.button-symbol').textContent = loading ? '↻' : '▶';
}
async function runExperiment() {
  if (state.loading) return;
  let payload;
  try { payload = payloadForRun(); } catch (error) { showToast(error.message, true); return; }
  setLoading(true);
  setStatus(`Generating the workload and running ${payload.request_count} task requests…`);
  try {
    if ($('algorithm').value === 'compare') {
      setStatus('Running MILP, Hungarian, and Genetic Algorithm on the same workload. This may take a little longer.');
      const response = await api('/api/v1/compare', { method: 'POST', body: JSON.stringify(payload) });
      state.comparison = response.runs;
      state.currentRun = response.runs.find(r => r.algorithm === 'milp') || response.runs[0];
      renderComparison(response.comparison);
      setStatus(`Comparison complete: all three schedulers processed ${response.task_count} tasks.`, 'success');
    } else {
      payload.algorithm = $('algorithm').value;
      state.currentRun = await api('/api/v1/assignments', { method: 'POST', body: JSON.stringify(payload) });
      state.comparison = [];
      renderComparison([]);
      setStatus(`${state.currentRun.algorithm.toUpperCase()} run completed and saved to local history.`, 'success');
    }
    renderRun(state.currentRun);
    await loadHistory();
    showToast('Experiment complete. Results were saved locally.');
  } catch (error) {
    setStatus(`Could not complete experiment: ${error.message}`, 'error');
    showToast(error.message, true);
  } finally { setLoading(false); }
}
function renderRun(run) {
  if (!run) return;
  const m = run.metrics || {};
  $('stat-tasks').textContent = number(m.completed_task_count ?? run.task_count, 0);
  $('stat-tasks-caption').textContent = `${number(run.vm_count, 0)} VM profiles · ${run.algorithm.toUpperCase()}`;
  $('stat-makespan').textContent = number(m.makespan_seconds, 2);
  $('stat-wait').textContent = number(m.average_wait_seconds, 2);
  $('stat-cpu').textContent = number(m.peak_aggregate_cpu_utilization_pct ?? m.aggregate_cpu_utilization_pct, 1);
  $('stat-solver').textContent = number(run.solver_time_seconds, 3);
  $('assignment-count').textContent = number(run.assignments.length, 0);
  $('assignments-subtitle').textContent = `${run.algorithm.toUpperCase()} · run ${run.run_id} · seed ${run.seed}`;
  $('assignment-footer').textContent = `Showing ${number(run.assignments.length, 0)} assignments`;
  $('export-button').disabled = false;
  renderAssignments(run.assignments);
  renderVMs(run.vm_summary || []);
  drawTimeline(run.timeline || []);
  $('timeline-subtitle').textContent = `${run.algorithm.toUpperCase()} · seed ${run.seed} · synthetic execution timeline`;
  $('timeline-range').textContent = `${number(run.timeline?.[0]?.time_seconds, 1)} — ${number(run.metrics.makespan_seconds, 1)} sec`;
  if (!state.comparison.length) {
    renderComparison([{ algorithm: run.algorithm, solver_time_seconds: run.solver_time_seconds,
      objective_score: run.metrics.total_objective_cost, makespan_seconds: run.metrics.makespan_seconds,
      average_wait_seconds: run.metrics.average_wait_seconds, solver_metadata: run.solver_metadata }]);
  }
}
function renderComparison(rows) {
  const el = $('algorithm-results');
  if (!rows || !rows.length) {
    el.innerHTML = '<div class="algo-placeholder">Comparison results appear after a benchmark.</div>';
    $('comparison-subtitle').textContent = 'Run “Compare all three” to benchmark.'; return;
  }
  const pretty = { milp: ['M','milp','MILP','Mathematical assignment formulation'], hungarian: ['H','hungarian','Hungarian','Minimum-cost assignment'], ga: ['G','ga','Genetic Algorithm','Evolutionary approximate search'] };
  const sorted = [...rows].sort((a,b) => Number(a.objective_score ?? a.metrics?.total_objective_cost ?? Infinity) - Number(b.objective_score ?? b.metrics?.total_objective_cost ?? Infinity));
  el.innerHTML = sorted.map((r, i) => {
    const p = pretty[r.algorithm] || ['?','milp',r.algorithm,'Optimization method'];
    const score = r.objective_score ?? r.metrics?.total_objective_cost;
    const solver = r.solver_time_seconds;
    const meta = r.solver_metadata || {};
    const proven = meta.optimality_proven === true;
    const quality = r.algorithm === 'hungarian' ? 'assignment-matrix optimum' : (proven ? 'optimality proven' : (r.algorithm === 'ga' ? 'approximate search' : 'feasible result; check status'));
    const bestLabel = rows.length > 1 && i === 0 ? ' · lowest score' : '';
    return `<div class="algo-row"><div class="algo-mark ${p[1]}">${p[0]}</div><div><div class="algo-name">${p[2]}</div><div class="algo-desc">${p[3]} · ${quality}</div></div><div class="algo-score">${number(score,4)}<small>${number(solver,3)} s solver${bestLabel}</small></div></div>`;
  }).join('');
  $('comparison-subtitle').textContent = rows.length > 1 ? `${rows.length} methods · same workload and seed` : 'Latest run · single method';
}
function renderAssignments(rows) {
  const query = state.taskFilter.toLowerCase();
  const filtered = rows.filter(r => `${r.task_id} ${r.vm_id} ${r.vm_sku} ${r.workload_type}`.toLowerCase().includes(query));
  $('assignment-rows').innerHTML = filtered.length ? filtered.map(r => `<tr>
    <td><span class="task-code">${esc(r.task_id)}</span><div class="cell-sub">${esc(r.workload_type || 'general')} · P${esc(r.priority ?? 1)}</div></td>
    <td><span class="vm-code">${esc(r.vm_id)}</span><div class="cell-sub">${esc(r.vm_sku)}</div></td>
    <td>${esc(r.cpu_cores)} vCPU <div class="cell-sub">${number(r.memory_gib,2)} GiB RAM</div></td>
    <td>${number(r.runtime_seconds ?? r.estimated_runtime_seconds,2)} s</td>
    <td>${number(r.started_at_seconds,2)} s</td><td>${number(r.finished_at_seconds,2)} s</td><td>${number(r.wait_seconds,2)} s</td>
    <td><span class="status-pill ${esc(r.status || 'completed')}">${esc(r.status || 'assigned')}</span></td></tr>`).join('') : '<tr><td colspan="8" class="empty-table">No tasks match that search.</td></tr>';
  $('assignment-footer').textContent = `Showing ${filtered.length} of ${rows.length} assignments`;
}
function renderVMs(rows) {
  const query = state.vmFilter.toLowerCase();
  const filtered = rows.filter(r => `${r.vm_id} ${r.sku}`.toLowerCase().includes(query));
  $('vm-rows').innerHTML = filtered.map(vm => {
    const cpu = Number(vm.peak_cpu_utilization_pct || 0), mem = Number(vm.peak_memory_utilization_pct || 0);
    const assigned = Number(vm.assigned_task_count || 0);
    return `<tr><td><span class="task-code">${esc(vm.vm_id)}</span></td><td><span class="cell-main">${esc(vm.sku)}</span></td><td>${number(vm.vcpus,0)}</td><td>${number(vm.ram_gib,1)} GiB</td><td>${assigned}</td>
      <td><span class="mini-bar"><i style="width:${Math.max(0,Math.min(100,cpu))}%"></i></span><span class="util-text">${number(cpu,1)}%</span></td>
      <td><span class="mini-bar memory"><i style="width:${Math.max(0,Math.min(100,mem))}%"></i></span><span class="util-text">${number(mem,1)}%</span></td>
      <td><span class="status-pill ${assigned ? '' : 'idle'}">${assigned ? 'assigned' : 'idle'}</span></td></tr>`;
  }).join('') || '<tr><td colspan="8" class="empty-table">No VM profiles match that search.</td></tr>';
  $('vm-count').textContent = state.vms.length;
  $('vm-footer').textContent = `Showing ${filtered.length} of ${state.vms.length} VM profiles`;
}
function drawTimeline(points) {
  const canvas = $('timeline-chart'), empty = $('chart-empty');
  if (!points.length) { empty.classList.remove('hidden'); return; }
  empty.classList.add('hidden');
  const rect = canvas.getBoundingClientRect(); if (!rect.width || !rect.height) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * dpr); canvas.height = Math.floor(rect.height * dpr);
  const ctx = canvas.getContext('2d'); ctx.scale(dpr,dpr);
  const w = rect.width, h = rect.height, pad = {l:28,r:8,t:10,b:18};
  const cw = w-pad.l-pad.r, ch = h-pad.t-pad.b;
  ctx.clearRect(0,0,w,h); ctx.font = '9px system-ui';
  ctx.strokeStyle = '#edf0f6'; ctx.lineWidth = 1;
  for (let i=0;i<=4;i++) { const y=pad.t + ch*i/4; ctx.beginPath(); ctx.moveTo(pad.l,y); ctx.lineTo(w-pad.r,y); ctx.stroke(); ctx.fillStyle='#a0aabd'; ctx.fillText(`${100-i*25}%`,0,y+3); }
  const maxT = Math.max(1, Number(points[points.length-1].time_seconds) || 1);
  function line(key, color) {
    ctx.beginPath(); ctx.lineWidth=2; ctx.strokeStyle=color;
    points.forEach((p,i)=>{const x=pad.l+Number(p.time_seconds)/maxT*cw; const v=Math.max(0,Math.min(100,Number(p[key])||0)); const y=pad.t+ch-(v/100)*ch; if(!i)ctx.moveTo(x,y);else ctx.lineTo(x,y);}); ctx.stroke();
  }
  line('cpu_utilization_pct','#4e75f6'); line('memory_utilization_pct','#14b88d');
  ctx.fillStyle='#9da8bb'; ctx.textAlign='left'; ctx.fillText('0s',pad.l,h-2); ctx.textAlign='right'; ctx.fillText(`${number(maxT,1)}s`,w-pad.r,h-2); ctx.textAlign='left';
}
async function loadVms() {
  const result = await api('/api/v1/vms'); state.vms = result.vms;
  $('vm-count').textContent = result.vm_count;
  $('vm-footer').textContent = `${result.vm_count} profiles · ${result.profiles_with_actual_hourly_price} with actual hourly price configured`;
  renderVMs(state.currentRun?.vm_summary || state.vms.map(v=>({...v,sku:v.sku,assigned_task_count:0,peak_cpu_utilization_pct:0,peak_memory_utilization_pct:0})));
}
async function loadHistory() {
  const result = await api('/api/v1/assignments?limit=10'); state.history = result.runs;
  $('history-rows').innerHTML = state.history.length ? state.history.map(r=>`<tr><td><span class="task-code">${esc(r.run_id)}</span></td><td>${esc(new Date(r.created_at).toLocaleString())}</td><td><span class="cell-main">${esc(r.algorithm.toUpperCase())}</span></td><td>${number(r.task_count,0)}</td><td>${number(r.makespan_seconds,2)} s</td><td>${number(r.objective_score,4)}</td><td><button class="history-action" data-load-run="${esc(r.run_id)}">Open</button></td></tr>`).join('') : '<tr><td colspan="7" class="empty-table">No saved runs yet. Run an experiment to begin.</td></tr>';
}
async function init() {
  $('today-label').textContent = new Date().toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'});
  $('toggle-advanced').addEventListener('click',()=>{ $('advanced-row').classList.toggle('hidden'); });
  $('run-button').addEventListener('click',runExperiment);
  $('refresh-history').addEventListener('click',()=>loadHistory().catch(e=>showToast(e.message,true)));
  $('assignment-search').addEventListener('input',(event)=>{state.taskFilter=event.target.value; if(state.currentRun)renderAssignments(state.currentRun.assignments);});
  $('vm-search').addEventListener('input',(event)=>{state.vmFilter=event.target.value; renderVMs(state.currentRun?.vm_summary || state.vms.map(v=>({...v,assigned_task_count:0,peak_cpu_utilization_pct:0,peak_memory_utilization_pct:0})));});
  $('export-button').addEventListener('click',async()=>{if(!state.currentRun)return; try { const csv=await api(`/api/v1/assignments/${state.currentRun.run_id}/report.csv`); const blob=new Blob([csv],{type:'text/csv;charset=utf-8'}); const url=URL.createObjectURL(blob); const a=document.createElement('a'); a.href=url; a.download=`vm-schedule-${state.currentRun.run_id}.csv`; a.click(); URL.revokeObjectURL(url); } catch(e){showToast(e.message,true);} });
  $('history-rows').addEventListener('click',async(e)=>{const button=e.target.closest('[data-load-run]');if(!button)return;try{const run=await api(`/api/v1/assignments/${button.dataset.loadRun}`);state.currentRun=run;state.comparison=[];renderRun(run);document.querySelector('#assignments').scrollIntoView({behavior:'smooth'});}catch(err){showToast(err.message,true);}});
  window.addEventListener('resize',()=>{if(state.currentRun)drawTimeline(state.currentRun.timeline||[]);});
  try {
    await api('/api/v1/health'); $('api-dot').style.background='#19c59a'; $('api-status').textContent='Local API connected';
    await loadVms(); await loadHistory();
  } catch (error) { $('api-dot').style.background='#d75f5f'; $('api-status').textContent='API connection failed'; showToast(`API unavailable: ${error.message}. Start the project with python server.py.`,true); }
}
document.addEventListener('DOMContentLoaded',init);
