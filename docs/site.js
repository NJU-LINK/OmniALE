(() => {
  'use strict';
  const { tasks: featuredTasks, domains, rank, efforts = [] } = window.omniData;
  const catalog = window.omniCatalog;
  const allTasks = catalog.tasks;
  const allModels = catalog.models;
  const taskScoresMap = catalog.scores;
  const aliases = catalog.aliases || {};

  const $ = s => document.querySelector(s);
  const body = document.body, mode = body.className;
  const backdrop = $('#dossierBackdrop'), panel = $('#dossierPanel');
  const params = new URLSearchParams(location.search);
  const inner = mode === 'library' || mode === 'traces';
  const isGalleryAlias = /gallery\.html$/i.test(location.pathname);
  const fromMap = { index: 'index.html', tracks: 'index.html', gallery: 'gallery.html', cinema: 'cinema.html' };
  const origin = inner
    ? (Object.hasOwn(fromMap, params.get('from')) ? params.get('from') : 'index')
    : (mode === 'cinema' ? 'cinema' : (isGalleryAlias ? 'gallery' : 'index'));
  let zh = params.get('lang') === 'zh';

  // Route legacy homepage hashes (#tasks, #trajectories) cleanly to their dedicated subpages
  if (!inner && location.hash === '#tasks') {
    location.replace('tasks.html' + (zh ? '?lang=zh' : ''));
    return;
  }
  if (!inner && (location.hash === '#trajectories' || location.hash.startsWith('#trajectories/'))) {
    location.replace('trajectories.html' + (zh ? '?lang=zh' : '') + location.hash);
    return;
  }

  const t = (en, cn) => zh ? cn : en;
  const esc = v => String(v).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
  const pageLink = name => name + (zh ? (name.includes('?') ? '&' : '?') + 'lang=zh' : '');
  const home = () => inner ? pageLink(fromMap[origin]) : '';
  const library = () => pageLink(origin === 'index' ? 'tasks.html' : 'tasks.html?from=' + origin);
  const tracesPageLink = () => pageLink(origin === 'index' ? 'trajectories.html' : 'trajectories.html?from=' + origin);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const fmt = n => Number.isFinite(n) ? n.toFixed(2) : '—';
  const meanOf = xs => { const vs = xs.filter(Number.isFinite); return vs.length ? vs.reduce((a, b) => a + b, 0) / vs.length : null; };
  const plateNo = a => 'No. ' + String(a.plate).padStart(3, '0');
  const resolveId = k => aliases[k] || k;
  const findTask = k => { const id = resolveId(k); return allTasks.find(a => a.id === id) || null; };
  const ROMAN = { 1: 'I', 2: 'II', 3: 'III', 4: 'IV', 5: 'V', 6: 'VI', 7: 'VII', 8: 'VIII' };
  const DOMAIN_ICON = { 1: 'film', 2: 'panels', 3: 'waveform', 4: 'piano', 5: 'audioLines', 6: 'scanEye', 7: 'camera', 8: 'panels' };

  const bib = `@misc{wang2026omniale,
  title         = {{Omni Agents' Last Exam}},
  author        = {Jiahao Wang and Yize Zhang and Yukai Huang and
                   Tong Wu and Qize Yang and Jiafu Tang and
                   Zhongmou Ji and Jiaming Wang and An Ping and
                   Junxian Zhang and Yinlong Zhou and Siyi Xie and
                   Bofan Hua and Yiyan Ji and Jiangtao Wu and
                   Yuxuan Wang and Jin Xu and Dayiheng Liu and
                   Jiaheng Liu},
  year          = {2026},
  eprint        = {2612.48994},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CV},
  url           = {https://arxiv.org/abs/2612.48994}
}`;
  const svg = {
    pause: '<path stroke-width="3" d="M8 5v14M16 5v14"/>',
    play: '<path d="M7 4v16l13-8z" fill="currentColor" stroke="none"/>',
    copy: '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M4.5 16H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v.5"/>',
    check: '<path d="m4 12 5 5L20 6"/>',
    download: '<path d="M12 2v13m-5-5 5 5 5-5M3 16v4a1 1 0 0 0 1 1h16a1 1 0 0 0 1-1v-4"/>',
    upRight: '<path d="M5 19 19 5M5.5 5H19v13.5"/>',
    right: '<path d="M3 12h18m-7.5-7.5L21 12l-7.5 7.5"/>',
    left: '<path d="M21 12H3m7.5-7.5L3 12l7.5 7.5"/>',
    down: '<path d="m5 9 7 7 7-7"/>',
    up: '<path d="M12 21V3m-7.5 7.5L12 3l7.5 7.5"/>',
    chevLeft: '<path d="m15 18-6-6 6-6"/>',
    chevRight: '<path d="m9 18 6-6-6-6"/>',
    search: '<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16.1 16.1 5 5"/>',
    globe: '<circle cx="12" cy="12" r="9.6"/><ellipse cx="12" cy="12" rx="4.1" ry="9.6"/><path d="M2.4 12h19.2"/>',
    close: '<path d="M5.5 5.5 18.5 18.5M18.5 5.5l-13 13"/>',
    menu: '<path d="M2 8h20M2 16h20"/>',
    film: '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M7 4v16M17 4v16M3 12h18"/>',
    panels: '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M3 9h18M9 20V9"/>',
    waveform: '<path d="M2 12h3l2-6 3 12 3-14 3 12 2-4h4"/>',
    piano: '<rect x="3" y="5" width="18" height="14" rx="1"/><path d="M3 13h18M8 5v8M12 5v8M16 5v8"/>',
    audioLines: '<path d="M4 10v4M8 6v12M12 3v18M16 7v10M20 10v4"/>',
    scanEye: '<path d="M3 8V5h3M18 5h3v3M21 16v3h-3M6 19H3v-3"/><circle cx="12" cy="12" r="2.2"/><path d="M5 12c1.8-3 4.3-4.5 7-4.5s5.2 1.5 7 4.5c-1.8 3-4.3 4.5-7 4.5S6.8 15 5 12Z"/>',
    camera: '<path d="M4 8h3l1.6-2.5h6.8L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1Z"/><circle cx="12" cy="13.5" r="3"/>',
    github: '<path fill="currentColor" stroke="none" d="M12 2C6.48 2 2 6.58 2 12.26c0 4.53 2.87 8.37 6.84 9.73.5.09.68-.22.68-.49 0-.24-.01-.88-.01-1.72-2.78.62-3.37-1.37-3.37-1.37-.45-1.18-1.11-1.5-1.11-1.5-.91-.64.07-.63.07-.63 1 .07 1.53 1.06 1.53 1.06.9 1.57 2.35 1.12 2.92.85.09-.67.35-1.12.63-1.38-2.22-.26-4.56-1.14-4.56-5.07 0-1.12.39-2.03 1.03-2.75-.1-.26-.45-1.3.1-2.71 0 0 .84-.28 2.75 1.05a9.3 9.3 0 0 1 5 0c1.91-1.33 2.75-1.05 2.75-1.05.55 1.41.2 2.45.1 2.71.64.72 1.03 1.63 1.03 2.75 0 3.94-2.34 4.81-4.57 5.06.36.32.68.94.68 1.9 0 1.37-.01 2.48-.01 2.82 0 .27.18.59.69.49A10.26 10.26 0 0 0 22 12.26C22 6.58 17.52 2 12 2Z"/>',
    hf: '<circle cx="12" cy="11.5" r="7.5"/><circle cx="9.4" cy="10.2" r="1" fill="currentColor" stroke="none"/><circle cx="14.6" cy="10.2" r="1" fill="currentColor" stroke="none"/><path d="M9.2 13.6a3.3 3.3 0 0 0 5.6 0"/><path d="M5.2 15.2c-1.1.3-1.7 1.3-1.2 2.3.5.9 1.7 1 2.6.5M18.8 15.2c1.1.3 1.7 1.3 1.2 2.3-.5.9-1.7 1-2.6.5"/>'
  };
  const icon = name => `<svg class="icon" aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">${svg[name]}</svg>`;
  const photo = (id, attr = '') => `<img src="assets/${featuredTasks[id - 1].id}.webp?v=10" alt="" decoding="async" ${attr}>`;
  const featuredTaskLink = n => `#task/${resolveId(featuredTasks[n - 1].key || featuredTasks[n - 1].id)}`;
  const featuredTitle = n => esc(featuredTasks[n - 1].name[Number(zh)]);
  const brand = light => `<a class="brand" href="${home()}#top" aria-label="OmniALE"><img src="assets/wordmark${light ? '-light' : ''}.svg" alt="OmniALE" width="765" height="138"></a>`;
  // Official arXiv abstract URL.
  const arxivURL = 'https://arxiv.org/abs/2612.48994';
  const githubURL = 'https://github.com/NJU-LINK/OmniALE';
  const hfURL = 'https://huggingface.co/datasets/NJU-LINK/OmniALE';
  const paper = () => arxivURL
    ? `<a class="paper btn" href="${esc(arxivURL)}" target="_blank" rel="noopener"><span class="btn-lead"><img class="brand-icon arxiv-icon" src="assets/icons/arxiv.svg" alt="" width="17" height="17"></span>arXiv</a>`
    : `<button type="button" class="btn reserved" disabled aria-label="${t('arXiv link pending', 'arXiv 链接待补充')}"><span class="btn-lead"><img class="brand-icon arxiv-icon" src="assets/icons/arxiv.svg" alt="" width="17" height="17"></span>arXiv</button>`;

  let round = 0, ascending = false, expanded = false, slide = 0;
  let filter = params.get('q') || '';
  let domain = params.get('domain') || '';
  let coverage = params.get('round') || '';
  let galleryMode = ['grid', 'list', 'split'].includes(params.get('view')) ? params.get('view') : 'grid';
  if (!Object.hasOwn(domains, domain)) domain = '';
  let selectedPool = allTasks.slice();
  let openTaskId = null;
  let matrixSort = 'task'; // 'task' | 'overall'
  let previousFocus = null;

  const reels = [
    { ids: [3, 6, 4, 9, 1, 11], center: 2.045, speed: 1 },
    { ids: [12, 2, 10, 5, 8, 7], center: 1.97, speed: -.56 }
  ];
  const reelState = { paused: reduced.matches, mouseY: null };
  const scenes = [[9, 57], [8, 50], [14, 70], [15, 48], [18, 57]];
  const highlights = [
    [1, 'Animate a dialogue', '重建三维对白'],
    [2, 'Reconstruct a chess game', '复原四人象棋对局'],
    [3, 'Animate a phoenix', '重建凤凰飞行动画'],
    [4, 'Recreate character motion', '复现角色动作'],
    [5, 'Illustrate an assembly manual', '制作装配图解手册'],
    [6, 'Rebuild film dialogue', '重建电影对白'],
    [7, 'Show jumping previs', '马术预演'],
    [8, 'Teach a Rubik’s Cube trick', '演示魔方指法'],
    [9, 'Create Foley for Charge', '为《Charge》拟音']
  ];
  const languageButton = (inDrawer = false) => `<button type="button" id="${inDrawer ? 'task-language' : 'language'}" class="${inDrawer ? 'dossier-icon-btn' : ''}" data-language lang="${zh ? 'en' : 'zh-CN'}">${icon('globe')}<span>${t('中文', 'EN')}</span></button>`;

  function header() {
    return `<header class="wrap topbar">${brand(mode === 'cinema')}<div class="utilities">
      <nav id="nav" aria-label="${t('Main navigation', '主导航')}">
        <a href="${home()}#statistics">${t('Dataset', '数据集')}</a>
        <a href="${home()}#evaluation">${t('Evaluation', '评测方法')}</a>
        <a href="${home()}#results">${t('Leaderboard', '排行榜')}</a>
        <a href="${tracesPageLink()}" ${mode === 'traces' ? 'aria-current="page"' : ''}>${t('Trajectories', '运行轨迹')}</a>
        <a href="${home()}#citation">${t('Citation', '引用')}</a>
        <a href="${library()}" ${mode === 'library' ? 'aria-current="page"' : ''}>${t('Examples', '任务示例')}</a>
      </nav>${languageButton(false)}
      <button class="nav-toggle" aria-expanded="false" aria-controls="nav" aria-label="${t('Menu', '菜单')}">${icon('menu')}</button>
    </div></header>`;
  }

  function intro() {
    const dark = mode === 'cinema' ? '-dark' : '';
    return `<div class="intro">
      <h1 lang="en"><span>Omni Agents’</span> <span>Last Exam</span></h1>
      <div class="hero-collab" aria-label="${t('Jointly created by NJU-LINK Lab and Qwen Team', '南京大学 NJU-LINK 实验室与 Qwen 团队联合打造')}">
        <a href="https://github.com/NJU-LINK" target="_blank" rel="noopener" aria-label="NJU-LINK Lab"><img src="assets/logo-njulink${dark}.png" alt="NJU-LINK" width="369" height="140"></a>
        <img class="collab-x" src="assets/collab-x${dark}.png" alt="×" width="84" height="140" aria-hidden="true">
        <a href="https://qwenlm.github.io/" target="_blank" rel="noopener" aria-label="Qwen Team"><img src="assets/logo-qwen${dark}.png" alt="Qwen" width="399" height="140"></a>
      </div>
      <div class="actions">${paper()}<a class="btn secondary ext" href="${githubURL}" target="_blank" rel="noopener"><span class="btn-lead">${icon('github')}</span>GitHub</a><a class="btn secondary ext" href="${hfURL}" target="_blank" rel="noopener"><span class="btn-lead"><img class="brand-icon" src="assets/icons/huggingface.svg" alt="" width="19" height="19"></span>Hugging Face</a></div>
    </div>`;
  }

  function facts() {
    const counts = [[window.omniData.total, 'Tasks', '任务'], [Object.keys(domains).length, 'Domains', '专业领域'], [rank.length, 'Model configurations', '模型配置'], [3, 'Evaluation rounds', '评测轮次']];
    return `<dl class="wrap hero-facts" aria-label="${t('Benchmark overview', '基准概览')}">${counts.map(([count, en, cn]) => `<div><dt>${t(en, cn)}</dt><dd>${count}</dd></div>`).join('')}</dl>`;
  }

  function panorama() {
    return `<div class="panorama" role="region" aria-label="${t('Task videos', '任务视频')}">
      ${reels.map(row => `<div class="reel">${row.ids.map(n => {
        const path = 'assets/reel/' + featuredTasks[n - 1].id;
        return `<a class="frame" data-task="${n}" href="${featuredTaskLink(n)}" draggable="false">
          <video muted playsinline loop preload="none" poster="${path}.webp?v=10" src="${path}.mp4?v=10" aria-hidden="true"></video>
          <span>${featuredTitle(n)} ${icon('upRight')}</span>
        </a>`;
      }).join('')}</div>`).join('')}
      <div class="reel-nav">${controls('reel')}<button id="playback" type="button"></button></div>
    </div>`;
  }

  function controls(area) {
    return `<div class="arrows"><button aria-label="${t('Previous', '上一个')}" data-area="${area}" data-dir="-1">${icon('left')}</button><button aria-label="${t('Next', '下一个')}" data-area="${area}" data-dir="1">${icon('right')}</button></div>`;
  }

  function sceneCaption() {
    const n = scenes[slide][0];
    return `<a href="${featuredTaskLink(n)}">${featuredTitle(n)} ${icon('upRight')}</a>`;
  }

  function cover() {
    if (mode === 'cinema') return `<section id="top" class="cover"><div class="background">${scenes.map(([id, x], i) => photo(id, `style="--pos:${x}%" class="${i === slide ? 'visible' : ''}" ${i === slide ? 'fetchpriority="high"' : ''}`)).join('')}</div>
      ${header()}<div class="wrap cinema-content">${intro()}</div>
      <div class="wrap scene-nav"><div aria-live="polite" class="scene-name">${sceneCaption()}</div>${controls('scene')}</div></section>`;
    return `<section id="top" class="cover">${header()}<div class="wrap center">${intro()}</div>${panorama()}</section>`;
  }

  const cuts = {
    1: [10, 'Audit a camera trap', '核查野外相机录像'],
    2: [11, 'Recreate a robot’s movements', '重建机甲动作与拟音'],
    6: [12, 'Simulate an evacuation', '模拟应急撤离']
  };
  const wallState = { paused: reduced.matches, chosen: highlights.slice(), cursor: 0 };
  const order = [1, 6, 2];

  function printMedia(n) {
    const dir = n === 9 || n === 6 ? 'wall' : 'reel';
    const src = `assets/${dir}/${featuredTasks[n - 1].id}`;
    return `<video data-shot="${n}" muted playsinline loop preload="none" aria-hidden="true" poster="${src}.webp?v=10" src="${src}.mp4?v=10"></video>`;
  }

  function showcase() {
    return `<section class="wrap block" id="examples">
      <div class="section-head"><h2>${t('Selected tasks', '精选任务')}</h2>
        <button type="button" id="wall-toggle" aria-controls="task-wall"></button>
        <a class="plain" href="${library()}">${t('All 88 examples', '全部 88 道示例')}${icon('right')}</a>
      </div>
      <div id="task-wall" class="wall">${wallState.chosen.map(([n, en, cn]) => `<a href="${featuredTaskLink(n)}" class="print">
        <div class="exposure">${printMedia(n)}</div><span>${t(en, cn)}${icon('upRight')}</span>
      </a>`).join('')}</div></section>`;
  }

  const isDrawerOpen = () => body.classList.contains('drawer-open');

  function initWall() {
    const wall = $('#task-wall'), toggle = $('#wall-toggle');
    const prints = [...wall.children], controller = new AbortController();
    const visible = new Set(), held = new Set();
    const on = (el, event, fn) => el.addEventListener(event, fn, { signal: controller.signal });
    let timer = 0, turn = null, away = false, disposed = false;
    const active = () => !disposed && !wallState.paused && !document.hidden && !isDrawerOpen() && !away;
    const ready = tile => active() && visible.has(tile) && !held.has(tile) && !tile.matches(':focus');
    function playback(tile, el) {
      if (!active() || !visible.has(tile)) el.pause();
      else if (el.paused && !el.error) { el.muted = true; el.play().catch(() => {}); }
    }
    function select(tile, i, entry) {
      const [n, en, cn] = entry;
      wallState.chosen[i] = entry;
      tile.setAttribute('href', featuredTaskLink(n));
      tile.querySelector('span').innerHTML = t(en, cn) + icon('upRight');
    }
    function finish(useNext) {
      if (!turn) return;
      const { tile, i, entry, old, next, animation } = turn;
      turn = null;
      if (useNext) select(tile, i, entry);
      const discard = useNext ? old : next;
      discard.pause();
      discard.remove();
      animation?.cancel();
      playback(tile, useNext ? next : old);
    }
    function settle() {
      if (!turn) return;
      finish(!!turn.animation && turn.animation.currentTime >= 420);
    }
    function advance() {
      timer = 0;
      if (!active()) return;
      let i, tile;
      for (let k = 0; k < order.length; k++) {
        i = order[wallState.cursor++ % order.length];
        tile = prints[i];
        if (ready(tile)) break;
        tile = null;
      }
      if (tile && !turn) {
        const entry = wallState.chosen[i] === highlights[i] ? cuts[i] : highlights[i];
        const frame = tile.firstElementChild, old = frame.firstElementChild;
        frame.insertAdjacentHTML('afterbegin', printMedia(entry[0]));
        const next = frame.firstElementChild;
        const change = turn = { i, tile, old, next, entry };
        const fade = () => {
          if (turn !== change) return;
          if (!ready(tile)) { finish(false); return; }
          playback(tile, next);
          if (reduced.matches || !old.animate) { finish(true); return; }
          change.animation = old.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 840, easing: 'ease-in-out', fill: 'forwards' });
          change.animation.onfinish = () => { if (turn === change) finish(true); };
        };
        next.muted = true;
        next.play().then(fade, () => { if (turn === change) finish(false); });
      }
      schedule();
    }
    function schedule() {
      const canCut = active() && order.some(i => ready(prints[i]));
      if (!canCut) { clearTimeout(timer); timer = 0; }
      else if (!timer) timer = setTimeout(advance, wallState.cursor ? 4850 : 5600);
    }
    function refresh() {
      if (turn && !ready(turn.tile)) settle();
      prints.forEach(tile => tile.querySelectorAll('video').forEach(el => playback(tile, el)));
      schedule();
    }
    function updateToggle() {
      toggle.setAttribute('aria-label', wallState.paused ? t('Play task previews', '播放任务预览') : t('Pause task previews', '暂停任务预览'));
      toggle.innerHTML = icon(wallState.paused ? 'play' : 'pause');
    }
    function hold(tile, yes) { if (yes) held.add(tile); else held.delete(tile); refresh(); }
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (entry.isIntersecting && entry.intersectionRatio >= .16) visible.add(entry.target);
        else visible.delete(entry.target);
      }
      refresh();
    }, { threshold: [0, .16] });
    const modal = new MutationObserver(refresh);
    for (const tile of prints) {
      observer.observe(tile);
      on(tile, 'pointerenter', e => { if (e.pointerType !== 'touch') hold(tile, true); });
      if (matchMedia('(hover:hover)').matches && tile.matches(':hover')) held.add(tile);
      on(tile, 'pointerdown', () => hold(tile, true));
      on(tile, 'pointerleave', () => hold(tile, false));
      on(tile, 'pointercancel', () => hold(tile, false));
      on(tile, 'pointerup', e => { if (e.pointerType === 'touch') hold(tile, false); });
      on(tile, 'focus', refresh);
      on(tile, 'blur', refresh);
    }
    on(toggle, 'click', () => { wallState.paused = !wallState.paused; updateToggle(); refresh(); });
    on(document, 'visibilitychange', refresh);
    on(window, 'pagehide', () => { away = true; refresh(); });
    on(window, 'pageshow', () => { away = false; refresh(); });
    modal.observe(body, { attributes: true, attributeFilter: ['class'] });
    updateToggle();
    return () => {
      disposed = true;
      controller.abort(); observer.disconnect(); modal.disconnect();
      settle(); clearTimeout(timer);
      wall.querySelectorAll('video').forEach(el => el.pause());
    };
  }

  const modelMeta = model => {
    if (model.startsWith('GPT')) return ['openai', 'OpenAI'];
    if (model.startsWith('Claude')) return ['claude', 'Anthropic'];
    if (model.startsWith('Gemini')) return ['gemini', 'Google'];
    if (model.startsWith('Qwen')) return ['qwen', 'Alibaba'];
    if (model.startsWith('MiniMax')) return ['minimax', 'MiniMax'];
    if (model.startsWith('Kimi')) return ['kimi', 'Moonshot'];
    if (model.startsWith('Hunyuan')) return ['hunyuan', 'Tencent'];
    if (model.startsWith('DeepSeek')) return ['deepseek', 'DeepSeek'];
    if (model.startsWith('GLM')) return ['zhipu', 'Zhipu AI'];
    if (model.startsWith('Doubao')) return ['doubao', 'ByteDance'];
    if (model.startsWith('MiMo')) return ['mimo', 'Xiaomi'];
    return ['openai', ''];
  };
  const modelLogo = model => {
    const [key] = modelMeta(model);
    return `<img class="model-logo" src="assets/vendors/${key}.png" alt="" loading="lazy">`;
  };
  const formatEffort = eff => {
    if (!eff) return '—';
    return eff.endsWith('*') ? `${esc(eff.slice(0, -1))}<sup class="effort-star">*</sup>` : esc(eff);
  };

  function openTaskById(id, triggerEl) {
    const task = findTask(id);
    if (!task) return;
    if (openTaskId === task.id && location.hash === '#task/' + task.id) return;
    previousFocus = triggerEl || document.activeElement;
    if (openTaskId) history.replaceState(history.state, '', '#task/' + task.id);
    else history.pushState({ taskOpen: true }, '', '#task/' + task.id);
    showTask();
  }

  const research = window.omniResearch({
    t, esc, icon, modelLogo, home, library, motion, reduced,
    lang: () => Number(zh),
    openTask: openTaskById
  });

  /* ======================== LEADERBOARD WITH REASONING EFFORT ======================== */
  const scoreOrder = [1, 2, 3, 0];
  const scoreLabels = () => [t('Mean', '均分'), t('Round 1', '第一轮'), t('Round 2', '第二轮'), t('Round 3', '第三轮')];

  function leaderboard() {
    const labels = scoreLabels();
    return `<section class="wrap block" id="results">
      <div class="section-head">
        <h2>${t('Leaderboard', '排行榜')}</h2>
      </div>
      <table id="table" aria-label="${t('Scores out of 100', '百分制成绩')}">
        <thead><tr>
          <th scope="col" class="position"><span>${t('Rank', '名次')}</span><button type="button" id="reverse" aria-controls="table">${icon('up')}</button></th>
          <th scope="col" class="model">${t('Model', '模型')}</th>
          <th scope="col" class="harness">${t('Harness', '框架')}</th>
          <th scope="col" class="effort">${t('Effort', '思考强度')}</th>
          ${scoreOrder.map(i => `<th scope="col" class="points"><button type="button" data-round="${i}" aria-controls="table">${icon('up')}${labels[i]}</button></th>`).join('')}
          <th scope="col" class="compact-score"><label><select id="metric" aria-label="${t('Rank models by', '排名依据')}">
            ${labels.map((label, i) => `<option value="${i}" ${i === round ? 'selected' : ''}>${label}</option>`).join('')}
          </select>${icon('down')}</label></th>
        </tr></thead>
        <tbody></tbody>
      </table>
      <p class="table-footnote">${t(
        'Highest official reasoning effort (<sup>*</sup> binary toggle for MiMo-V2.6-Pro). Model-judged criteria use Gemini Helium (HIGH); missing runs are excluded from means.',
        '各配置均采用官方最高思考强度（<sup>*</sup> MiMo-V2.6-Pro 仅提供开关模式）。模型裁判采用 Gemini Helium（HIGH），缺分不计入均分。'
      )}</p>
      <div class="table-bottom"><button id="more-models" aria-controls="table"></button></div>
    </section>`;
  }

  function motion(el, frames, ms = 520, delay = 0) {
    if (!reduced.matches && el.animate) el.animate(frames, { duration: ms, delay, easing: 'cubic-bezier(.19,.76,.19,1)', fill: 'backwards' });
  }

  function fillTable(animate = false) {
    const table = $('#table'), list = table.tBodies[0];
    const previous = new Map(Array.from(list.rows, row => [row.dataset.key, row.getBoundingClientRect().top]));
    const rows = rank.map((entry, idx) => ({ entry, effort: efforts[idx] || allModels[idx]?.effort || '' }));
    const ranked = [...rows].sort((a, b) => b.entry[2 + round] - a.entry[2 + round]);
    const ordered = ascending ? [...ranked].reverse() : ranked;

    list.innerHTML = ordered.slice(0, expanded ? rows.length : 6).map(item => {
      const [model, harness, ...points] = item.entry;
      const [, vendor] = modelMeta(model);
      const pos = ranked.indexOf(item) + 1;
      const effHtml = formatEffort(item.effort);
      return `<tr data-key="${esc(model + ' · ' + harness)}">
        <td class="position">${pos}</td>
        <th scope="row"><div class="identity">${modelLogo(model)}<div class="names"><span class="model-name">${esc(model)}</span><span class="vendor">${esc(vendor)}<span class="mobile-meta"> · ${esc(harness)} · <span class="effort-inline">${effHtml}</span></span></span></div></div></th>
        <td class="harness">${esc(harness)}</td>
        <td class="effort"><span class="effort-pill">${effHtml}</span></td>
        ${scoreOrder.map(i => `<td class="points${round === i ? ' primary' : ''}">${points[i].toFixed(2)}</td>`).join('')}
        <td class="compact-score primary">${points[round].toFixed(2)}</td>
      </tr>`;
    }).join('');

    if (animate && !reduced.matches) Array.from(list.rows).forEach(row => {
      const old = previous.get(row.dataset.key), delta = old - row.getBoundingClientRect().top;
      if (old === undefined || Math.abs(delta) > row.offsetHeight * 3) motion(row, [{ opacity: .45 }, { opacity: 1 }], 260);
      else if (delta) motion(row, [{ transform: `translateY(${delta}px)` }, { transform: 'translateY(0px)' }], 360);
    });
    const direction = ascending ? 'ascending' : 'descending';
    table.querySelectorAll('[data-round]').forEach(button => {
      const active = Number(button.dataset.round) === round, th = button.parentElement;
      if (active) th.setAttribute('aria-sort', direction);
      else th.removeAttribute('aria-sort');
    });
    $('#metric').value = String(round);
    $('#metric').closest('th').setAttribute('aria-sort', direction);
    $('#reverse').setAttribute('aria-label', ascending ? t('Highest scores first', '从高到低排序') : t('Lowest scores first', '从低到高排序'));
    table.dataset.order = direction;
    const more = $('#more-models');
    more.setAttribute('aria-expanded', expanded);
    more.innerHTML = (expanded ? t('Show fewer', '收起榜单') : t(`Show all ${rank.length} configurations`, `查看全部 ${rank.length} 个配置`)) + icon('down');
  }

  function evaluation() {
    const methods = zh ? [
      ['文件与工程验证', '缺少文件、格式不符，或工程重渲染无法复现母版，都可能使整题得零分。基础设施故障导致的缺分不计入均分。'],
      ['客观测量', '33 道题完全由程序计分。例如，用波形互相关测量声画同步误差，用音符起音 F1 分数衡量转谱准确度。'],
      ['感知评价', '根据任务标准逐项判断听感和画面质量。例如，修复后的鼓声能否保留原录音的音色和空间感。']
    ] : [
      ['File and project checks', 'A missing file, an invalid format or a project that fails to reproduce the master can bring the score to zero. Infrastructure failures are excluded from the mean.'],
      ['Objective measurements', 'Code alone scores 33 tasks. Waveform correlation measures timing offsets, for example, while note onset F1 measures transcription accuracy.'],
      ['Perceptual review', 'Task-specific criteria cover qualities such as how closely a repaired drum hit matches the tone and room acoustics of the original recording.']
    ];
    return `<section class="wrap block paired" id="evaluation">
      <div><h2>${t('Evaluation', '评测方法')}</h2>
      <p>${t('Each task requires both sound and picture. Agents have up to five hours in the same GPU environment, with professional media tools and 24 local specialist models.', '每道题都需要结合声音和画面才能完成。智能体在统一的 GPU 环境中使用专业音视频软件和 24 个本地专家模型，每题限时五小时。')}</p></div>
      <div class="method">${methods.map(([h, p]) => `<article><h3>${h}</h3><p>${p}</p></article>`).join('')}</div>
    </section>`;
  }

  const copyLabel = () => icon('copy') + t('Copy BibTeX', '复制 BibTeX');
  function citation() {
    return `<section class="wrap block paired" id="citation">
      <div><h2>${t('Citation', '引用')}</h2>
        <div class="links"><button id="copy" aria-live="polite">${copyLabel()}</button><a href="OmniALE.bib" download="OmniALE.bib">${icon('download')}${t('Download .bib', '下载 .bib')}</a></div>
      </div>
      <pre><code id="bibtex" lang="en">${esc(bib).replace(/(  author = |  url    = )/g, '<span class="bib-field">$1</span>')}</code></pre>
    </section>`;
  }

  let feedback;
  async function copyBib(button) {
    const code = $('#bibtex');
    let copied = false;
    try { await navigator.clipboard.writeText(code.textContent); copied = true; } catch {
      const selection = getSelection(), range = document.createRange();
      const source = document.createElement('pre');
      source.textContent = bib;
      source.style.cssText = 'position:fixed;top:0;left:-9999px;white-space:pre;user-select:text';
      body.append(source);
      range.selectNodeContents(source); selection.removeAllRanges(); selection.addRange(range);
      try { copied = document.execCommand('copy'); } catch {}
      selection.removeAllRanges(); source.remove();
      if (!copied) { range.selectNodeContents(code); selection.addRange(range); }
    }
    if (!button.isConnected) return;
    button.innerHTML = copied ? icon('check') + t('Copied', '已复制') : t('Selected · Copy manually', '已选中，请手动复制');
    clearTimeout(feedback);
    feedback = setTimeout(() => { button.innerHTML = copyLabel(); }, 2400);
  }

  function footer() {
    return `<footer class="wrap">${brand(false)}<div class="credits">NJU-LINK Lab &amp; Alibaba Token Hub</div>
      <div class="links"><a href="${pageLink('terms.html')}">${t('Data use', '数据使用说明')}</a></div>
      <a href="#top" aria-label="${t('Back to top', '回到顶部')}">${icon('up')}</a></footer>`;
  }

  /* ======================== 88-TASK EXAMPLES PAGE (PLATES / INDEX LIST / BY DOMAIN) ======================== */
  function taskSummaryStats(a, roundFilter) {
    const matrix = taskScoresMap[a.id] || [];
    const ri = Number(roundFilter) > 0 ? Number(roundFilter) - 1 : -1;
    const vals = ri < 0
      ? matrix.map(r => meanOf(r)).filter(Number.isFinite)
      : matrix.map(r => r[ri]).filter(Number.isFinite);
    return {
      ri,
      vals,
      hi: vals.length ? Math.max(...vals) : null,
      lo: vals.length ? Math.min(...vals) : null
    };
  }

  function roundScopeLabel(ri) {
    if (ri < 0) return t('All rounds', '三轮均分');
    return t('Round ' + (ri + 1), '第 ' + (ri + 1) + ' 轮');
  }

  function tracesPage() {
    return `${header()}<main class="wrap library-content traces-content">${research.section(true)}</main>`;
  }

  function tasksPage() {
    const domainEntries = Object.entries(domains).sort((a, b) => Number(a[0]) - Number(b[0]));
    return `<div id="top">${header()}</div>
    <main class="wrap library-content">
      <div class="library-head">
        <h1>${t('Task examples', '任务示例')}</h1>
        <p class="library-sub">${t(
          'All 88 audiovisual tasks across 8 domains · Open any plate to inspect deliverables and all 17 configurations’ per-round Gemini Helium (HIGH) scores.',
          '全部 88 道专业音视频任务，覆盖 8 个领域 · 点击任意图版可查看完整要求及 17 种配置各轮得分（Gemini Helium HIGH 裁判）。'
        )}</p>
      </div>
      <div class="gallery-toolbar">
        <div class="toolbar-top">
          <div class="search-and-select">
            <label class="search-field">${icon('search')}<input id="query" type="search" autocomplete="off" placeholder="${t('Search title, ID, or domain…', '搜索任务名称、题号或领域…')}" aria-label="${t('Search title, ID, or domain', '搜索任务名称、题号或领域')}" value="${esc(filter)}"></label>
            <select id="coverage" class="select-editorial" aria-label="${t('Round filter', '轮次筛选')}">
              <option value="" ${coverage === '' ? 'selected' : ''}>${t(`All coverage (${allTasks.length})`, `全部轮次 (${allTasks.length})`)}</option>
              <option value="1" ${coverage === '1' ? 'selected' : ''}>${t('Round 1 scores', '第一轮得分')}</option>
              <option value="2" ${coverage === '2' ? 'selected' : ''}>${t('Round 2 scores', '第二轮得分')}</option>
              <option value="3" ${coverage === '3' ? 'selected' : ''}>${t('Round 3 scores', '第三轮得分')}</option>
            </select>
          </div>
          <div class="toolbar-right">
            <div class="seg-switch" id="views" role="group" aria-label="${t('Gallery view mode', '图录视图模式')}">
              <button type="button" data-view="grid" aria-pressed="${galleryMode === 'grid'}">${t('Plates', '图版网格')}</button>
              <button type="button" data-view="list" aria-pressed="${galleryMode === 'list'}">${t('Index List', '索引列表')}</button>
              <button type="button" data-view="split" aria-pressed="${galleryMode === 'split'}">${t('By Domain', '领域分组')}</button>
            </div>
          </div>
        </div>
        <div class="toolbar-domains" id="chips" role="group" aria-label="${t('Filter by domain', '按领域筛选')}">
          <button type="button" class="domain-chip" data-domain="" aria-pressed="${domain === ''}"><span>${t('All Domains', '全部领域')}</span><span class="chip-cnt">${allTasks.length}</span></button>
          ${domainEntries.map(([k, v]) => {
            const cnt = allTasks.filter(a => String(a.domain) === k).length;
            return `<button type="button" class="domain-chip" data-domain="${k}" aria-pressed="${domain === k}"><span class="chip-roman">${ROMAN[k]}</span><span>${esc(v[+zh])}</span><span class="chip-cnt">${cnt}</span></button>`;
          }).join('')}
        </div>
      </div>
      <div class="gallery-meta-row"><div id="count" aria-live="polite"></div></div>
      <div id="gallery" class="${galleryMode}"></div>
      <div id="empty" class="empty-state" hidden>
        <p>${t('No catalogued tasks match the current filter.', '当前筛选条件下暂无匹配任务。')}</p>
        <button id="reset" class="btn secondary" type="button">${t('Reset all filters', '重置全部筛选')}</button>
      </div>
    </main>`;
  }

  function fillGrid() {
    const q = filter.trim().toLowerCase();
    selectedPool = allTasks.filter(a =>
      (!domain || String(a.domain) === domain) &&
      (!q || [a.id, plateNo(a), ...a.name, ...a.desc, ...domains[a.domain]].join(' ').toLowerCase().includes(q))
    );
    const galleryEl = $('#gallery');
    const emptyEl = $('#empty');
    emptyEl.hidden = selectedPool.length !== 0;
    $('#chips').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.domain === domain)));
    $('#views').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === galleryMode)));
    $('#count').textContent = selectedPool.length + t(` of ${allTasks.length} finalized plates`, ` / ${allTasks.length} 道正式任务`);
    galleryEl.className = galleryMode;

    if (!selectedPool.length) {
      galleryEl.innerHTML = '';
      return;
    }

    if (galleryMode === 'split') {
      const domainEntries = Object.entries(domains).sort((a, b) => Number(a[0]) - Number(b[0]));
      galleryEl.innerHTML = domainEntries.map(([id, n]) => {
        const group = selectedPool.filter(a => String(a.domain) === id);
        if (!group.length) return '';
        return `<details class="split-group" open>
          <summary><span class="split-meta"><span class="split-roman">${ROMAN[id]}</span><span>${esc(n[+zh])}</span></span><span class="split-meta"><span class="split-cnt">${group.length}${t(' plates', ' 题')}</span>${icon('down')}</span></summary>
          ${group.map(a => {
            const st = taskSummaryStats(a, coverage);
            return `<a class="split-item" href="#task/${esc(a.id)}">
              <span class="split-item-left"><span class="list-no">${plateNo(a)}</span><span>${esc(a.name[+zh])}<small class="task-key">${esc(a.id)}</small></span></span>
              <span class="split-item-score"><span>${fmt(st.hi)}</span>${icon('right')}</span>
            </a>`;
          }).join('')}
        </details>`;
      }).join('');
      return;
    }

    if (galleryMode === 'list') {
      galleryEl.innerHTML = selectedPool.map(a => {
        const st = taskSummaryStats(a, coverage);
        const scoreHtml = Number.isFinite(st.hi)
          ? `<strong>${fmt(st.hi)}</strong><small>${fmt(st.lo)}–${fmt(st.hi)}</small>`
          : '<small>—</small>';
        return `<a class="list-row" href="#task/${esc(a.id)}">
          <span class="list-no">${plateNo(a)}</span>
          <div class="list-main"><b class="ink-sweep">${esc(a.name[+zh])}</b><small class="task-key">${esc(a.id)}</small><p>${esc(a.desc[+zh])}</p></div>
          <span class="list-dom">${ROMAN[a.domain]} · ${esc(domains[a.domain][+zh])}</span>
          <span class="list-score">${scoreHtml}</span>
          ${icon('right')}
        </a>`;
      }).join('');
      return;
    }

    galleryEl.innerHTML = selectedPool.map((a, i) => {
      const st = taskSummaryStats(a, coverage);
      const domName = domains[a.domain][+zh];
      const fileLabel = a.files && a.files.length ? a.files.slice(0, 3).join(' · ') : t('Verified AV Deliverable', '专业音视频交付物');
      const rangeStr = Number.isFinite(st.hi)
        ? `${t('RANGE ', '区间 ')}${fmt(st.lo)}–${fmt(st.hi)} · ${st.vals.length}${t(' CONFIGS', ' 种配置')}`
        : t('No reported scores', '无公开成绩');

      const footerHtml = Number.isFinite(st.hi)
        ? `<div class="plate-stat-line"><span>${roundScopeLabel(st.ri)} · ${st.vals.length}${t(' models', ' 个配置')}</span><span><strong>${fmt(st.hi)}</strong> ${st.ri < 0 ? t('best mean', '最高均分') : t('max', '最高分')}</span></div>
           <div class="plate-spread" title="${esc(t('Score range: ', '分数范围：') + fmt(st.lo) + ' – ' + fmt(st.hi))}"><i style="left:${st.lo}%;width:${Math.max(0.5, st.hi - st.lo)}%"></i></div>`
        : `<div class="plate-stat-line"><span>${t('No reported scores', '无公开成绩')}</span></div>`;

      return `<a class="plate-card" href="#task/${esc(a.id)}">
        <div class="plate-head">
          <span class="plate-no">${plateNo(a)}</span>
          <span class="plate-cat">${icon(DOMAIN_ICON[a.domain])}<span>${esc(domName)}</span></span>
        </div>
        <div class="plate-stage">
          <div class="plate-img-wrap">
            <img alt="${esc(a.name[+zh])}" loading="${i < 6 ? 'eager' : 'lazy'}" width="640" height="360" src="covers/${esc(a.id)}.webp">
            <div class="plate-av-overlay">
              <div class="av-overlay-row"><span class="av-overlay-accent">${esc(rangeStr)}</span></div>
              <div class="av-overlay-row muted"><span>${t('OUT: ', '交付：')}${esc(fileLabel)}</span></div>
            </div>
          </div>
        </div>
        <div class="plate-body">
          <h3 class="plate-title"><span class="ink-sweep">${esc(a.name[+zh])}</span></h3>
          <small class="task-key">${esc(a.id)}</small>
          <p class="plate-excerpt">${esc(a.desc[+zh])}</p>
          <div class="plate-footer">${footerHtml}</div>
        </div>
      </a>`;
    }).join('');
  }

  /* ======================== SHARED RIGHT-HAND SLIDE-OVER DOSSIER DRAWER ======================== */
  const clipCredits = {
    film_dialogue_reconstruction: ['Tears of Steel', '(CC) Blender Foundation | mango.blender.org', 'https://mango.blender.org/', '3.0'],
    character_rigging_and_animation: ['Caminandes 3: Llamigos', 'Blender Institute / Blender Studio', 'https://studio.blender.org/projects/caminandes-3/', '4.0'],
    action_scene_foley: ['Charge', '© 2022 Blender Foundation / Blender Studio', 'https://studio.blender.org/projects/charge/', '4.0'],
    heavy_mech_animation_and_foley: ['Robot Police Unit (animated)', 'Jungle Jim', 'https://sketchfab.com/3d-models/robot-police-unit-animated-36bc284bf5b84a6597db8f6db053c095', '4.0'],
    locked_picture_music_editing: ['Glass Half', 'Blender Institute / Blender Studio', 'https://studio.blender.org/projects/glass-half/', '4.0'],
    multiview_animation_and_foley: ['phoenix bird', 'NORBERTO-3D', 'https://sketchfab.com/3d-models/phoenix-bird-844ba0cf144a413ea92c779f18912042', '4.0'],
    animated_film_av_restoration: ['Spring', 'Blender Animation Studio', 'https://studio.blender.org/projects/spring/', '4.0'],
    ensemble_dialogue_animation: ['Sprite Fright', '(CC) Blender Foundation | studio.blender.org', 'https://studio.blender.org/projects/sprite-fright/pages/about/', '1.0'],
    animation_audio_description: ['Sprite Fright', '(CC) Blender Foundation | studio.blender.org', 'https://studio.blender.org/projects/sprite-fright/pages/about/', '1.0']
  };

  function creditHtml(taskId) {
    if (taskId === 'offscreen_multicam_forensics' || taskId === 'training_kitchen_acoustic_timeline') {
      return `<div class="clip-credit"><a href="${pageLink('terms.html')}#credits">CMU Multi-Modal Activity Database</a> · De la Torre et al., 2009</div>`;
    }
    const info = clipCredits[taskId];
    if (!info) return '';
    const [name, creator, url, version] = info;
    return `<div class="clip-credit">${t('Excerpt from', '选自')} <a href="${url}" target="_blank" rel="noopener">${name}</a> · ${creator} · <a href="https://creativecommons.org/licenses/by/${version}/" target="_blank" rel="noopener">CC BY ${version}</a></div>`;
  }

  function renderTaskScores(a) {
    const box = $('#taskScores');
    if (!box) return;
    const matrix = taskScoresMap[a.id] || [];
    const rows = allModels.map((m, idx) => {
      const rounds = matrix[idx] || [null, null, null];
      return { m, rounds, avg: meanOf(rounds), overallRank: idx };
    });
    if (matrixSort === 'task') {
      rows.sort((x, y) => (y.avg ?? -1) - (x.avg ?? -1) || x.overallRank - y.overallRank);
    } else {
      rows.sort((x, y) => x.overallRank - y.overallRank);
    }
    const maxPerRound = [0, 1, 2].map(ri => {
      const vs = rows.map(r => r.rounds[ri]).filter(Number.isFinite);
      return vs.length ? Math.max(...vs) : -1;
    });
    const bestAvg = Math.max(...rows.map(r => r.avg).filter(Number.isFinite), -1);
    const traceBase = mode === 'traces' ? '' : tracesPageLink();

    const renderCell = (m, val, ri) => {
      const hasVal = Number.isFinite(val);
      const isTop = hasVal && maxPerRound[ri] >= 0 && Math.abs(val - maxPerRound[ri]) < 1e-4;
      const bar = hasVal ? `<span class="bar" style="width:${Math.min(100, Math.max(0, val))}%"></span>` : '';
      const labelTxt = hasVal ? `<b>${fmt(val)}</b>` : '—';
      if (m.traceSlug) {
        const href = `${traceBase}#trajectories/${a.id}/${m.traceSlug}/${ri + 1}`;
        const aria = `${m.name} ${t('Round ' + (ri + 1), '第 ' + (ri + 1) + ' 轮')} ${hasVal ? fmt(val) : '—'} · ${t('View trajectory', '查看轨迹')}`;
        return `<td class="${hasVal ? 'number' : 'missing'}${isTop ? ' is-top' : ''}" title="${esc(aria)}">${bar}<a class="traj-link" href="${esc(href)}" data-traj="${esc(`${a.id}/${m.traceSlug}/${ri + 1}`)}" aria-label="${esc(aria)}"><span class="traj-dot" aria-hidden="true"></span>${labelTxt}</a></td>`;
      }
      if (!hasVal) return `<td class="missing" title="${esc(t('Unscored slot', '该轮未计分'))}">—</td>`;
      return `<td class="number${isTop ? ' is-top' : ''}" title="${val}">${bar}${labelTxt}</td>`;
    };

    box.innerHTML = `
      <p class="matrix-fine">${t(
        'Gemini Helium (HIGH) scores across all 17 configurations. “—” indicates an unscored run excluded from means. Underlined cells open public execution trajectories.',
        '全部 17 种配置的 Gemini Helium（HIGH）各轮得分。“—”表示该轮未计分且不计入均分。带下划线的分数可点击直达公开运行轨迹。'
      )}</p>
      <div class="compare-wrap">
        <table class="compare" aria-label="${esc(t('Per-model per-round scores', '各模型各轮得分'))}">
          <thead><tr>
            <th scope="col">${t('Model & Harness', '模型与框架')}</th>
            <th scope="col" class="eff-col">${t('Effort', '思考强度')}</th>
            <th scope="col">R1</th>
            <th scope="col">R2</th>
            <th scope="col">R3</th>
            <th scope="col">${t('Mean', '均分')}</th>
          </tr></thead>
          <tbody>${rows.map(({ m, rounds, avg }) => {
            const isLeader = Number.isFinite(avg) && bestAvg >= 0 && Math.abs(avg - bestAvg) < 1e-4;
            return `<tr class="${isLeader ? 'is-leader' : ''}">
              <td><div class="m-cell"><img src="assets/vendors/${esc(m.vendorKey)}.png" alt="" loading="lazy"><div class="m-info"><span class="m-name">${esc(m.name)}</span><span class="m-harness">${esc(m.harness)}<span class="m-eff-inline"> · ${formatEffort(m.effort)}</span></span></div></div></td>
              <td class="eff-col">${formatEffort(m.effort)}</td>
              ${rounds.map((v, ri) => renderCell(m, v, ri)).join('')}
              <td class="mean-col">${fmt(avg)}</td>
            </tr>`;
          }).join('')}</tbody>
        </table>
      </div>
      <p class="matrix-provenance">${t(
        'Source: OmniALE-Helium-scores.csv (Gemini Helium, HIGH). <sup>*</sup> Binary reasoning toggle for MiMo-V2.6-Pro.',
        '数据来源：OmniALE-Helium-scores.csv（Gemini Helium, HIGH）。<sup>*</sup> MiMo-V2.6-Pro 仅提供开关模式。'
      )}</p>`;
  }

  function showTask() {
    if (!location.hash.startsWith('#task/')) {
      if (openTaskId) hideDrawerDom();
      return;
    }
    const rawKey = location.hash.slice(6);
    const a = findTask(rawKey);
    if (!a) {
      if (openTaskId) hideDrawerDom();
      return;
    }
    openTaskId = a.id;
    const pool = (mode === 'library' && selectedPool.includes(a)) ? selectedPool : allTasks;
    const at = pool.indexOf(a);
    const domName = domains[a.domain][+zh];
    const altLang = 1 - Number(zh);
    const traceBase = mode === 'traces' ? '' : tracesPageLink();
    const traceUrl = `${traceBase}#trajectories/${a.id}/gpt-6.3-astra/1`;

    $('#dossierTopbar').innerHTML = `
      <div class="dossier-crumb">
        <span class="crumb-no">${t('DOSSIER · ', '档案 · ')}${plateNo(a)}</span>
        <span class="crumb-sep">/</span>
        <span class="crumb-dom">${ROMAN[a.domain]} · ${esc(domName)}</span>
      </div>
      <div class="dossier-nav-btns">
        <button type="button" class="dossier-icon-btn" data-move="-1" title="${esc(t('Previous task', '上一题'))}" aria-label="${esc(t('Previous task', '上一题'))}" ${pool.length < 2 ? 'disabled' : ''}>${icon('chevLeft')}</button>
        <button type="button" class="dossier-icon-btn" data-move="1" title="${esc(t('Next task', '下一题'))}" aria-label="${esc(t('Next task', '下一题'))}" ${pool.length < 2 ? 'disabled' : ''}>${icon('chevRight')}</button>
        ${languageButton(true)}
        <button type="button" class="dossier-icon-btn" data-move="0" title="${esc(t('Close dossier (Esc)', '关闭档案 (Esc)'))}" aria-label="${esc(t('Close', '关闭'))}">${icon('close')}<span class="esc-txt">ESC</span></button>
      </div>`;

    const filesHtml = a.files && a.files.length
      ? `<div class="dossier-files">${a.files.map(f => `<span class="file-pill">${esc(f)}</span>`).join('')}</div>`
      : `<span class="matrix-fine">${t('Playable / domain-specific deliverable', '按题面约定的专业交付物')}</span>`;

    const scrollBox = $('#dossierScroll');
    scrollBox.innerHTML = `
      <div class="dossier-header">
        <div class="dossier-badges">
          <span class="dossier-tag accent">${esc(a.iface)}</span>
          <span class="dossier-tag">${ROMAN[a.domain]} · ${esc(domName)}</span>
          <span class="dossier-tag">${a.inputs} ${t('inputs', '个输入文件')}</span>
        </div>
        <h2 class="dossier-title" id="dossierTitle">${esc(a.name[+zh])}</h2>
        <div class="dossier-id">${plateNo(a)} · ID: ${esc(a.id)}</div>
      </div>
      <div class="dossier-plate">
        <img src="covers/${esc(a.id)}.webp" width="640" height="360" alt="${esc(a.name[+zh])}">
      </div>
      <div class="dossier-brief">
        <p class="dossier-brief-main">${esc(a.desc[+zh])}</p>
        <div class="dossier-brief-alt"><small>${altLang ? '中文摘要 · BILINGUAL ARCHIVE' : 'ENGLISH BRIEF · BILINGUAL ARCHIVE'}</small>${esc(a.name[altLang])} — ${esc(a.desc[altLang])}</div>
      </div>
      <div class="dossier-meta-grid">
        <div class="dossier-meta-cell"><span class="dossier-meta-label">${t('Selected Deliverables', '交付示例文件')}</span>${filesHtml}</div>
        <div class="dossier-meta-cell"><span class="dossier-meta-label">${t('Execution traces', '运行记录')}</span>
          <a class="link-editorial" href="${esc(traceUrl)}" data-traj="${esc(`${a.id}/gpt-6.3-astra/1`)}">${t('View trajectories', '查看运行轨迹')}${icon('right')}</a>
        </div>
      </div>
      ${a.goals ? `<details class="dossier-prompt"><summary><span>${t('Task objectives', '任务要求（英文）')}</span>${icon('down')}</summary><div class="prompt-body">${esc(a.goals)}</div></details>` : ''}
      <div class="matrix-head">
        <h3>${t('Per-Model Score Matrix', '各模型各轮得分')}</h3>
        <div class="matrix-sort" role="group" aria-label="${t('Sort scores', '排序方式')}">
          <button type="button" data-msort="task" aria-pressed="${matrixSort === 'task'}">${t('By task mean', '按本题均分')}</button>
          <button type="button" data-msort="overall" aria-pressed="${matrixSort === 'overall'}">${t('By overall rank', '按总榜排名')}</button>
        </div>
      </div>
      <div id="taskScores"></div>
      ${creditHtml(a.id)}`;

    renderTaskScores(a);

    $('#dossierTopbar').querySelectorAll('[data-move]').forEach(b => {
      b.onclick = () => {
        const step = Number(b.dataset.move);
        if (!step) { closeTask(); return; }
        const nextTask = pool[(at + step + pool.length) % pool.length];
        history.replaceState(history.state, '', '#task/' + nextTask.id);
        showTask();
      };
    });

    const wasOpen = !backdrop.hidden;
    backdrop.hidden = false;
    body.classList.add('drawer-open');
    if (!wasOpen) requestAnimationFrame(() => backdrop.classList.add('is-open'));
    else backdrop.classList.add('is-open');
    scrollBox.scrollTop = 0;
    document.title = `${a.name[+zh]} · OmniALE`;
  }

  function hideDrawerDom() {
    openTaskId = null;
    backdrop.classList.remove('is-open');
    body.classList.remove('drawer-open');
    if (reduced.matches) backdrop.hidden = true;
    else setTimeout(() => { if (!openTaskId) backdrop.hidden = true; }, 280);
    document.title = (mode === 'library' ? t('Task examples · ', '任务示例 · ') : mode === 'traces' ? t('Agent trajectories · ', '运行轨迹 · ') : '') + 'OmniALE — Omni Agents’ Last Exam';
    if (previousFocus?.isConnected) {
      previousFocus.focus({ preventScroll: true });
      previousFocus = null;
    }
  }

  function closeTask() {
    if (!openTaskId && backdrop.hidden) return;
    if (history.state?.taskOpen) history.back();
    else {
      history.replaceState(null, '', location.href.split('#')[0]);
      hideDrawerDom();
    }
  }

  backdrop.addEventListener('click', e => {
    if (e.target === backdrop) closeTask();
  });

  window.addEventListener('hashchange', () => {
    if (!inner && location.hash === '#tasks') {
      location.replace('tasks.html' + (zh ? '?lang=zh' : ''));
      return;
    }
    if (!inner && (location.hash === '#trajectories' || location.hash.startsWith('#trajectories/'))) {
      location.replace('trajectories.html' + (zh ? '?lang=zh' : '') + location.hash);
      return;
    }
    showTask();
    if (mode === 'traces') research.route();
  });

  function moveScene(dir) {
    slide = (slide + dir + scenes.length) % scenes.length;
    document.querySelectorAll('.background img').forEach((img, i) => img.classList.toggle('visible', slide === i));
    $('.scene-name').innerHTML = sceneCaption();
  }

  function setMenu(state) {
    const btn = $('.nav-toggle');
    btn.setAttribute('aria-expanded', state);
    btn.innerHTML = icon(state ? 'close' : 'menu');
    $('#nav').setAttribute('aria-expanded', state);
    $('#nav').classList.toggle('opened', state);
  }

  let disconnect = () => {};
  function render(translating = false) {
    const anchor = translating && !inner && [...document.querySelectorAll('main > section.block')].reverse()
      .find(el => el.getBoundingClientRect().top < innerHeight * .4);
    const offset = anchor ? anchor.getBoundingClientRect().top : 0;
    const wasDrawerOpen = Boolean(openTaskId);
    const drawerScroll = $('#dossierScroll')?.scrollTop || 0;
    const promptWasOpen = $('.dossier-prompt')?.open;
    const curationOpen = $('.curation')?.open;

    disconnect();
    research.remember();
    document.documentElement.lang = zh ? 'zh-CN' : 'en';
    document.title = (mode === 'library' ? t('Task examples · ', '任务示例 · ') : mode === 'traces' ? t('Agent trajectories · ', '运行轨迹 · ') : '') + 'OmniALE — Omni Agents’ Last Exam';
    const sections = inner ? '' : facts() + research.statistics() + evaluation() + leaderboard() + showcase() + citation();

    if (translating && $('.panorama')) {
      $('.topbar').outerHTML = header();
      $('.intro').outerHTML = intro();
      document.querySelectorAll('.frame').forEach(el => el.querySelector('span').innerHTML = featuredTitle(+el.dataset.task) + ' ' + icon('upRight'));
      $('.panorama').setAttribute('aria-label', t('Task videos', '任务视频'));
      $('.reel-nav .arrows').outerHTML = controls('reel');
      const existingWall = $('#task-wall');
      document.querySelectorAll('main > :not(.cover)').forEach(el => el.remove());
      $('main').insertAdjacentHTML('beforeend', sections);
      $('#task-wall').replaceWith(existingWall);
      existingWall.querySelectorAll('.print span').forEach((el, i) => {
        const [, en, cn] = wallState.chosen[i];
        el.innerHTML = t(en, cn) + icon('upRight');
      });
      $('footer').outerHTML = footer();
    } else {
      const contents = mode === 'library' ? tasksPage() : mode === 'traces' ? tracesPage() : `<main>${cover()}${sections}</main>`;
      $('#root').innerHTML = contents + footer();
    }

    if (mode === 'library') fillGrid();
    if (mode === 'traces') {
      research.init(translating);
    }
    if (!inner) {
      fillTable();
      research.init(translating);
      if (curationOpen) $('.curation').open = true;
    }
    showTask();
    if (wasDrawerOpen && openTaskId) {
      if (promptWasOpen && $('.dossier-prompt')) $('.dossier-prompt').open = true;
      $('#dossierScroll').scrollTop = drawerScroll;
    }
    if (translating) $(openTaskId ? '#task-language' : '#language')?.focus({ preventScroll: true });
    if (anchor) {
      const next = document.getElementById(anchor.id);
      if (next) scrollBy({ top: next.getBoundingClientRect().top - offset, behavior: 'instant' });
    }
    disconnect = initMotion(translating);
  }

  function replaceUrl(state, href) {
    try { history.replaceState(state, '', href); }
    catch (error) { if (error.name !== 'SecurityError') throw error; }
  }

  function changeLanguage(value) {
    zh = value;
    const u = new URL(location.href);
    if (zh) u.searchParams.set('lang', 'zh'); else u.searchParams.delete('lang');
    replaceUrl(history.state, u.href);
    render(true);
  }

  window.addEventListener('popstate', () => {
    const url = new URL(location.href);
    if ((url.searchParams.get('lang') === 'zh') !== zh) {
      if (zh) url.searchParams.set('lang', 'zh'); else url.searchParams.delete('lang');
      replaceUrl(history.state, url.href);
    }
    showTask();
  });

  function updateFilter() {
    const u = new URL(location.href);
    for (const [k, v] of [['q', filter], ['domain', domain], ['round', coverage], ['view', galleryMode === 'grid' ? '' : galleryMode]]) {
      if (v) u.searchParams.set(k, v); else u.searchParams.delete(k);
    }
    replaceUrl(null, u.href);
    fillGrid();
  }

  document.addEventListener('input', e => {
    if (mode === 'library' && e.target.id === 'query') {
      filter = e.target.value;
      updateFilter();
    }
  });
  document.addEventListener('change', e => {
    if (e.target.id === 'metric') { round = Number(e.target.value); ascending = false; fillTable(true); }
    if (e.target.id === 'coverage') { coverage = e.target.value; updateFilter(); }
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if (openTaskId) { e.preventDefault(); closeTask(); return; }
      if ($('#nav')?.classList.contains('opened')) { setMenu(false); $('.nav-toggle').focus(); }
    }
  });

  document.addEventListener('click', e => {
    const trigger = e.target.closest('a,button');
    if ($('#nav')?.classList.contains('opened') && !trigger?.matches('.nav-toggle')) setMenu(false);
    if (!trigger) return;

    if (trigger.matches('a[href^="#task/"]') && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
      e.preventDefault();
      openTaskById(trigger.getAttribute('href').slice(6), trigger);
      return;
    }
    if (mode === 'traces' && trigger.dataset.traj && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
      e.preventDefault();
      const targetHash = '#trajectories/' + trigger.dataset.traj;
      hideDrawerDom();
      history.replaceState(null, '', targetHash);
      research.route();
      return;
    }
    if (trigger.matches('.nav-toggle')) setMenu(trigger.getAttribute('aria-expanded') !== 'true');
    if (trigger.hasAttribute('data-language')) changeLanguage(!zh);
    if (trigger.hasAttribute('data-round')) {
      const next = Number(trigger.dataset.round);
      ascending = round === next ? !ascending : false;
      round = next;
      fillTable(true);
    }
    if (trigger.id === 'reverse') { ascending = !ascending; fillTable(true); }
    if (trigger.id === 'copy') copyBib(trigger);
    if (trigger.id === 'more-models') {
      expanded = !expanded;
      fillTable();
      if (!expanded && $('#more-models').getBoundingClientRect().top < 0) {
        $('#results').scrollIntoView({ behavior: reduced.matches ? 'instant' : 'smooth' });
      }
    }
    if (trigger.dataset.msort && openTaskId) {
      matrixSort = trigger.dataset.msort;
      panel.querySelectorAll('[data-msort]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.msort === matrixSort)));
      const a = findTask(openTaskId);
      if (a) renderTaskScores(a);
    }
    if (mode === 'library' && trigger.hasAttribute('data-domain')) {
      domain = trigger.dataset.domain;
      updateFilter();
    }
    if (mode === 'library' && trigger.hasAttribute('data-view')) {
      galleryMode = trigger.dataset.view;
      updateFilter();
    }
    if (mode === 'library' && trigger.id === 'reset') {
      filter = ''; domain = ''; coverage = '';
      if ($('#query')) $('#query').value = '';
      if ($('#coverage')) $('#coverage').value = '';
      updateFilter();
      $('#query')?.focus();
    }
    if (trigger.dataset.area === 'scene') moveScene(Number(trigger.dataset.dir));
  });

  function initReel() {
    const host = $('.panorama'), toggle = $('#playback');
    const lanes = [...host.querySelectorAll('.reel')].map((strip, index) => {
      const frames = [...strip.children], count = frames.length;
      const wrap = x => x - count * Math.floor(x / count);
      const state = reels[index];
      const relative = i => wrap(i - state.center + count / 2) - count / 2;
      return { strip, frames, clips: frames.map(frame => frame.querySelector('video')), state, wrap, relative, visible: false, travel: null, glide: 0 };
    });
    const controller = new AbortController();
    const on = (el, type, fn, opts = {}) => el.addEventListener(type, fn, { signal: controller.signal, ...opts });
    let near = false, keyboard = false;
    let raf = 0, last = 0, velocity = 0, drag = null, rest = 0, suppressClick = false;
    const active = new Set();
    const inView = () => lanes.some(l => l.visible) && !document.hidden && !isDrawerOpen();
    const playing = () => inView() && !reelState.paused;
    const laneFor = el => lanes.find(l => l.strip.contains(el));
    function manage(clip, want) {
      if (!clip.hasAttribute('src') || want === active.has(clip)) return;
      if (!want) { active.delete(clip); clip.pause(); return; }
      active.add(clip);
      clip.muted = true;
      clip.play().catch(() => {
        if (clip.error && clip.hasAttribute('src')) { clip.removeAttribute('src'); clip.load(); }
      });
    }
    function paint() {
      const run = playing();
      for (const { state, frames, clips, relative, visible, origin, step, width, stripWidth, edge } of lanes) {
        frames.forEach((frame, i) => {
          const x = origin + relative(i) * step;
          frame.style.transform = 'translate3d(' + x.toFixed(3) + 'px,0,0)';
          manage(clips[i], run && visible && x + width > -edge && x < stripWidth + edge);
        });
      }
    }
    function wake() { if (!raf && inView()) raf = requestAnimationFrame(tick); }
    function refresh() {
      last = 0;
      if (!inView()) {
        cancelAnimationFrame(raf); raf = 0; velocity = 0;
        for (const l of lanes) { l.glide = 0; l.travel = null; }
      }
      paint(); wake();
    }
    function tick(now) {
      raf = 0;
      if (!inView()) return;
      const dt = last ? Math.min((now - last) / 1000, .05) : 1 / 60;
      last = now;
      const moving = playing() && !near && !keyboard && !drag;
      const auto = moving && now >= rest;
      const target = auto ? Math.min(19, lanes[0].step * .039) : 0;
      velocity += (target - velocity) * (1 - Math.exp(-dt / (auto ? .48 : .095)));
      if (velocity < .04 && !auto) velocity = 0;
      for (const l of lanes) {
        const { travel, state, step } = l;
        if (travel) {
          const u = Math.min(1, Math.max(0, (now - travel.start) / 545));
          state.center = travel.from + travel.span * (1 - (1 - u) ** 4);
          if (u === 1) l.travel = null;
        } else if (drag?.lane !== l) {
          state.center += (l.glide - state.speed * velocity) * dt / step;
          l.glide *= Math.exp(-dt / .19);
          if (Math.abs(l.glide) < 1) l.glide = 0;
        }
        if (!l.travel) state.center = l.wrap(state.center);
      }
      paint();
      if (moving || velocity || lanes.some(l => l.travel || l.glide)) wake();
      else last = 0;
    }
    function proximity() {
      const box = host.getBoundingClientRect(), y = reelState.mouseY;
      const close = y !== null && y >= box.top - 32 && y <= box.bottom + 32;
      if (close !== near) { near = close; wake(); }
    }
    function resize() {
      for (const lane of lanes) {
        const { strip, frames } = lane;
        const width = frames[0].getBoundingClientRect().width, stripWidth = strip.clientWidth;
        const step = width + parseFloat(getComputedStyle(strip).columnGap);
        Object.assign(lane, { width, stripWidth, step, origin: (stripWidth - width) / 2, edge: Math.min(60, step * .14) });
      }
      proximity(); paint(); wake();
    }
    function manual() {
      velocity = 0; rest = performance.now() + 1800;
      for (const l of lanes) { l.glide = 0; l.travel = null; }
    }
    function travelBy(l, distance) {
      if (reduced.matches) l.state.center = l.wrap(l.state.center + distance);
      else l.travel = { from: l.state.center, span: distance, start: performance.now() };
    }
    function stepBy(dir) {
      const deltas = lanes.map(l => {
        const dest = l.travel ? l.travel.from + l.travel.span : l.state.center;
        return dest + dir - l.state.center;
      });
      manual(); lanes.forEach((l, i) => travelBy(l, deltas[i])); paint(); wake();
    }
    function updateToggle() {
      toggle.setAttribute('aria-label', reelState.paused ? t('Play videos', '播放视频') : t('Pause videos', '暂停视频'));
      toggle.innerHTML = icon(reelState.paused ? 'play' : 'pause');
      host.classList.toggle('paused', reelState.paused);
    }
    on(toggle, 'click', () => { manual(); reelState.paused = !reelState.paused; rest = 0; updateToggle(); refresh(); });
    on(host, 'click', e => { const arrow = e.target.closest('[data-dir]'); if (arrow) stepBy(Number(arrow.dataset.dir)); });
    on(host, 'focusin', e => {
      keyboard = e.target.matches(':focus-visible');
      if (!keyboard) return;
      const l = laneFor(e.target), i = l?.frames.indexOf(e.target);
      if (i >= 0 && Math.abs(l.relative(i)) * l.step > l.origin) { manual(); l.state.center = i; paint(); }
      wake();
    });
    on(host, 'focusout', () => { keyboard = false; wake(); });
    on(host, 'keydown', e => {
      const l = laneFor(e.target);
      if (l && ((l === lanes[0] && e.key === 'ArrowDown') || (l === lanes[1] && e.key === 'ArrowUp'))) {
        e.preventDefault(); manual();
        const other = lanes[1 - lanes.indexOf(l)];
        const offset = l.relative(l.frames.indexOf(e.target)) * l.step;
        const next = other.wrap(Math.round(other.state.center + offset / other.step));
        other.frames[next].focus({ preventScroll: true });
        return;
      }
      if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
      e.preventDefault();
      const dir = e.key === 'ArrowLeft' ? -1 : 1;
      if (!l) { stepBy(dir); return; }
      const next = l.wrap(l.frames.indexOf(e.target) + dir);
      l.frames[next].focus({ preventScroll: true });
      manual(); travelBy(l, l.relative(next)); paint(); wake();
    });
    on(host, 'pointerenter', e => { if (e.pointerType === 'mouse') { reelState.mouseY = e.clientY; proximity(); } });
    on(window, 'pointermove', e => { if (e.pointerType !== 'mouse' || reelState.mouseY === e.clientY) return; reelState.mouseY = e.clientY; proximity(); }, { passive: true });
    on(document.documentElement, 'pointerleave', () => { reelState.mouseY = null; proximity(); });
    on(window, 'scroll', () => { if (reelState.mouseY !== null) proximity(); }, { passive: true });
    on(host, 'dragstart', e => e.preventDefault());
    on(host, 'pointerdown', e => {
      const lane = laneFor(e.target);
      if (!lane || !e.isPrimary || e.button !== 0) return;
      manual(); suppressClick = false;
      drag = { lane, id: e.pointerId, x: e.clientX, y: e.clientY, time: e.timeStamp, speed: 0, moved: false };
    });
    on(window, 'pointermove', e => {
      if (!drag || drag.id !== e.pointerId) return;
      const dx = drag.x - e.clientX;
      if (!drag.moved) {
        if (Math.abs(dx) < 6 || Math.abs(dx) < Math.abs(e.clientY - drag.y)) return;
        drag.moved = true; drag.lane.strip.setPointerCapture(e.pointerId);
        drag.lane.strip.classList.add('dragging');
      }
      drag.lane.state.center = drag.lane.wrap(drag.lane.state.center + dx / drag.lane.step);
      drag.speed = .5 * drag.speed + .5 * dx * 1000 / Math.max(8, e.timeStamp - drag.time);
      drag.x = e.clientX; drag.time = e.timeStamp;
      paint();
    }, { passive: true });
    function release(e) {
      if (!drag || e.pointerId !== drag.id) return;
      drag.lane.strip.classList.remove('dragging');
      if (drag.moved) {
        suppressClick = true;
        if (e.type === 'pointerup' && !reduced.matches && e.timeStamp - drag.time < 90)
          drag.lane.glide = Math.max(-drag.lane.step * 3, Math.min(drag.lane.step * 3, drag.speed));
      }
      drag = null; rest = performance.now() + 1700; wake();
    }
    on(window, 'pointerup', release); on(window, 'pointercancel', release);
    on(host, 'click', e => { if (suppressClick && e.detail && laneFor(e.target)) { e.preventDefault(); e.stopPropagation(); suppressClick = false; } }, { capture: true });
    on(host, 'wheel', e => {
      const l = laneFor(e.target);
      if (!l || e.ctrlKey || Math.abs(e.deltaX) <= Math.abs(e.deltaY)) return;
      e.preventDefault(); manual();
      l.state.center = l.wrap(l.state.center + e.deltaX * (e.deltaMode === 1 ? 16 : 1) / l.step); paint(); wake();
    }, { passive: false });
    const view = new IntersectionObserver(entries => {
      for (const entry of entries) laneFor(entry.target).visible = entry.isIntersecting;
      proximity(); refresh();
    });
    const size = new ResizeObserver(resize);
    const modal = new MutationObserver(refresh);
    on(document, 'visibilitychange', refresh);
    on(window, 'pageshow', refresh);
    function stop() { for (const l of lanes) for (const clip of l.clips) manage(clip, false); }
    on(window, 'pagehide', stop);
    for (const { clips, strip } of lanes) {
      for (const clip of clips) on(clip, 'pause', () => { if (clip.paused) active.delete(clip); });
      view.observe(strip);
    }
    updateToggle(); resize(); for (const { strip } of lanes) size.observe(strip);
    modal.observe(body, { attributes: true, attributeFilter: ['class'] });
    return () => {
      controller.abort(); view.disconnect(); size.disconnect(); modal.disconnect();
      cancelAnimationFrame(raf); drag?.lane.strip.classList.remove('dragging'); stop();
    };
  }

  function initMotion(translating) {
    if (inner) return () => {};
    const dispose = $('.reel') ? initReel() : () => {}, stopWall = initWall();
    let observer;
    if (!reduced.matches && 'IntersectionObserver' in window) {
      observer = new IntersectionObserver(entries => {
        for (const { target, isIntersecting } of entries) {
          if (!isIntersecting) continue;
          observer.unobserve(target);
          motion(target, [{ transform: 'translateY(12px)', opacity: .72 }, { transform: 'none', opacity: 1 }], 500);
        }
      });
      document.querySelectorAll('.method article').forEach(el => {
        if (!translating || el.getBoundingClientRect().top > innerHeight) observer.observe(el);
      });
    }
    return () => { observer?.disconnect(); dispose(); stopWall(); };
  }

  reduced.addEventListener('change', () => {
    disconnect();
    wallState.paused = reelState.paused = reduced.matches;
    if (reduced.matches) document.getAnimations().forEach(a => a.cancel());
    disconnect = initMotion(true);
  });

  render();
  if (['#statistics', '#examples', '#results', '#evaluation', '#citation', '#trajectories'].includes(location.hash)) {
    requestAnimationFrame(() => $(location.hash)?.scrollIntoView({ behavior: 'instant' }));
  }
})();
