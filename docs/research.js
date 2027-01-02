window.omniResearch = ({ t, esc, icon, modelLogo, home, library, motion, reduced, lang, openTask }) => {
  const { domains, total, counts } = window.omniData;
  const catalog = window.omniCatalog;
  const tasks = catalog.tasks;
  const aliases = catalog.aliases || {};
  const $ = s => document.querySelector(s);
  const fmt = n => Number.isFinite(n) ? n.toFixed(2) : '—';
  const plateNo = a => 'No. ' + String(a.plate).padStart(3, '0');
  const resolveId = k => aliases[k] || k;
  const byId = k => {
    const id = resolveId(k);
    return tasks.find(a => a.id === id) || null;
  };
  const switches = (key, labels, current) =>
    labels.map((s, i) => `<button type="button" data-${key}="${i}" aria-pressed="${current === i}">${s}</button>`).join('');
  const roundNames = () => [1, 2, 3].map(n => t('Round ' + n, '第 ' + n + ' 轮'));

  /* ======================== DATASET RADIAL CHART ======================== */
  let view = 0, bins = [], labels = [], pinned = -1;
  const colors = ['#3d6891', '#79a7c6', '#4e998e', '#98b89a', '#d8b16e', '#de8c60', '#cf5f4b', '#946d83'];
  const scales = [[0, 1, 2, 3, 4, 5, 6, 7], [0, 1, 2, 4, 6], [0, 2, 4, 6], [0, 2, 5]];

  function statistics() {
    return `<section id="statistics" class="wrap block">
      <div class="stat-grid">
        <div class="stat-copy"><h2>${t('Dataset', '数据集')}</h2><p id="finding"></p>
          <a class="plain" href="${library()}">${t('Explore examples', '浏览示例')}${icon('right')}</a>
        </div>
        <div id="distribution">
          <svg viewBox="-180 -180 360 360" role="group" aria-label="${t('88 individual tasks', '88 道任务')}">
            <g class="sectors"></g>
            ${Array.from({ length: total }, () => `<g class="unit"><path class="spoke" d="M-3.2 -113L-4.85 -170H4.85L3.2 -113Z"/><path d="M-4 -108L-6.4 -178H6.4L4 -108Z" fill="transparent"/></g>`).join('')}
          </svg>
          <div id="sample" aria-live="polite"></div>
        </div>
        <div class="stat-options"><div class="rx-switch" id="dimensions">${switches('dim', [t('Domain', '领域'), t('Inputs', '输入'), t('Outputs', '交付物'), t('Scoring', '评分')], view)}</div>
          <div id="bins"></div>
        </div>
      </div>
      <details class="curation"><summary>${t('How we built OmniALE', '数据集如何构建')}${icon('down')}</summary><div>${[
        [t('Workflow selection', '筛选工作流'), t('Experts proposed 250 workflows. Each selected task requires sound, vision and a deliverable that can be checked.', '从专家提出的 250 个工作流中，筛选同时依赖声音和画面、且能验证交付物的任务。')],
        [t('Task design', '题目设计'), t('Independent reviewers checked the brief, materials and delivery requirements for ambiguity.', '独立审核任务说明、素材和交付要求，消除歧义。')],
        [t('Ground truth', '真值制作'), t('Annotators marked the source media in round one. Reviewers checked the annotations in round two.', '第一轮人工标注原始素材，第二轮复核标注。')],
        [t('Calibration', '校准评分'), t('Reference solutions and deliberately flawed submissions verified each evaluator.', '用参考解与人为构造的错误提交检验每道题的评分程序。')]
      ].map(([k, v]) => `<div><h3>${k}</h3><p>${v}</p></div>`).join('')}</div></details></section>`;
  }

  function preview(index) {
    const chart = $('#distribution');
    if (!chart || chart.dataset.groupIndex === String(index)) return;
    chart.dataset.groupIndex = index;
    chart.classList.toggle('tracking', index >= 0);
    document.querySelectorAll('[data-group]').forEach(b => b.classList.toggle('lit', +b.dataset.group === index));
    chart.querySelectorAll('.unit').forEach(el => el.classList.toggle('in-group', +el.dataset.bin === index));
    $('#sample').innerHTML = `<strong>${index < 0 ? total : bins[index]}</strong><span>${index < 0 ? t('Tasks', '道任务') : esc(labels[index])}</span>`;
  }

  function group(animate) {
    const ds = [3, 5, 4, 2, 1, 6, 7, 8];
    labels = [
      ds.map(d => domains[d][lang()]),
      ['1–3', '4–7', '8–15', '16–63', '64+'].map(n => t(`${n} files`, `${n} 个文件`)),
      [1, 2, 3, '4+'].map(n => t(`${n} type${n === 1 ? '' : 's'}`, `${n} 类交付物`)),
      [t('Fully automated', '全部由程序评分'), t('80% to under 100%', '80% 至不足 100%'), t('Under 80%', '低于 80%')]
    ][view];
    bins = counts[view];
    $('#finding').innerHTML = [
      t('OmniALE spans <b>33 workflows</b> across eight fields. Its <b>61.1 hours</b> of audio and video range from brief dialogue takes to recordings over 17 hours long.', 'OmniALE 覆盖 8 个领域的 <b>33 种工作流</b>。<b>61.1 小时</b>的音视频素材中，既有十几秒的电影对白，也有超过 17 小时的长录像。'),
      t('The tasks draw on <b>2,140 input files</b>. The median is six per task. One dialogue edit calls for choosing among 360 takes.', '88 道题共用到 <b>2,140 个输入文件</b>，每题中位数为 6 个。其中一道对白剪辑题要从 360 段录音中选材。'),
      t('<b>67 tasks</b> require more than one type of deliverable. Of the 22 that require editable projects, 13 span two applications.', '<b>67 道题</b>要求提交多类成果。22 道题需要可编辑工程，其中 13 道要在两款软件中完成。'),
      t('Automated checks account for at least 80% of the score in <b>50 tasks</b>. In 33 of those tasks, they determine the entire score.', '<b>50 道题</b>的程序评分占比达到 80% 或以上，其中 33 道完全由程序计分。')
    ][view];

    const color = i => colors[scales[view][i]];
    $('#bins').innerHTML = bins.map((n, i) => `<button type="button" data-group="${i}" aria-pressed="false" style="--shade:${color(i)}"><i></i><span>${esc(labels[i])}</span><b>${n}</b></button>`).join('');
    const gap = 2, step = (360 - bins.length * gap) / total;
    let theta = gap / 2, slot = 0;
    const deg = n => n * Math.PI / 180;
    const units = document.querySelectorAll('.unit');
    $('.sectors').innerHTML = bins.map((n, i) => {
      const start = theta;
      for (let j = 0; j < n; j++) {
        const node = units[slot++];
        node.dataset.bin = i;
        node.style.color = color(i);
        node.style.transform = `rotate(${theta + step / 2}deg)`;
        theta += step;
      }
      const pt = angle => `${Math.sin(deg(angle)) * 104},${-Math.cos(deg(angle)) * 104}`;
      const path = `M${pt(start)}A104 104 0 ${theta - start > 180 ? 1 : 0} 1 ${pt(theta)}`;
      theta += gap;
      return `<path d="${path}" stroke="${color(i)}" stroke-width="2" fill="none"/>`;
    }).join('');
    pinned = -1;
    $('#distribution').dataset.groupIndex = '';
    preview(-1);
    if (animate) {
      for (const item of ['#bins', '#finding', '.sectors']) motion($(item), [{ opacity: .2 }, { opacity: 1 }], 320);
      if (!reduced.matches) units.forEach((u, i) => motion(u, [{ scale: '0.86' }, { scale: '1' }], 430, 2 * i));
    }
    document.querySelectorAll('[data-dim]').forEach(b => b.setAttribute('aria-pressed', +b.dataset.dim === view));
  }

  function initStats() {
    group(false);
    $('#dimensions').onclick = e => {
      const b = e.target.closest('[data-dim]');
      if (b && view !== +b.dataset.dim) { view = +b.dataset.dim; group(true); }
    };
    for (const el of [$('#distribution'), $('#bins')]) {
      const target = e => e.target.closest('[data-group],.unit');
      const index = u => +(u.dataset.group ?? u.dataset.bin);
      el.onpointerover = e => { if (e.pointerType === 'mouse' && target(e)) preview(index(target(e))); };
      el.onpointerleave = () => preview(pinned);
      el.onfocusin = e => { if (target(e)) preview(index(target(e))); };
      el.onfocusout = e => { if (!el.contains(e.relatedTarget)) preview(pinned); };
      el.onclick = e => {
        const unit = target(e);
        if (!unit) return;
        const i = index(unit);
        pinned = pinned === i ? -1 : i;
        document.querySelectorAll('[data-group]').forEach(b => b.setAttribute('aria-pressed', +b.dataset.group === pinned));
        preview(pinned);
      };
    }
  }

  /* ======================== PURE-JS NATIVE ZIP READER ======================== */
  const textDecoder = new TextDecoder('utf-8');
  const packCache = new Map(); // packKey -> Promise<{ buf, view, entries }>
  const runCache = new Map();  // entryName -> parsed JSON run

  function parseZipCentralDirectory(buf) {
    const view = new DataView(buf);
    const len = buf.byteLength;
    let eocd = -1;
    const minPos = Math.max(0, len - 65557);
    for (let i = len - 22; i >= minPos; i--) {
      if (view.getUint32(i, true) === 0x06054b50) {
        const commentLen = view.getUint16(i + 20, true);
        if (i + 22 + commentLen === len) { eocd = i; break; }
      }
    }
    if (eocd < 0) throw new Error('Invalid ZIP: EOCD not found');
    const totalEntries = view.getUint16(eocd + 10, true);
    let pos = view.getUint32(eocd + 16, true);
    const entries = new Map();
    for (let k = 0; k < totalEntries; k++) {
      if (view.getUint32(pos, true) !== 0x02014b50) throw new Error('Invalid ZIP CD entry');
      const method = view.getUint16(pos + 10, true);
      const compSize = view.getUint32(pos + 20, true);
      const nameLen = view.getUint16(pos + 28, true);
      const extraLen = view.getUint16(pos + 30, true);
      const commentLen = view.getUint16(pos + 32, true);
      const localOffset = view.getUint32(pos + 42, true);
      const name = textDecoder.decode(new Uint8Array(buf, pos + 46, nameLen));
      entries.set(name, { method, compSize, localOffset });
      pos += 46 + nameLen + extraLen + commentLen;
    }
    return { buf, view, entries };
  }

  function loadPack(slug, roundNum) {
    const key = `${slug}-round-${roundNum}`;
    if (packCache.has(key)) return packCache.get(key);
    const promise = fetch(`trace-packs/${key}.zip`)
      .then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.arrayBuffer();
      })
      .then(parseZipCentralDirectory)
      .catch(err => {
        packCache.delete(key);
        throw err;
      });
    packCache.set(key, promise);
    return promise;
  }

  async function extractRunFromZip(slug, roundNum, taskId) {
    const entryName = `${slug}/round-${roundNum}/${taskId}.json`;
    if (runCache.has(entryName)) return runCache.get(entryName);
    const pack = await loadPack(slug, roundNum);
    const entry = pack.entries.get(entryName);
    if (!entry) throw new Error(`Entry not found: ${entryName}`);
    const off = entry.localOffset;
    if (pack.view.getUint32(off, true) !== 0x04034b50) throw new Error('Invalid ZIP local header');
    const nameLen = pack.view.getUint16(off + 26, true);
    const extraLen = pack.view.getUint16(off + 28, true);
    const start = off + 30 + nameLen + extraLen;
    const raw = new Uint8Array(pack.buf, start, entry.compSize);
    let text;
    if (entry.method === 0) {
      text = textDecoder.decode(raw);
    } else if (entry.method === 8) {
      const ds = new DecompressionStream('deflate-raw');
      const stream = new Blob([raw]).stream().pipeThrough(ds);
      text = await new Response(stream).text();
    } else {
      throw new Error(`Unsupported ZIP method: ${entry.method}`);
    }
    const run = JSON.parse(text);
    runCache.set(entryName, run);
    return run;
  }

  /* ======================== 88-TASK INTERACTIVE TRAJECTORIES ======================== */
  const traceAgents = [
    { id: 'gpt-6.3-astra', name: 'GPT-6.3 Astra', harness: 'Codex' },
    { id: 'claude-opus-5-6', name: 'Claude Opus 5.6', harness: 'Claude Code' },
    { id: 'gemini-4-neon', name: 'Gemini 4 Neon', harness: 'Antigravity CLI' }
  ];
  const trace = {
    task: tasks[0],
    model: traceAgents[0],
    round: 1,
    filter: 'all',
    query: '',
    run: null,
    loading: false,
    error: false
  };
  let traceReqId = 0;
  let traceObserver = null;
  let outsideClickHandler = null;

  const traceHash = (task = trace.task, model = trace.model, n = trace.round) =>
    `#trajectories/${task.id}/${model.id}/${n}`;
  const traceTime = seconds => {
    if (!Number.isFinite(seconds)) return '—';
    return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
      .map(v => String(v).padStart(2, '0')).join(':');
  };

  function section(standalone = false) {
    const tag = standalone ? 'h1' : 'h2';
    const cls = standalone ? 'traces-standalone' : 'wrap block';
    return `<section class="${cls}" id="trajectories" aria-labelledby="traceTitle">
      <div class="section-head">
        <div class="trace-head-left">
          <span class="section-eyebrow">${t('88 TASKS · 3 MODELS · 3 ROUNDS', '88 道任务 · 3 个模型 · 3 轮评测')}</span>
          <${tag} id="traceTitle">${t('Agent trajectories', '运行轨迹')}</${tag}>
        </div>
        <div class="trace-links">
          <a href="trace-packs/runs.csv" download="OmniALE-runs.csv" class="link-editorial"><span>${t('Run index · CSV', '运行索引 · CSV')}</span>${icon('download')}</a>
          <a href="https://huggingface.co/datasets/NJU-LINK/OmniALE/tree/main/trajectories" class="link-editorial" target="_blank" rel="noopener"><span>${t('All 792 runs', '全部 792 次运行')}</span>${icon('upRight')}</a>
        </div>
      </div>
      <div class="trace-workspace">
        <aside class="trace-side">
          <div id="tracePicker">
            <button type="button" id="traceChoose" aria-expanded="false" aria-controls="traceOptions"></button>
            <div id="traceOptions" hidden>
              <input type="search" id="traceQuery" autocomplete="off">
              <div id="traceMatches"></div>
            </div>
          </div>
          <div id="traceTask"></div>
          <div id="traceModels" role="group" aria-label="${t('Select model', '选择模型')}"></div>
          <div class="seg-switch" id="traceRounds" role="group" aria-label="${t('Evaluation round', '评测轮次')}"></div>
        </aside>
        <div class="trace-pane">
          <dl id="traceStats"></dl>
          <p id="traceNotice" role="status" hidden></p>
          <div class="trace-toolbar">
            <div id="traceFilters" role="group" aria-label="${t('Filter steps', '筛选步骤')}"></div>
            <label class="trace-find">${icon('search')}<input type="search" id="traceSearch" autocomplete="off"></label>
            <button type="button" id="traceDownload">${icon('download')}<span>JSON</span></button>
          </div>
          <div id="traceLog" tabindex="0" role="region"></div>
        </div>
      </div>
      <p class="trace-note">${t(
        'Excerpts show agent messages and tool calls, excluding private reasoning, raw tool output, and deliverables. Scores match the 17-configuration Gemini Helium (HIGH) leaderboard by task, model, and round; a dash indicates an unscored run.',
        '公开节选包含模型回复与工具调用，不含内部推理、原始工具输出或交付物。分数按任务、模型与轮次对应 Gemini Helium（HIGH）主榜；横线表示该轮未计分。'
      )}</p>
    </section>`;
  }

  function parseTraceHash() {
    if (!location.hash.startsWith('#trajectories/')) return false;
    const [, key, modelSlug, rStr] = location.hash.split('/');
    const task = byId(key);
    const agent = traceAgents.find(a => a.id === modelSlug);
    const r = /^[123]$/.test(rStr) ? Number(rStr) : 1;
    if (task) {
      trace.task = task;
      if (agent) trace.model = agent;
      trace.round = r;
      trace.filter = 'all';
      trace.query = '';
      return true;
    }
    return false;
  }

  function selectTrace(task, model, n, updateUrl = true) {
    toggleTracePicker(false);
    trace.task = task;
    trace.model = model;
    trace.round = n;
    trace.filter = 'all';
    trace.query = '';
    const searchEl = $('#traceSearch');
    if (searchEl) searchEl.value = '';
    if (updateUrl && location.hash !== traceHash()) {
      history.replaceState(null, '', traceHash());
    }
    loadTrace();
  }

  async function loadTrace() {
    const reqId = ++traceReqId;
    const { task, model, round: n } = trace;
    const cacheKey = `${model.id}/round-${n}/${task.id}.json`;
    if (runCache.has(cacheKey)) {
      trace.run = runCache.get(cacheKey);
      trace.loading = false;
      trace.error = false;
      renderTrace();
      return;
    }
    trace.run = null;
    trace.loading = true;
    trace.error = false;
    renderTrace();
    try {
      const run = await extractRunFromZip(model.id, n, task.id);
      if (reqId !== traceReqId) return;
      if (run.task !== task.id || run.round !== n || run.model !== model.id || !run.events?.length) {
        throw new Error('Mismatched trajectory payload');
      }
      trace.run = run;
      trace.loading = false;
      trace.error = false;
    } catch {
      if (reqId !== traceReqId) return;
      trace.loading = false;
      trace.error = true;
    }
    renderTrace();
  }

  function downloadCurrentJson() {
    if (!trace.run) return;
    const blob = new Blob([JSON.stringify(trace.run, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${trace.task.id}.${trace.model.id}.r${trace.round}.json`;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2500);
  }

  function traceCall(c) {
    const failed = c.exit_code != null && c.exit_code !== 0;
    const status = c.exit_code != null ? `exit ${c.exit_code}` : (c.async ? t('running', '运行中') : '');
    const text = c.command || c.path || c.query || c.action || '';
    const preview = c.summary || text.trim().split('\n')[0];
    const plan = c.plan?.map(p => `<li><small>${esc(p.status.replaceAll('_', ' '))}</small>${esc(p.text)}</li>`).join('');
    const head = `<b>${esc(c.tool)}</b><span>${esc(preview.slice(0, 155))}</span>${status ? `<small class="${failed ? 'trace-fail' : ''}">${esc(status)}</small>` : ''}`;
    if (!text && !plan) return `<div class="trace-call">${head}</div>`;
    return `<details><summary class="trace-call">${head}${icon('down')}</summary>${plan ? `<ol>${plan}</ol>` : `<pre>${esc(text)}</pre>`}</details>`;
  }

  function renderEvents() {
    const box = $('#traceLog');
    if (!box) return;
    const partial = trace.run?.record_status === 'partial';
    const filters = partial
      ? [['all', t('Responses', '响应记录')]]
      : [['all', t('All', '全部')], ['message', t('Messages', '回复')], ['calls', t('Tools', '工具')]];
    if (!partial && trace.model.id !== 'claude-opus-5-6') {
      filters.push(['failed', t('Nonzero exits', '非零退出')]);
    }
    if (!filters.some(([id]) => id === trace.filter)) trace.filter = 'all';
    $('#traceFilters').innerHTML = filters.map(([id, name]) =>
      `<button type="button" data-kind="${id}" aria-pressed="${trace.filter === id}">${name}</button>`
    ).join('');
    const searchEl = $('#traceSearch');
    if (searchEl) searchEl.disabled = !trace.run;
    box.scrollTop = 0;

    if (!trace.run) {
      box.innerHTML = `<p role="status">${
        trace.error
          ? `${t('This trajectory could not be loaded.', '轨迹加载失败。')}<button type="button" id="retryTrace">${t('Retry', '重试')}</button>`
          : t('Loading trajectory…', '正在加载轨迹…')
      }</p>`;
      return;
    }

    const q = (trace.query || '').trim().toLowerCase();
    const events = trace.run.events.filter(e => {
      if (trace.filter === 'failed' && !e.calls?.some(c => c.exit_code != null && c.exit_code !== 0)) return false;
      if ((trace.filter === 'message' || trace.filter === 'calls') && !e[trace.filter]) return false;
      if (!q) return true;
      return [
        e.step,
        traceTime(e.seconds),
        e.message,
        e.stop_reason,
        e.output_tokens,
        ...(e.calls || []).map(c => Object.values(c).join(' ') + ' ' + (c.plan || []).map(p => p.text).join(' '))
      ].join(' ').toLowerCase().includes(q);
    });

    box.innerHTML = events.map(e => {
      const message = partial
        ? `<p>${esc(e.stop_reason || 'response')} · ${esc(e.output_tokens ?? '—')}${t(' output tokens', ' 个输出 Token')}</p>`
        : (e.message ? `<p>${esc(e.message)}</p>` : '');
      const body = !partial && e.message && e.message.length > 450
        ? `<details class="trace-reply"><summary>${esc(e.message.slice(0, 140))}…</summary>${message}</details>`
        : message;
      return `<article><header><span>#${e.step}</span><time>${traceTime(e.seconds)}</time></header><div>${body}${(e.calls || []).map(traceCall).join('')}</div></article>`;
    }).join('') || `<p role="status">${t('No matching steps.', '没有匹配的步骤。')}</p>`;
  }

  function renderTraceMatches() {
    const q = ($('#traceQuery')?.value || '').toLowerCase().trim();
    const box = $('#traceMatches');
    if (!box) return;
    const items = tasks.filter(a => [a.id, ...a.name, plateNo(a), String(a.plate).padStart(2, '0')].join(' ').toLowerCase().includes(q));
    box.innerHTML = items.map(a =>
      `<button type="button" data-task="${esc(a.id)}" aria-pressed="${trace.task === a}"><strong><span class="match-plate">${plateNo(a)}</span>${esc(a.name[lang()])}</strong><small>${esc(a.id)}</small></button>`
    ).join('') || `<p>${t('No matching task.', '未找到任务。')}</p>`;
    box.scrollTop = 0;
  }

  function toggleTracePicker(open) {
    const opts = $('#traceOptions'), btn = $('#traceChoose');
    if (!opts || !btn) return;
    opts.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    if (open) {
      const q = $('#traceQuery');
      if (q) q.value = '';
      renderTraceMatches();
      q?.focus({ preventScroll: true });
    }
  }

  function renderTrace() {
    if (!$('#trajectories')) return;
    const { task, model, round: n, run } = trace;
    const taskName = esc(task.name[lang()]);
    const category = esc(domains[task.domain][lang()]);
    $('#traceChoose').innerHTML = `${icon('search')}<span>${t('Select task', '选择任务')}</span><small>${plateNo(task)} / ${tasks.length}</small>${icon('down')}`;
    $('#traceTask').innerHTML = `<a href="#task/${esc(task.id)}"><img loading="lazy" src="covers/${esc(task.id)}.webp" alt="" width="480" height="270"><div><small>${category}</small><h3>${taskName}${icon('upRight')}</h3></div></a>`;
    $('#traceModels').innerHTML = traceAgents.map((a, i) =>
      `<button type="button" data-agent="${i}" aria-pressed="${model === a}"><span class="agent-label">${modelLogo(a.name)}<span>${esc(a.name)}</span></span><small>${esc(a.harness)}</small></button>`
    ).join('');
    $('#traceRounds').innerHTML = roundNames().map((lbl, i) =>
      `<button type="button" data-n="${i + 1}" aria-pressed="${i + 1 === n}">${lbl}</button>`
    ).join('');

    const stat = (name, val) => `<div><dt>${name}</dt><dd>${val ?? '—'}</dd></div>`;
    $('#traceStats').innerHTML =
      stat(t('Score', '本轮报告分'), Number.isFinite(run?.slot_score) ? fmt(run.slot_score) : null) +
      stat(t('Time span', '记录时长'), run ? traceTime(run.span_seconds) : null) +
      stat(t('Tool calls', '工具调用'), Number.isFinite(run?.tool_calls) ? run.tool_calls.toLocaleString('en-US') : null) +
      stat(t('Output tokens', '输出 Token'), Number.isFinite(run?.completion_tokens) ? run.completion_tokens.toLocaleString('en-US') : null);

    const partial = run?.record_status === 'partial';
    const notice = $('#traceNotice');
    notice.hidden = !partial;
    notice.textContent = partial ? t(
      'Partial log. The original trace upload failed. Only response times, stop reasons, and per-turn output token counts are shown. The reported score was recorded separately.',
      '部分日志：原始轨迹上传失败，仅展示响应时间、停止原因与单次输出 Token 数。本轮报告分来自单独保存的评测记录。'
    ) : '';

    const qInput = $('#traceQuery'), sInput = $('#traceSearch');
    if (qInput) {
      qInput.placeholder = t('Search titles or task IDs', '搜索中英文题名或 ID');
      qInput.setAttribute('aria-label', qInput.placeholder);
    }
    if (sInput) {
      sInput.placeholder = t('Search steps', '搜索步骤');
      sInput.setAttribute('aria-label', sInput.placeholder);
      if (sInput.value !== trace.query) sInput.value = trace.query;
    }
    $('#traceLog').setAttribute('aria-label', t('Execution timeline', '执行时间线'));
    const dl = $('#traceDownload');
    dl.hidden = !run;
    dl.title = t('Download this trajectory JSON', '下载本次运行轨迹 JSON');

    if (!$('#traceOptions').hidden) renderTraceMatches();
    renderEvents();
  }

  function route() {
    const sectionEl = $('#trajectories');
    if (!sectionEl) return;
    if (parseTraceHash()) {
      loadTrace();
    } else if (!trace.run && !trace.loading && !trace.error) {
      loadTrace();
    }
    if (!sectionEl.classList.contains('traces-standalone') && (location.hash === '#trajectories' || location.hash.startsWith('#trajectories/'))) {
      sectionEl.scrollIntoView({ behavior: 'instant' });
    }
  }

  function remember() {
    traceObserver?.disconnect();
    traceObserver = null;
    if (outsideClickHandler) {
      document.removeEventListener('click', outsideClickHandler);
      outsideClickHandler = null;
    }
  }

  function init(translating) {
    if ($('#statistics')) initStats();
    const sectionEl = $('#trajectories');
    if (!sectionEl) return;
    const standalone = sectionEl.classList.contains('traces-standalone');
    const routed = !translating && parseTraceHash();
    renderTrace();

    $('#traceChoose').onclick = () => toggleTracePicker($('#traceOptions').hidden);
    $('#traceQuery').oninput = renderTraceMatches;
    $('#traceSearch').oninput = e => { trace.query = e.target.value; renderEvents(); };
    $('#traceDownload').onclick = downloadCurrentJson;
    $('#tracePicker').onkeydown = e => {
      if (e.key === 'Escape' && !$('#traceOptions').hidden) {
        toggleTracePicker(false);
        $('#traceChoose').focus({ preventScroll: true });
      } else if (e.key === 'Enter' && e.target === $('#traceQuery')) {
        $('#traceMatches').querySelector('button')?.click();
      } else if (e.key === 'ArrowDown' && e.target === $('#traceQuery')) {
        e.preventDefault();
        $('#traceMatches').querySelector('button')?.focus();
      }
    };

    outsideClickHandler = e => {
      const opts = $('#traceOptions');
      if (opts && !opts.hidden && !e.target.closest('#tracePicker')) toggleTracePicker(false);
    };
    document.addEventListener('click', outsideClickHandler);

    sectionEl.onclick = e => {
      const link = e.target.closest('#traceTask a');
      if (link && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) {
        e.preventDefault();
        e.stopPropagation();
        openTask(trace.task.id, link);
        return;
      }
      const button = e.target.closest('button');
      if (!button) return;
      const { task, agent, n, kind } = button.dataset;
      if (task) {
        const found = byId(task);
        if (found) selectTrace(found, trace.model, trace.round);
      } else if (agent != null) {
        selectTrace(trace.task, traceAgents[Number(agent)], trace.round);
      } else if (n) {
        selectTrace(trace.task, trace.model, Number(n));
      } else if (kind) {
        trace.filter = kind;
        renderEvents();
      } else if (button.id === 'retryTrace') {
        loadTrace();
      }
    };

    if (routed) {
      loadTrace();
      if (!standalone) requestAnimationFrame(() => sectionEl.scrollIntoView({ behavior: 'instant' }));
    } else if (!trace.run && !trace.loading && !trace.error) {
      if (standalone || location.hash === '#trajectories') {
        loadTrace();
      } else {
        traceObserver = new IntersectionObserver(entries => {
          if (entries.some(x => x.isIntersecting)) {
            traceObserver.disconnect();
            traceObserver = null;
            if (!trace.run && !trace.loading && !trace.error) loadTrace();
          }
        }, { rootMargin: '500px' });
        traceObserver.observe(sectionEl);
      }
    }
  }

  return { init, remember, route, statistics, section, selectTrace };
};
