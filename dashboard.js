'use strict';

const el = id => document.getElementById(id);
const clock = stamp => stamp ? stamp.slice(11, 16) : '—';
const fmt = n => n == null ? '—' : Number(n).toLocaleString('ru-RU', {maximumFractionDigits: 2});
const precise = n => n == null ? '—' : Number(n).toLocaleString('ru-RU', {maximumFractionDigits: 4});
const states = {
  baseline: 'Сбор базового уровня', baseline_pending: 'Ожидание стабильного режима',
  outside_baseline_regime: 'Режим вне базового диапазона', transient: 'Переходный режим',
  low_load_or_stop: 'Малая нагрузка или останов', invalid_input: 'Некорректные данные'
};
let summary, csvUrl, rows = [], station, selection = 0, left = 0, right = 0, timer, focusTime;
const record = () => summary.cases['КС-' + station];

function unpack(csv) {
  const [header, ...lines] = csv.trim().split(/\r?\n/);
  const fields = header.replace(/^\uFEFF/, '').split(',');
  return lines.map(line => {
    const values = line.split(',');
    const row = Object.fromEntries(fields.map((field, i) => [field, values[i]]));
    row.timestamp = Date.parse(row.time.replace(' ', 'T') + 'Z');
    const numeric = fields.filter(key => key.endsWith('_ewma') ||
      key.endsWith('_mm_s') || ['N2_rpm', 'broad_score', 'fusion_score'].includes(key));
    for (const key of numeric) {
      const field = row[key]?.trim();
      const value = field ? Number(field) : NaN;
      row[key] = Number.isFinite(value) ? value : null;
    }
    for (const key of ['alarm', 'broad_alarm']) row[key] = row[key] === 'True';
    return row;
  });
}

function stop() {
  clearInterval(timer);
  timer = null;
  el('play').textContent = '▶ Повторить эпизод';
}

function renderMinute(i) {
  hoverIndex = undefined;
  el('tooltip').hidden = true;
  selection = Math.max(left, Math.min(right, i));
  const row = rows[selection];
  el('minute').value = selection;
  el('clock').textContent = clock(row.time);
  let status = 'Предупреждения нет';
  if (row.state !== 'evaluated') status = 'Нет оценки · ' + (states[row.state] || row.state);
  else if (row.alarm && row.broad_alarm) status = 'Сигнал по обоим правилам';
  else if (row.alarm) status = 'Комбинированное предупреждение';
  else if (row.broad_alarm) status = 'Сигнал по общей вибрации';
  el('status').textContent = status;
  el('status').dataset.tone = row.alarm || row.broad_alarm ? 'alarm' : 'neutral';
  el('harmonic').textContent = row.dominant_harmonic || '—';
  el('read-time').textContent = clock(row.time);
  el('broad-value').textContent = precise(row.broad_score);
  el('fusion-value').textContent = precise(row.fusion_score);
  for (const [id, key, unit] of [
    ['gas-value','VoGG_mm_s','мм/с'], ['turbine-value','V2_mm_s','мм/с'], ['speed-value','N2_rpm','об/мин']
  ]) {
    el(id).textContent = row[key] === null ? '—' : precise(row[key]) + ' ' + unit;
  }
  updateDetails(row);
  draw();
}

function setRange(event = focusTime) {
  stop();
  focusTime = event;
  const eventRow = rows.findIndex(row => row.time === event);
  const focus = eventRow < 0 ? rows.length - 1 : eventRow;
  const range = el('range').value;
  const center = moment(rows[focus]);
  const before = range === 'event' ? 45 : Number(range) / 2;
  const after = range === 'event' ? 30 : Number(range) / 2;
  left = focus;
  right = focus;
  while (left > 0 && moment(rows[left - 1]) >= center - before * minuteMs) left--;
  while (right + 1 < rows.length && moment(rows[right + 1]) <= center + after * minuteMs) right++;
  if (range === 'all') {
    left = 0;
    right = rows.length - 1;
  }
  Object.assign(el('minute'), {min: left, max: right});
  renderMinute(focus);
}

const channelNames = {
  p07_ewma:'V1', p08_ewma:'VoГГ', p15_ewma:'V2', p10_ewma:'Fтк4',
  p25_ewma:'Fc2', p28_ewma:'Fc3', p35_ewma:'Fc4', p14_ewma:'T638'
};
const series = [
  {key:'fusion_score', label:'Совместная оценка', axis:'score', color:'#0079BA'},
  {key:'broad_score', label:'Оценка общей вибрации', axis:'score', color:'#567500'},
  {key:'rise', label:'Макс. рост за 2 мин', axis:'score', color:'#800080'},
  {key:'V1_mm_s', label:'V1', axis:'vibration', color:'#00899d'},
  {key:'VoGG_mm_s', label:'VoГГ', axis:'vibration', color:'#ad5400'},
  {key:'V2_mm_s', label:'V2', axis:'vibration', color:'#b82c64'},
  {key:'N2_rpm', label:'Обороты N2', axis:'rpm', color:'#052F5B'}
];
const enabled = new Set(series.filter(item => item.key !== 'V1_mm_s').map(item => item.key));
const minuteMs = 60000;

function thresholds() {
  const p = summary.parameters, t = summary.thresholds;
  return [
    {key:'fusion_score', value:t.fusion_score, count:p.persistence, label:'Совместная оценка', dash:[7,4]},
    {key:'fusion_score', value:p.spike, count:p.spike_run, label:'Пик совместной оценки', dash:[2,4]},
    {key:'rise', value:p.jump_mad, count:p.jump, label:'Резкий рост за 2 мин', dash:[5,4]},
    {key:'broad_score', value:t.broad_score, count:p.persistence, label:'Общая вибрация', dash:[5,4]}
  ].filter(rule => rule.value != null);
}

function addRise(data) {
  const channels = Object.keys(data[0]).filter(key => key.endsWith('_ewma'));
  data.forEach((row, i) => {
    row.rise = null;
    if (row.state !== 'evaluated') return;
    const previous = data[i - 2];
    const sameBlock = previous && moment(row) - moment(previous) === 2 * minuteMs &&
      moment(row) - moment(data[i - 1]) === minuteMs;
    for (const key of channels) {
      const current = row[key], before = sameBlock ? previous[key] : null;
      const delta = current == null || before == null ? 0 : current - before;
      if (row.rise == null || delta > row.rise) {
        row.rise = delta;
        row.riseChannel = current != null && before != null ? (channelNames[key] || key) : '';
      }
    }
  });
}

function updateDetails(row) {
  el('rise-value').textContent = row.rise == null ? '—' :
    precise(row.rise) + (row.riseChannel ? ' · ' + row.riseChannel : '');
  const list = el('thresholds');
  list.replaceChildren();
  for (const rule of thresholds()) {
    if (!enabled.has(rule.key)) continue;
    const item = series.find(seriesItem => seriesItem.key === rule.key);
    let minutes = 0;
    for (let i = selection; i >= 0 && minutes < rule.count; i--) {
      const sample = rows[i];
      if (sample.state !== 'evaluated' || !(sample[rule.key] >= rule.value) ||
          (i < selection && moment(rows[i + 1]) - moment(sample) !== minuteMs)) break;
      minutes++;
    }
    const label = document.createElement('span');
    label.style.setProperty('--series', item.color);
    label.textContent = rule.label + ' ≥ ' + precise(rule.value) +
      ' · ' + minutes + '/' + rule.count + ' мин';
    if (minutes === rule.count) label.dataset.met = 'true';
    list.append(label);
  }
  list.hidden = !list.children.length;
}

function configureSeries() {
  for (const item of series) {
    const button = document.createElement('button');
    button.type = 'button';
    button.style.setProperty('--series', item.color);
    button.textContent = item.label;
    button.setAttribute('aria-pressed', String(enabled.has(item.key)));
    button.onclick = () => {
      if (enabled.has(item.key) && enabled.size === 1) return;
      if (enabled.has(item.key)) enabled.delete(item.key);
      else enabled.add(item.key);
      button.setAttribute('aria-pressed', String(enabled.has(item.key)));
      renderMinute(selection);
    };
    el('series').append(button);
  }
}

const moment = row => row.timestamp;
const axisLabels = {score:'Оценка / рост', vibration:'мм/с', rpm:'об/мин'};
let plotBounds, hoverIndex;

function scaleFor(values, top, bottom) {
  const low = Math.min(...values), high = Math.max(...values);
  const spread = high - low || Math.max(0.1, Math.abs(high) * 0.05);
  const step = spread / 5;
  const magnitude = 10 ** Math.floor(Math.log10(step));
  const tickStep = ([1, 2, 2.5, 5, 10].find(n => n * magnitude >= step)) * magnitude;
  const min = Math.floor((low - spread * 0.05) / tickStep) * tickStep;
  const max = Math.ceil((high + spread * 0.05) / tickStep) * tickStep;
  const ticks = Array.from({length:Math.round((max - min) / tickStep) + 1},
    (_, i) => min + i * tickStep);
  return {ticks, y:value => bottom - (value - min) / (max - min) * (bottom - top)};
}

function draw() {
  if (!rows.length || el('report').hidden) return;
  const canvas = el('chart'), ctx = canvas.getContext('2d');
  const w = canvas.clientWidth, h = canvas.clientHeight, ratio = window.devicePixelRatio || 1;
  if (!w || !h) return;
  canvas.width = Math.round(w * ratio);
  canvas.height = Math.round(h * ratio);
  ctx.scale(ratio, ratio);
  const visible = rows.slice(left, right + 1);
  const tracks = series.filter(item => enabled.has(item.key));
  const rules = thresholds().filter(rule => enabled.has(rule.key));
  const axisKeys = [...new Set(tracks.map(item => item.axis))];
  const start = 48, end = w - (axisKeys.length - 1) * 49 - 19, top = 27, bottom = h - 30;
  const from = moment(visible[0]), to = moment(visible.at(-1));
  const span = Math.max(minuteMs, to - from);
  plotBounds = {start, end, from, span};
  const x = t => start + (end - start) * (t - from) / span;
  const axes = Object.fromEntries(axisKeys.map(axis => {
    const items = tracks.filter(item => item.axis === axis);
    const values = items.flatMap(item => visible.map(row => row[item.key]).filter(value => value != null));
    values.push(...rules.filter(rule => items.some(item => item.key === rule.key)).map(rule => rule.value));
    return [axis, scaleFor(values.length ? values : [0, 1], top, bottom)];
  }));

  function line(x1, y1, x2, y2, color, dash = []) {
    ctx.strokeStyle = color;
    ctx.setLineDash(dash);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    ctx.setLineDash([]);
  }

  ctx.font = '11px system-ui';
  axisKeys.forEach((axis, i) => {
    const location = i ? end + (i - 1) * 49 : start;
    ctx.fillStyle = '#486176';
    ctx.textAlign = i ? 'left' : 'right';
    ctx.fillText(axisLabels[axis], i ? location + 5 : location + 16, 15);
    for (const tick of axes[axis].ticks) {
      const y = axes[axis].y(tick);
      if (!i) line(start, y, end, y, '#dce8f1');
      else line(location, y, location + 3, y, '#8fa8ba');
      ctx.fillText(precise(tick), location + (i ? 5 : -5), y + 3);
    }
    line(location, top, location, bottom, '#a9bdcc');
  });

  ctx.textAlign = 'center';
  const timeTicks = [1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 1440];
  const minStep = span / minuteMs / Math.max(2, Math.floor((end - start) / 58));
  const step = (timeTicks.find(value => value >= minStep) ?? Math.ceil(minStep)) * minuteMs;
  for (let t = Math.ceil(from / step) * step; t <= to; t += step) {
    line(x(t), top, x(t), bottom, '#e8eff5');
    ctx.fillText(new Date(t).toISOString().slice(11, 16), x(t), h - 10);
  }

  ctx.save();
  ctx.beginPath(); ctx.rect(start - 2, top - 4, end - start + 4, bottom - top + 8); ctx.clip();
  const halfMinute = (end - start) * minuteMs / span / 2;
  for (const row of visible) {
    if (!row.alarm) continue;
    ctx.fillStyle = '#ff990035';
    ctx.fillRect(x(moment(row)) - halfMinute, top, 2 * halfMinute, bottom - top);
  }
  for (const rule of rules) {
    const item = tracks.find(track => track.key === rule.key);
    const height = axes[item.axis].y(rule.value);
    line(start, height, end, height, item.color, rule.dash);
  }

  for (const item of tracks) {
    const {y} = axes[item.axis];
    ctx.strokeStyle = ctx.fillStyle = item.color;
    ctx.lineWidth = 1.65;
    ctx.beginPath();
    visible.forEach((row, i) => {
      if (row[item.key] == null) return;
      const previous = visible[i - 1];
      const contiguous = previous?.[item.key] != null && moment(row) - moment(previous) === minuteMs;
      ctx[contiguous ? 'lineTo' : 'moveTo'](x(moment(row)), y(row[item.key]));
    });
    ctx.stroke();
    visible.forEach((row, i) => {
      if (row[item.key] == null) return;
      const connected = [visible[i - 1], visible[i + 1]].some(other =>
        other?.[item.key] != null && Math.abs(moment(row) - moment(other)) === minuteMs);
      if (span / minuteMs > 35 && connected) return;
      ctx.beginPath(); ctx.arc(x(moment(row)), y(row[item.key]), 1.9, 0, Math.PI * 2); ctx.fill();
    });
  }

  ctx.lineWidth = 1;
  const events = [
    [record().first_alarm, '#b86900', []],
    [record().observed_speed_collapse, '#800080', [5,4]]
  ];
  for (const [stamp, color, dash] of events) {
    const row = visible.find(sample => sample.time === stamp);
    if (row) line(x(moment(row)), top, x(moment(row)), bottom, color, dash);
  }
  const cursor = rows[hoverIndex ?? selection];
  const dx = x(moment(cursor));
  line(dx, top, dx, bottom, '#465f78', [2,3]);
  for (const item of tracks) {
    if (cursor[item.key] == null) continue;
    ctx.fillStyle = item.color;
    ctx.beginPath(); ctx.arc(dx, axes[item.axis].y(cursor[item.key]), 3.8, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#fff'; ctx.stroke();
  }
  ctx.restore();
}

function nearestMinute(event) {
  const bounds = el('chart').getBoundingClientRect();
  const {start, end, from, span} = plotBounds;
  const target = from + (event.clientX - bounds.left - start) / (end - start) * span;
  let closest = left;
  for (let i = left + 1; i <= right; i++) {
    if (Math.abs(moment(rows[i]) - target) < Math.abs(moment(rows[closest]) - target)) closest = i;
  }
  return closest;
}

function showHover(event) {
  if (!plotBounds || timer || event.pointerType === 'touch') return;
  hoverIndex = nearestMinute(event);
  const row = rows[hoverIndex], tooltip = el('tooltip');
  tooltip.textContent = [clock(row.time), ...series.filter(item => enabled.has(item.key)).map(item =>
    item.label + '  ' + precise(row[item.key]) +
    (row[item.key] != null && item.axis !== 'score' ? ' ' + axisLabels[item.axis] : '')
  )].join('\n');
  tooltip.hidden = false;
  const bounds = el('chart').getBoundingClientRect();
  tooltip.style.left = Math.max(2, Math.min(event.clientX - bounds.left + 12, bounds.width - tooltip.offsetWidth - 2)) + 'px';
  draw();
}

function renderEpisodes(episodes) {
  const table = el('episodes');
  table.replaceChildren();
  el('episode-count').textContent = fmt(episodes.length);
  for (const episode of episodes) {
    const row = table.insertRow();
    const jump = document.createElement('button');
    jump.textContent = clock(episode.start);
    jump.onclick = () => setRange(episode.start);
    row.insertCell().append(jump);
    for (const value of [
      clock(episode.end), fmt(episode.minutes), fmt(episode.peak_fusion), episode.dominant_harmonic
    ]) row.insertCell().textContent = value;
  }
  if (!episodes.length) {
    const cell = table.insertRow().insertCell();
    cell.colSpan = 5;
    cell.textContent = 'Предупреждений за эту запись нет';
  }
}

function loadStation(id) {
  stop();
  const csv = window.earlySignalData.csv[id];
  const data = unpack(csv);
  if (!data.length || !('broad_alarm' in data[0])) throw Error('Версия CSV');
  station = id;
  rows = data;
  addRise(rows);
  const r = record();
  const lead = r.minutes_before_observed_collapse;
  el('combined').textContent = r.first_alarm ? clock(r.first_alarm) : 'Нет сигнала';
  el('standard').textContent = r.first_broad_alarm ? clock(r.first_broad_alarm) : 'Условие не выполнено';
  el('standard').classList.toggle('kpi-text', !r.first_broad_alarm);
  el('standard-detail').textContent = r.first_broad_alarm
    ? 'Время первого срабатывания'
    : 'Оценка не держалась на пороге или выше ' + summary.parameters.persistence + ' мин подряд';
  el('lead').textContent = lead == null ? '—' : (lead >= 60 ? Math.floor(lead/60)+' ч ' : '') + lead%60 + ' мин';
  el('drop').textContent = clock(r.observed_speed_collapse);
  el('jump-drop').hidden = !r.observed_speed_collapse;
  el('jump-drop').onclick = () => setRange(r.observed_speed_collapse);
  el('subtitle').textContent = new Intl.DateTimeFormat('ru-RU', {
    day:'numeric', month:'long', year:'numeric', timeZone:'UTC'
  }).format(new Date(r.start.slice(0, 10) + 'T00:00:00Z'));
  el('coverage').textContent = 'Минут с оценкой: ' + fmt(r.evaluated) + ' из ' +
    fmt(r.total) + ' (' + fmt(r.coverage * 100) + ' %)';
  el('raw').href = 'results/KS' + id + '.png';
  if (csvUrl) URL.revokeObjectURL(csvUrl);
  csvUrl = URL.createObjectURL(new Blob(['\uFEFF', csv], {type:'text/csv;charset=utf-8'}));
  el('csv').href = csvUrl;
  el('csv').download = 'KS' + id + '_minute_results.csv';
  document.querySelectorAll('[data-case]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.case === id)));
  renderEpisodes(r.episode_details);
  el('report').hidden = false;
  setRange(r.first_alarm || r.observed_speed_collapse || rows.at(-1).time);
}

function initialize() {
  try {
    summary = window.earlySignalData.summary;
    const p = summary.parameters;
    el('explain').textContent = 'Комбинированный сигнал срабатывает при любом из трёх условий: ' +
      'совместная оценка от ' + precise(summary.thresholds.fusion_score) + ' в течение ' + p.persistence +
      ' минут, совместная оценка от ' + fmt(p.spike) + ' в течение ' + p.spike_run +
      ' минут или максимальный рост сглаженного сигнала за две минуты от ' +
      precise(p.jump_mad) + ' в течение ' + p.jump + ' минут подряд.';
    el('conditions').textContent = 'Правило по общей вибрации использует порог ' +
      precise(summary.thresholds.broad_score) + ' и подтверждение в течение ' + p.persistence + ' минут.';
    el('baseline').textContent = 'Базовый уровень строится по ' + p.warm +
      ' минутам устойчивой работы. За пределами допустимого режима оценка пропускается.';
    const hold = summary.holdout;
    for (const [label,key] of [['Комбинированное правило','fusion_score'],['Правило по общей вибрации','broad_score']]) {
      const row = el('comparison').insertRow();
      row.insertCell().textContent = label;
      row.insertCell().textContent = fmt(hold[key].episodes);
      row.insertCell().textContent = fmt(hold[key].episodes_per_100h);
    }
    el('hours').textContent = fmt(hold.fusion_score.evaluated / 60) +
      ' ч с оценкой. Частота ложных тревог требует сверки с журналом событий.';
    configureSeries();
    el('range').onchange = () => setRange(rows[selection].time);
    el('minute').oninput = e => {stop(); renderMinute(Number(e.target.value));};
    el('play').onclick = () => {
      if (timer) { stop(); return; }
      const event = rows.findIndex(r => r.time === focusTime);
      renderMinute(Math.max(left, (event >= 0 ? event : right) - 10));
      el('play').textContent = 'Ⅱ Пауза';
      timer = setInterval(() => {
        if (selection >= right) stop();
        else renderMinute(selection + 1);
      }, 700);
    };
    el('chart').onclick = e => {
      if (!plotBounds) return;
      stop();
      renderMinute(nearestMinute(e));
    };
    el('chart').onpointermove = showHover;
    el('chart').onpointerleave = () => {
      hoverIndex = undefined;
      el('tooltip').hidden = true;
      draw();
    };
    window.addEventListener('resize',draw);
    document.querySelectorAll('[data-case]').forEach(b => b.onclick = () => loadStation(b.dataset.case));
    loadStation('2');
  } catch {
    el('error').textContent = 'Не удалось загрузить сводку нового алгоритма. Проверьте, что папка results находится рядом с index.html.';
  }
}
initialize();
