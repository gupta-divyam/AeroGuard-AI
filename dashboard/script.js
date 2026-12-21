const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const ns = 'http://www.w3.org/2000/svg';
let latest = null;
let selected = '';
let busy = false;
let polling = false;
let knownIds = '';
let knownAirborne = '';
const planeNodes = new Map();

function clockText(seconds) {
  const n = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(n / 3600)).padStart(2, '0')}:${String(Math.floor(n % 3600 / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`;
}

function shortTime(seconds) {
  if (seconds === null || seconds === undefined) return '—';
  const n = Math.ceil(Math.max(0, seconds));
  return `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`;
}

function setField(id, value) {
  const el = $('#' + id);
  if (el && document.activeElement !== el) el.value = value;
}

function planeNode(id) {
  const g = document.createElementNS(ns, 'g');
  g.setAttribute('class', 'plane-group');
  g.setAttribute('role', 'button');
  g.setAttribute('tabindex', '0');
  g.dataset.id = id;
  const icon = document.createElementNS(ns, 'g');
  icon.setAttribute('class', 'plane-icon');
  const body = document.createElementNS(ns, 'path');
  body.setAttribute('class', 'plane-body');
  body.setAttribute('d', 'M 25 0 L 10 -4 L 2 -5 L -7 -17 L -13 -17 L -8 -4 L -20 -3 L -25 -7 L -29 -7 L -26 0 L -29 7 L -25 7 L -20 3 L -8 4 L -13 17 L -7 17 L 2 5 L 10 4 Z');
  const windowShape = document.createElementNS(ns, 'path');
  windowShape.setAttribute('class', 'plane-window');
  windowShape.setAttribute('d', 'M 19 0 L 11 -2 L 11 2 Z');
  icon.append(body, windowShape);
  const label = document.createElementNS(ns, 'text');
  label.setAttribute('class', 'plane-label');
  label.setAttribute('x', '0');
  label.setAttribute('y', '-23');
  label.setAttribute('text-anchor', 'middle');
  const dot = document.createElementNS(ns, 'circle');
  dot.setAttribute('class', 'condition-dot');
  dot.setAttribute('cx', '-30');
  dot.setAttribute('cy', '-27');
  dot.setAttribute('r', '4');
  g.append(icon, label, dot);
  g.addEventListener('click', () => selectAircraft(g.dataset.id));
  g.addEventListener('keydown', e => { if (e.key === 'Enter') selectAircraft(g.dataset.id); });
  return g;
}

function selectAircraft(id) {
  selected = id;
  $('#aircraft-select').value = id;
  if (latest) renderAircraftInfo(latest);
}

function renderPlanes(planes) {
  const seen = new Set();
  for (const p of planes) {
    seen.add(p.id);
    let node = planeNodes.get(p.id);
    if (!node) {
      node = planeNode(p.id);
      planeNodes.set(p.id, node);
      $('#planes').append(node);
    }
    node.setAttribute('transform', `translate(${p.x.toFixed(2)} ${p.y.toFixed(2)})`);
    node.querySelector('.plane-icon').setAttribute('transform', `rotate(${p.angle.toFixed(2)})`);
    node.querySelector('.plane-body').style.fill = p.color;
    node.querySelector('.condition-dot').setAttribute('fill', p.color);
    node.querySelector('.plane-label').textContent = `${p.id} · ${p.condition.replace(' Aircraft', '').replace(' Emergency', '')}`;
    node.classList.toggle('selected-plane', selected === p.id);
    node.setAttribute('aria-label', `${p.id}, ${p.condition}, fuel ${p.fuel.toFixed(1)}%, ${p.state.replace('_', ' ')}`);
  }
  for (const [id, node] of planeNodes) {
    if (!seen.has(id)) {
      node.remove();
      planeNodes.delete(id);
    }
  }
}

function renderSignals(signals) {
  for (const side of ['left', 'right']) {
    const root = $(`#signal-${side}`);
    root.querySelector('.red').classList.toggle('on', signals[side] === 'red');
    root.querySelector('.green').classList.toggle('on', signals[side] === 'green');
  }
}

function renderLog(events) {
  const log = $('#activity-log');
  const key = JSON.stringify(events);
  if (log.dataset.last === key) return;
  log.dataset.last = key;
  log.replaceChildren();
  for (const e of [...events].reverse()) {
    const row = document.createElement('div');
    row.className = `log-item ${e.level}`;
    const t = document.createElement('span');
    t.className = 'log-time';
    t.textContent = clockText(e.time);
    const msg = document.createElement('span');
    msg.className = 'log-message';
    msg.textContent = e.message;
    row.append(t, msg);
    log.append(row);
  }
}

function renderAircraftInfo(s) {
  const ids = s.aircraft.map(a => a.id).join(',');
  if (ids !== knownIds) {
    knownIds = ids;
    const select = $('#aircraft-select');
    select.replaceChildren(new Option('Select aircraft', ''));
    for (const p of s.aircraft) select.add(new Option(`${p.id} · ${p.condition}`, p.id));
  }
  for (const p of s.aircraft) {
    const option = [...$('#aircraft-select').options].find(o => o.value === p.id);
    if (option) option.textContent = `${p.id} · ${p.condition}`;
  }
  if (selected && !s.aircraft.some(a => a.id === selected)) selected = '';
  $('#aircraft-select').value = selected;
  const p = s.aircraft.find(a => a.id === selected);
  const info = $('#aircraft-info');
  info.replaceChildren();
  if (!p) {
    info.textContent = 'Select an aircraft to inspect or control it.';
  } else {
    const details = [
      ['ID', p.id], ['Condition', p.condition], ['Fuel', `${p.fuel.toFixed(1)}%`],
      ['Severity', String(p.severity)], ['Status', p.state.replace('_', ' ')],
      ['Airborne wait', shortTime(p.waiting_seconds / s.speed) + ' real'],
      ['Approach ETA', p.approach_eta_seconds === undefined ? '—' : shortTime(p.approach_eta_seconds / s.speed) + ' real'],
      ['Landing wait est.', p.estimated_landing_wait_seconds === undefined ? '—' : shortTime(p.estimated_landing_wait_seconds / s.speed) + ' real'],
      ['Turnaround', p.remaining === undefined ? '—' : `${Math.ceil(p.remaining / 60)} sim min`],
    ];
    for (const [label, value] of details) {
      const cell = document.createElement('div');
      const small = document.createElement('small');
      small.textContent = label;
      const strong = document.createElement('strong');
      strong.textContent = value;
      cell.append(small, strong);
      info.append(cell);
    }
    setField('change-fuel', p.fuel.toFixed(1));
    setField('change-condition', p.condition);
  }
  const actions = s.permitted_actions;
  const has = action => actions.some(a => a.action === action && a.id === selected);
  $('#authorise-land').disabled = !p || !has('LAND') || s.paused;
  $('#authorise-depart').disabled = !p || !has('DEPART') || s.paused;
  $('#continue-hold').disabled = !p || !has('HOLD') || s.paused;
  $('#divert-aircraft').disabled = !p || !has('DIVERT') || s.paused;
  $('#wait-action').disabled = s.paused;
  $('#ask-ai').disabled = !s.ai_status.includes('Connected');
  const lanes = actions.filter(a => a.action === 'LAND' && a.id === selected).map(a => a.lane);
  const laneSelect = $('#landing-lane');
  if (!lanes.includes(Number(laneSelect.value))) laneSelect.value = String(lanes[0] || 1);
  $$('.plane-group').forEach(node => node.classList.toggle('selected-plane', node.dataset.id === selected));
  renderAirborneList(s);
}

function renderAirborneList(s) {
  const airborne = s.aircraft.filter(p => ['waiting', 'approach', 'landing', 'diverting'].includes(p.state));
  const key = airborne.map(p => p.id).join(',');
  const root = $('#aircraft-list');
  if (key !== knownAirborne) {
    knownAirborne = key;
    root.replaceChildren();
    if (airborne.length) {
      const head = document.createElement('div');
      head.className = 'air-row air-head';
      for (const title of ['ID', 'Condition', 'Fuel', 'Wait · sim min', 'Approach · sim min', 'Landing wait · sim min', 'Status']) {
        const cell = document.createElement('span');
        cell.textContent = title;
        head.append(cell);
      }
      root.append(head);
      for (const p of airborne) {
        const row = document.createElement('div');
        row.className = 'air-row';
        row.dataset.id = p.id;
        row.setAttribute('role', 'button');
        row.setAttribute('tabindex', '0');
        for (let i = 0; i < 7; i++) row.append(document.createElement('span'));
        row.addEventListener('click', () => selectAircraft(p.id));
        row.addEventListener('keydown', e => { if (e.key === 'Enter') selectAircraft(p.id); });
        root.append(row);
      }
    }
  }
  for (const p of airborne) {
    const row = [...root.querySelectorAll('.air-row[data-id]')].find(e => e.dataset.id === p.id);
    if (!row) continue;
    const values = [p.id, p.condition, `${p.fuel.toFixed(1)}%`, Math.ceil(p.waiting_seconds / 60), p.approach_eta_seconds === undefined ? '—' : Math.ceil(p.approach_eta_seconds / 60), p.estimated_landing_wait_seconds === undefined ? '—' : Math.ceil(p.estimated_landing_wait_seconds / 60), p.state.replace('_', ' ')];
    [...row.children].forEach((cell, i) => cell.textContent = values[i]);
    row.classList.toggle('chosen', p.id === selected);
  }
}

function renderWeather(s) {
  const airport = $('#airport');
  airport.dataset.weather = s.weather;
  airport.dataset.time = s.day_night;
  $('#weather-status').textContent = s.weather;
  $('#weather-countdown').textContent = s.weather === 'Clear' ? '—' : s.keep_weather ? 'Kept active' : shortTime(s.weather_remaining_real);
  setField('weather-select', s.weather);
  setField('weather-duration', s.weather_duration_real_100x);
  setField('day-night', s.day_night);
  $('#keep-weather').checked = s.keep_weather;
}

function renderPriority(s) {
  const root = $('#priority-list');
  root.replaceChildren();
  if (!s.priority_queue.length) {
    root.textContent = 'No aircraft holding.';
    return;
  }
  s.priority_queue.forEach((p, i) => {
    const row = document.createElement('div');
    row.className = 'overview-row';
    const label = document.createElement('span');
    label.textContent = `${i + 1}. ${p.id} · ${p.condition}`;
    const value = document.createElement('b');
    value.textContent = `${p.fuel.toFixed(1)}%`;
    row.append(label, value);
    root.append(row);
  });
}

function renderCongestion(c) {
  const root = $('#congestion-info');
  root.replaceChildren();
  for (const [label, value] of [['Current airspace', c.current_occupancy], ['Predicted occupancy', c.predicted_occupancy], ['Expected incoming', c.expected_incoming], ['Open terminal lanes', c.available_lanes], ['Risk', c.risk], ['Recommended action', c.recommended_action]]) {
    const row = document.createElement('div');
    row.className = 'overview-row';
    const left = document.createElement('span');
    left.textContent = label;
    const right = document.createElement('b');
    right.textContent = value;
    row.append(left, right);
    root.append(row);
  }
}

function renderDecision(s) {
  const root = $('#ai-decision');
  const advice = s.advice;
  if (advice?.status === 'Ready') {
    root.textContent = `${advice.choice.action} ${advice.choice.id || ''}. ${advice.reason || ''} Congestion: ${advice.congestion || 'not stated'}`;
    $('#advice-actions').classList.remove('hidden');
  } else {
    root.textContent = advice ? advice.status : s.last_decision ? `${s.last_decision.action} ${s.last_decision.id || ''} · ${s.last_decision.source}${s.last_decision.reason ? ' · ' + s.last_decision.reason : ''}${s.last_decision.congestion ? ' · congestion ' + s.last_decision.congestion : ''}` : 'No decision yet.';
    $('#advice-actions').classList.add('hidden');
  }
}

function renderStats(m) {
  const root = $('#performance-stats');
  root.replaceChildren();
  const names = {total_generated:'Generated',successful_landings:'Landings',successful_departures:'Departures',diverted_aircraft:'Diversions',rejected_arrivals:'Rejected arrivals',average_waiting_seconds:'Avg wait (sim s)',maximum_waiting_seconds:'Max wait (sim s)',average_emergency_handling_seconds:'Emergency handling (sim s)',emergency_landings:'Emergency landings',emergency_diversions:'Emergency diversions',emergency_failures:'Emergency failures',failed_scenarios:'Failed scenarios',average_fuel_at_landing:'Avg landing fuel %',runway_utilization:'Runway utilisation',terminal_utilization:'Terminal utilisation',throughput_per_sim_hour:'Throughput / sim hour',operational_efficiency:'Completion ratio',ai_requests:'AI requests',invalid_ai_decisions:'Invalid AI decisions',python_fallback_decisions:'Python fallbacks',average_api_response_seconds:'API response (real s)',user_decisions:'User decisions',rejected_user_decisions:'Rejected user decisions',ai_advice_accepted:'AI advice accepted',ai_advice_rejected:'AI advice rejected',recommended_order_deviations:'Order deviations'};
  for (const [key, label] of Object.entries(names)) {
    const row = document.createElement('div');
    row.className = 'overview-row';
    const l = document.createElement('span');
    l.textContent = label;
    const v = document.createElement('b');
    v.textContent = typeof m[key] === 'number' ? Number(m[key].toFixed(2)).toString() : '—';
    row.append(l, v);
    root.append(row);
  }
}

function renderRuns(runs) {
  const root = $('#comparison-runs');
  root.replaceChildren();
  if (!runs.length) {
    root.textContent = 'No completed runs yet.';
    return;
  }
  for (const run of runs) {
    const row = document.createElement('div');
    row.className = 'comparison-row';
    row.textContent = `${run.mode}${run.ai_assisted_human ? ' with AI advice' : ''} · seed ${run.seed} · ${run.successful_landings} landings · ${run.successful_departures} departures · ${run.diverted_aircraft} diversions · ${run.emergency_landings}/${run.emergency_diversions}/${run.emergency_failures} emergency land/divert/fail · avg wait ${run.average_waiting_seconds.toFixed(1)} sim s · throughput ${run.throughput_per_sim_hour.toFixed(2)}/sim h · completion ${(run.operational_efficiency * 100).toFixed(1)}% · rejected user decisions ${run.rejected_user_decisions}`;
    root.append(row);
  }
}

function render(s) {
  latest = s;
  $('#sim-clock').textContent = `Simulated time ${clockText(s.sim_time)}`;
  $('#count-total').innerHTML = `${s.total} <em>/ ${s.max_total}</em>`;
  $('#count-airborne').innerHTML = `${s.airborne} <em>/ ${s.max_airborne}</em>`;
  $('#count-parked').innerHTML = `${s.parked} <em>/ 2</em>`;
  $('#next-arrival').textContent = s.next_arrival === null ? 'OFF' : shortTime(s.next_arrival);
  $('#runway-status').textContent = s.runway_status;
  $('#runway-badge').textContent = `Runway ${s.runway_status.toLowerCase()}`;
  $('#terminal-status').textContent = s.terminal_full ? 'Full' : `${2 - Object.values(s.lanes).filter(Boolean).length} lane(s) open`;
  $('#schedule-status').textContent = s.mode;
  $('#ai-overview').textContent = s.ai_status;
  $('#ai-status').textContent = `AI: ${s.ai_status}`;
  $('#path-status').textContent = s.active ? 'Occupied' : 'Clear';
  $('#add-plane').disabled = !s.can_add || s.paused;
  $('#scenario-add').disabled = !s.can_add;
  $('#depart-plane').disabled = !s.can_depart;
  $('#pause').textContent = s.paused ? 'Resume' : 'Pause';
  $('#manual-panel').classList.toggle('hidden', s.mode !== 'Manual ATC');
  setField('mode-select', s.mode);
  setField('scenario-mode', s.mode);
  setField('scenario-speed', s.speed);
  setField('traffic', s.traffic);
  setField('custom-interval', s.custom_interval_real_100x);
  setField('emergency-probability', s.emergency_probability);
  setField('experiment-seed', s.seed);
  setField('experiment-duration', s.experiment_duration_minutes);
  $('#random-delays').checked = s.delay_on;
  $('#random-emergencies').checked = s.emergency_on;
  $('#auto-generation').checked = s.generation_on;
  for (const lane of [1, 2]) {
    const p = s.aircraft.find(a => a.id === s.lanes[lane]);
    $('#lane-' + lane).textContent = !p ? 'Vacant' : p.state === 'parked' ? `${p.id} · ${p.remaining <= 0 ? 'Ready to depart' : `${Math.ceil(p.remaining / 60)} sim min remaining`}` : `${p.id} · ${p.state.replace('_', ' ')}`;
  }
  $$('#speed-controls button').forEach(b => b.classList.toggle('selected', Number(b.dataset.speed) === s.speed));
  $$('#automation-controls button').forEach(b => b.classList.toggle('selected', (b.dataset.enabled === 'true') === s.generation_on));
  renderPlanes(s.aircraft);
  renderAircraftInfo(s);
  renderWeather(s);
  renderSignals(s.signals);
  renderPriority(s);
  renderCongestion(s.congestion);
  renderDecision(s);
  renderStats(s.metrics);
  renderRuns(s.runs);
  const emergency = [...s.events].reverse().find(e => e.kind === 'emergency' && s.sim_time - e.time < 800);
  $('#emergency-banner').classList.toggle('hidden', !emergency);
  $('#emergency-banner').textContent = emergency ? emergency.message : '';
  renderLog(s.events);
}

async function poll() {
  if (polling || busy) return;
  polling = true;
  try {
    const r = await fetch('/api/state', {cache:'no-store'});
    if (r.ok) render(await r.json());
  } catch (_) {
    $('#ai-status').textContent = 'Local server unavailable';
  } finally {
    polling = false;
  }
}

async function action(url, body = {}) {
  if (busy) return null;
  busy = true;
  try {
    const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const data = await r.json();
    if (data.state) render(data.state);
    const message = data.ok ? '' : data.error || 'Operation rejected.';
    $('#action-error').textContent = message;
    $('#scenario-message').textContent = message;
    return data;
  } catch (_) {
    $('#action-error').textContent = 'Local server unavailable.';
    return null;
  } finally {
    busy = false;
  }
}

function modify(name, value, id = selected) {
  return action('/api/modify', {action:name, value, id});
}

$$('.nav').forEach(button => button.addEventListener('click', () => {
  $$('.nav').forEach(b => b.classList.toggle('active', b === button));
  $$('.page').forEach(p => p.classList.toggle('active', p.id === button.dataset.page));
}));
$$('#speed-controls button').forEach(b => b.addEventListener('click', () => modify('speed', Number(b.dataset.speed))));
$$('#automation-controls button').forEach(b => b.addEventListener('click', () => modify('generation', b.dataset.enabled === 'true')));
$('#mode-select').addEventListener('change', e => modify('mode', e.target.value));
$('#scenario-mode').addEventListener('change', e => modify('mode', e.target.value));
$('#scenario-speed').addEventListener('change', e => modify('speed', Number(e.target.value)));
$('#scenario-add').addEventListener('click', () => action('/api/add', {condition:$('#scenario-condition').value}));
$('#add-plane').addEventListener('click', () => action('/api/add', {condition:$('#add-condition').value}));
$('#depart-plane').addEventListener('click', () => action('/api/depart'));
$('#pause').addEventListener('click', () => action('/api/pause', {paused:!latest?.paused}));
$('#reset').addEventListener('click', () => { if (confirm('Reset this simulation? The current run will be saved for comparison.')) action('/api/reset', {confirmed:true}); });
$('#aircraft-select').addEventListener('change', e => selectAircraft(e.target.value));
$('#authorise-land').addEventListener('click', () => action('/api/manual', {action:'LAND', id:selected, lane:Number($('#landing-lane').value)}));
$('#authorise-depart').addEventListener('click', () => action('/api/manual', {action:'DEPART', id:selected}));
$('#continue-hold').addEventListener('click', () => action('/api/manual', {action:'HOLD', id:selected}));
$('#divert-aircraft').addEventListener('click', () => action('/api/manual', {action:'DIVERT', id:selected, reason:$('#diversion-reason').value || 'user directed'}));
$('#wait-action').addEventListener('click', () => action('/api/manual', {action:'WAIT'}));
$('#ask-ai').addEventListener('click', () => action('/api/advice', {id:selected || null}));
$('#accept-advice').addEventListener('click', () => action('/api/advice/accept'));
$('#reject-advice').addEventListener('click', () => action('/api/advice/reject'));
$('#apply-condition').addEventListener('click', () => modify('condition', $('#change-condition').value));
$('#apply-fuel').addEventListener('click', () => modify('fuel', Number($('#change-fuel').value)));
$('#apply-delay').addEventListener('click', () => modify('delay', Number($('#add-delay').value)));
$('#apply-turnaround').addEventListener('click', () => modify('turnaround', Number($('#turnaround').value)));
$$('.emergency-trigger').forEach(b => b.addEventListener('click', () => modify('condition', b.dataset.condition)));
$('#traffic').addEventListener('change', e => modify('traffic', e.target.value));
$('#apply-interval').addEventListener('click', () => modify('interval', Number($('#custom-interval').value)));
$('#random-emergencies').addEventListener('change', e => modify('emergencies', e.target.checked));
$('#random-delays').addEventListener('change', e => modify('delays', e.target.checked));
$('#auto-generation').addEventListener('change', e => modify('generation', e.target.checked));
$('#apply-probability').addEventListener('click', () => modify('emergency_probability', Number($('#emergency-probability').value)));
$('#weather-select').addEventListener('change', e => modify('weather', e.target.value));
$('#restore-weather').addEventListener('click', () => modify('weather', 'Clear'));
$('#apply-weather-duration').addEventListener('click', () => modify('weather_duration', Number($('#weather-duration').value)));
$('#keep-weather').addEventListener('change', e => modify('keep_weather', e.target.checked));
$('#day-night').addEventListener('change', e => modify('day_night', e.target.value));
$('#apply-seed').addEventListener('click', () => modify('seed', Number($('#experiment-seed').value)));
$('#apply-duration').addEventListener('click', () => modify('experiment_duration', Number($('#experiment-duration').value)));
$('#replay-button').addEventListener('click', async () => {
  const file = $('#replay-file').files[0];
  if (!file) { $('#replay-message').textContent = 'Choose an exported JSON file.'; return; }
  if (!confirm('Replay this scenario? The current run will be saved and reset.')) return;
  try {
    const scenario = JSON.parse(await file.text());
    const result = await action('/api/replay', {scenario, mode:$('#replay-mode').value, confirmed:true});
    $('#replay-message').textContent = result?.ok ? 'Scenario replay started.' : result?.error || 'Replay failed.';
  } catch (_) {
    $('#replay-message').textContent = 'Invalid JSON file.';
  }
});

function applyTheme(value) {
  const light = value === 'light' || value === 'system' && matchMedia('(prefers-color-scheme: light)').matches;
  document.body.dataset.theme = light ? 'light' : 'dark';
  $$('input[name=theme]').forEach(input => input.checked = input.value === value);
}
const savedTheme = localStorage.getItem('aeroguard-theme') || 'dark';
applyTheme(['dark', 'light', 'system'].includes(savedTheme) ? savedTheme : 'dark');
$$('input[name=theme]').forEach(input => input.addEventListener('change', () => {
  localStorage.setItem('aeroguard-theme', input.value);
  applyTheme(input.value);
}));
matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => {
  if (localStorage.getItem('aeroguard-theme') === 'system') applyTheme('system');
});

const weatherLayer = $('#weather-layer');
for (let i = 0; i < 34; i++) {
  const line = document.createElementNS(ns, 'line');
  const x = (i * 173) % 1000;
  const y = (i * 97) % 540;
  line.setAttribute('x1', x);
  line.setAttribute('y1', y);
  line.setAttribute('x2', x - 17);
  line.setAttribute('y2', y + 32);
  line.setAttribute('class', 'weather-rain');
  weatherLayer.append(line);
}
const fog = document.createElementNS(ns, 'rect');
fog.setAttribute('x', '0');
fog.setAttribute('y', '0');
fog.setAttribute('width', '1000');
fog.setAttribute('height', '540');
fog.setAttribute('class', 'weather-fog');
weatherLayer.append(fog);
fetch('/research/paper', {method:'HEAD'}).then(r => {
  if (r.ok) {
    $('#paper-link').classList.remove('hidden');
  }
}).catch(() => {});
poll();
setInterval(poll, 160);
