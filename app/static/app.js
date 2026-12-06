/* Single-page client: learner (course map, lesson player, review) + admin (intake, review editor). */
const $app = document.getElementById('app'), $modal = document.getElementById('modal-root');
let ME = null, APP = 'App';
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const KEYS = 'ABCDEFGH';

async function api(method, url, body, isForm) {
  const opt = {method, headers: {}};
  if (body !== undefined) { if (isForm) opt.body = body; else { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); } }
  const r = await fetch(url, opt);
  // Session expired while signed in: reset once and show the login page. When already signed out (ME === null,
  // e.g. render()'s own /api/me check) just throw, otherwise render() -> 401 -> render() loops forever and keeps
  // replacing the login form (inputs lose focus immediately).
  if (r.status === 401 && ME && !url.endsWith('/login')) { ME = null; location.hash = '#/'; render(); throw new Error('Signed out'); }
  const data = r.headers.get('content-type')?.includes('json') ? await r.json() : null;
  if (!r.ok) throw new Error(data?.detail ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : `Error ${r.status}`);
  return data;
}
const shuffle = a => { a = [...a]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
const bar = (p, thin) => `<div class="bar ${thin ? 'thin' : ''}"><i style="width:${p}%"></i></div>`;

function md(src) {
  const inline = t => esc(t).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/(^|\W)_(.+?)_(?=\W|$)/g, '$1<em>$2</em>');
  let out = '', list = null;
  const close = () => { if (list) { out += `</${list}>`; list = null; } };
  for (const raw of String(src || '').split('\n')) {
    const l = raw.trim();
    let m;
    if ((m = l.match(/^[-*•]\s+(.*)/))) { if (list !== 'ul') { close(); out += '<ul>'; list = 'ul'; } out += `<li>${inline(m[1])}</li>`; }
    else if ((m = l.match(/^\d+[.)]\s+(.*)/))) { if (list !== 'ol') { close(); out += '<ol>'; list = 'ol'; } out += `<li>${inline(m[1])}</li>`; }
    else if ((m = l.match(/^>\s?(.*)/))) { close(); out += `<div class="callout">${inline(m[1])}</div>`; }
    else if (l) { close(); out += `<p>${inline(l)}</p>`; }
    else close();
  }
  close();
  return `<div class="md">${out}</div>`;
}
// Callout box with a small-caps heading (e.g. HOW THIS COURSE WORKS, CAUTION, MEMORY ITEM).
const calloutHTML = (h, t) => t ? `<div class="callout">${h ? `<div class="ch">${esc(h)}</div>` : ''}${md(t).replace(/^<div class="md">|<\/div>$/g, '')}</div>` : '';
const citeHTML = c => c ? `<div class="cite">Source: ${esc(c.document)}${c.section ? ' · ' + esc(c.section) : ''} · page ${esc(c.page)}${c.url ? ` · <a href="${c.url}" target="_blank">open manual</a>` : ''}</div>` : '';

function figBox(f, {hotspots = [], highlights = [], extra = ''} = {}) {
  const pct = h => `left:${h.x * 100}%;top:${h.y * 100}%;width:${h.w * 100}%;height:${h.h * 100}%`;
  return `<div class="imgbox"><img src="${f.url}" alt="${esc(f.caption || 'Figure from page ' + f.page)}" draggable="false">
    ${highlights.map(h => `<div class="hl" style="${pct(h)}"></div>`).join('')}
    ${hotspots.map(h => `<div class="hs ${h.cls || ''}" style="${pct(h)}">${h.label ? `<span>${esc(h.label)}</span>` : ''}</div>`).join('')}${extra}</div>`;
}
function figureHTML(f, opts = {}) {
  if (!f) return '';
  return `<div class="fig" data-fig="${f.id}"><div class="tools"><button data-zoom>Zoom</button>${f.hotspots?.length && !opts.noExplore ? '<button data-explore>Explore</button>' : ''}</div>
    <div class="figinner">${figBox(f, opts)}</div></div><div class="muted" style="font-size:12px;font-family:var(--mono)">${esc(f.caption || '')} Figure: manual page ${f.page}</div>`;
}
function bindFigures(root, figs) {
  root.querySelectorAll('.fig').forEach(el => {
    const f = figs[el.dataset.fig]; if (!f) return;
    el.querySelector('[data-zoom]')?.addEventListener('click', () => lightbox(f));
    const ex = el.querySelector('[data-explore]');
    ex?.addEventListener('click', () => { const on = ex.classList.toggle('on'); ex.textContent = on ? 'Hide labels' : 'Explore'; el.querySelector('.figinner').innerHTML = figBox(f, {hotspots: on ? f.hotspots : []}); });
  });
}
function lightbox(f, opts = {}) {
  let z = 1;
  $modal.innerHTML = `<div class="lightbox"><div class="lbtools"><button class="btn sm" data-a="-">−</button><button class="btn sm" data-a="+">+</button>
    ${f.hotspots?.length ? '<button class="btn sm" data-a="l">Labels</button>' : ''}<button class="btn sm" data-a="x">Close</button></div><div class="lbview"><div class="imgbox" style="width:100%">${figBox(f, opts).replace(/^<div class="imgbox">|<\/div>$/g, '')}</div></div></div>`;
  const box = $modal.querySelector('.lbview .imgbox'); let labels = false;
  const apply = () => box.style.width = (100 * z) + '%';
  $modal.querySelector('.lbtools').onclick = e => {
    const a = e.target.dataset.a; if (!a) return;
    if (a === 'x') $modal.innerHTML = ''; if (a === '+') { z = Math.min(5, z * 1.4); apply(); } if (a === '-') { z = Math.max(1, z / 1.4); apply(); }
    if (a === 'l') { labels = !labels; box.innerHTML = figBox(f, {hotspots: labels ? f.hotspots : []}).replace(/^<div class="imgbox">|<\/div>$/g, ''); }
  };
  $modal.querySelector('.lbview').addEventListener('wheel', e => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); z = Math.min(5, Math.max(1, z * (e.deltaY < 0 ? 1.15 : 0.87))); apply(); } }, {passive: false});
}
function modal(html, onMount) {
  $modal.innerHTML = `<div class="modal"><div class="box">${html}</div></div>`;
  $modal.querySelector('.modal').addEventListener('click', e => { if (e.target.classList.contains('modal')) $modal.innerHTML = ''; });
  onMount?.($modal.querySelector('.box'));
}
function reportDialog(courseId, stepId) {
  modal(`<h2>Report a problem</h2><p class="muted">Describe what is wrong with this card or question (e.g. it doesn't match the manual).</p>
    <textarea id="rnote" style="font-family:inherit;font-size:16px"></textarea><p class="err" id="rerr"></p>
    <div class="row"><button class="btn" id="rc">Cancel</button><button class="btn primary grow" id="rs">Send report</button></div>`, box => {
    box.querySelector('#rc').onclick = () => $modal.innerHTML = '';
    box.querySelector('#rs').onclick = async () => {
      try { await api('POST', '/api/reports', {course_id: courseId, step_id: stepId, note: box.querySelector('#rnote').value}); box.innerHTML = '<h2>Thanks!</h2><p>The admin will review your report.</p><button class="btn" onclick="document.getElementById(\'modal-root\').innerHTML=\'\'">Close</button>'; }
      catch (e) { box.querySelector('#rerr').textContent = e.message; }
    };
  });
}

/* ---------------- shell ---------------- */
function nav(active) {
  return `<div class="topnav"><div class="brand"><div class="logo">${esc(APP[0] || 'A')}</div>${esc(APP)}</div><div class="grow"></div>
    <a href="#/" class="${active === 'home' ? 'on' : ''}">COURSES</a><a href="#/requests" class="${active === 'req' ? 'on' : ''}">REQUESTS</a>
    ${ME.role === 'admin' ? `<a href="#/admin/courses" class="${active === 'admin' ? 'on' : ''}">ADMIN</a>` : ''}<a href="#" id="logout">SIGN OUT</a></div>`;
}
function bindNav() { document.getElementById('logout').onclick = async e => { e.preventDefault(); await api('POST', '/api/logout'); ME = null; location.hash = '#/'; render(); }; }

async function render() {
  $modal.innerHTML = '';
  if (!ME) { try { ME = await api('GET', '/api/me'); APP = ME.app_name; } catch { ME = null; } }
  if (!ME) return loginView();
  document.title = APP;
  const parts = location.hash.replace(/^#\/?/, '').split('/');
  try {
    if (parts[0] === 'course') return await courseView(+parts[1]);
    if (parts[0] === 'lesson') return await playerView(await api('GET', `/api/lessons/${parts[1]}`));
    if (parts[0] === 'review') return await playerView(await api('GET', `/api/courses/${parts[1]}/missed`), true);
    if (parts[0] === 'requests') return await requestsView();
    if (parts[0] === 'admin' && ME.role === 'admin') return parts[1] === 'course' ? await editorView(+parts[2]) : parts[1] === 'select' ? await selectView(+parts[2]) : await adminView(parts[1] || 'courses');
    return await homeView();
  } catch (e) { $app.innerHTML = `${nav('')}<div class="wrap"><p class="err">${esc(e.message)}</p></div>`; bindNav(); }
}
window.addEventListener('hashchange', render);

async function loginView() {
  try { APP = (await api('GET', '/api/config')).app_name; } catch {}
  document.title = APP;
  $app.innerHTML = `<div class="login"><div class="logo">${esc(APP[0])}</div><h1 style="text-align:center">${esc(APP)}</h1>
    <p class="muted" style="text-align:center">Sign in with the account your administrator created for you.</p>
    <form id="lf"><label>Email</label><input name="email" type="email" autocomplete="username" required><label>Password</label>
    <input name="password" type="password" autocomplete="current-password" required><p class="err" id="lerr"></p>
    <button class="btn primary" style="width:100%">Sign in</button></form><p class="muted" style="font-size:13px;text-align:center">Forgot your password? Ask your administrator to reset it.</p></div>`;
  document.getElementById('lf').onsubmit = async e => {
    e.preventDefault(); const fd = new FormData(e.target);
    try { await api('POST', '/api/login', {email: fd.get('email'), password: fd.get('password')}); ME = null; location.hash = '#/'; render(); }
    catch (err) { document.getElementById('lerr').textContent = err.message; }
  };
}

async function homeView() {
  const courses = await api('GET', '/api/courses');
  $app.innerHTML = `${nav('home')}<div class="wrap"><div class="label">Your courses</div><h1>Aircraft courses</h1>
    ${courses.length ? courses.map(c => `<a href="#/course/${c.id}" style="text-decoration:none;color:inherit"><div class="card"><div class="label">${esc(c.short_code || c.model)}</div>
      <h2>${esc(c.title)}</h2><div class="row">${bar(c.progress)}<span class="counter">${c.progress}%</span></div></div></a>`).join('')
      : `<div class="card"><p>No courses are published yet.</p><p class="muted">You can <a href="#/requests">request an aircraft</a>; an administrator will build the course from its official manual.</p></div>`}</div>`;
  bindNav();
}

async function requestsView() {
  const reqs = await api('GET', '/api/requests');
  $app.innerHTML = `${nav('req')}<div class="wrap"><div class="label">Requests</div><h1>Request an aircraft</h1>
    <form class="card" id="rf"><div class="row"><div class="grow"><label>Make *</label><input name="make" required placeholder="e.g. Cessna"></div>
    <div class="grow"><label>Model *</label><input name="model" required placeholder="e.g. 172S"></div><div class="grow"><label>Variant</label><input name="variant"></div></div>
    <label>Notes</label><input name="notes" placeholder="Year, serial range, avionics…"><p class="err" id="rerr"></p><button class="btn primary">Submit request</button></form>
    <h2>My requests</h2><table><tr><th>Aircraft</th><th>Status</th><th>Submitted</th></tr>${reqs.map(r => `<tr><td>${esc([r.make, r.model, r.variant].join(' '))}</td>
    <td><span class="pill">${esc(r.status_label)}</span> ${r.status === 'published' && r.course_id ? `<a href="#/course/${r.course_id}">open</a>` : ''}</td><td>${new Date(r.created_at).toLocaleDateString()}</td></tr>`).join('') || '<tr><td colspan=3 class="muted">None yet</td></tr>'}</table></div>`;
  bindNav();
  document.getElementById('rf').onsubmit = async e => {
    e.preventDefault(); const fd = Object.fromEntries(new FormData(e.target));
    try { await api('POST', '/api/requests', fd); render(); } catch (err) { document.getElementById('rerr').textContent = err.message; }
  };
}

/* ---------------- course map ---------------- */
async function courseView(id) {
  const c = await api('GET', `/api/courses/${id}`);
  const offs = [0, 60, 90, 60, 0, -60, -90, -60];
  $app.innerHTML = `${nav('home')}<div class="wrap">${c.status !== 'published' ? '<p class="pill flag">DRAFT PREVIEW</p>' : ''}
    <div class="label">${esc(c.short_code)} · Course</div><h1>${esc(c.title)}</h1>
    <div class="card"><div class="row"><b>${c.progress}%</b><span class="muted">complete</span></div>${bar(c.progress)}
    <div class="row" style="margin-top:12px"><a class="btn sm ${c.missed ? 'primary' : ''}" href="#/review/${c.id}" style="text-decoration:none">Review missed questions (${c.missed})</a></div></div>
    ${c.units.map((u, ui) => `${u.group && u.group !== (c.units[ui - 1] || {}).group ? `<div class="stage-head"><div class="label">Stage ${[...new Set(c.units.slice(0, ui + 1).map(x => x.group).filter(Boolean))].length}</div><h2>${esc(u.group)}</h2></div>` : ''}<div class="unit-head"><div class="label">Unit ${ui + 1} · ${esc(u.category)}</div><h2>${esc(u.title)}</h2><div class="row">${bar(u.progress, 1)}<span class="counter">${u.progress}%</span></div></div>
      <div class="path">${u.lessons.map((l, i) => `<div class="node-wrap" style="transform:translateX(${offs[i % 8]}px)">
        <button class="node ${l.state} ${l.gen_state && l.gen_state !== 'generated' ? 'pending' : ''}" data-l="${l.id}" data-s="${l.state}" title="${esc(l.title)}">${l.state === 'completed' ? '✓' : l.kind === 'unit_test' ? '★' : '▶'}</button>
        <span>${esc(l.title)}${l.gen_state && l.gen_state !== 'generated' ? ` <small class="muted">(${esc(l.gen_state)})</small>` : ''}</span></div>`).join('')}</div>`).join('')}</div>`;
  bindNav();
  $app.querySelectorAll('.node').forEach(b => b.onclick = () => { location.hash = `#/lesson/${b.dataset.l}`; });
}

/* ---------------- lesson player ---------------- */
const QLABEL = {tf: 'True or false', single: 'Choose one', multi: 'Select all that apply', scenario: 'Scenario', match: 'Match the pairs', hotspot: 'Find it on the schematic'};

async function playerView(lesson, review = false) {
  const queue = lesson.steps.map(s => ({...s}));
  const figs = {};
  queue.forEach(s => { if (s.figure) figs[s.figure.id] = s.figure; });
  let i = 0, st = null, total = queue.length;
  const exit = () => location.hash = `#/course/${lesson.course_id}`;
  if (!queue.length) {
    $app.innerHTML = `<div class="player"><div class="pbody" style="text-align:center;padding-top:20vh"><h1>${review ? 'Nothing to review 🎉' : 'This lesson is empty'}</h1>
      <p class="muted">${review ? 'You have no missed questions in this course.' : ''}</p><button class="btn primary" id="bk">Back to course</button></div></div>`;
    document.getElementById('bk').onclick = exit; return;
  }
  function draw() {
    const s = queue[i];
    if (!st || st.id !== s.id || st.i !== i) st = {id: s.id, i, sel: [], order: s.options ? shuffle(s.options.map((_, k) => k)) : [], rorder: s.right ? shuffle(s.right.map((_, k) => k)) : [], pairs: {}, left: null, point: null, result: null};
    const done = st.result != null;
    const pct = Math.round(100 * i / total);
    let body = '';
    if (s.type === 'card') {
      body = `<div class="label">${esc(lesson.short_code)} · ${esc(lesson.category)}</div><h2>${esc(s.title)}</h2>${md(s.body)}${calloutHTML(s.callout_heading, s.callout)}${figureHTML(s.figure, {highlights: s.highlights || []})}${citeHTML(s.citation)}`;
    } else {
      const kicker = s.qtype === 'scenario' && s.scenario?.title ? `Scenario · ${s.scenario.title}` : (QLABEL[s.qtype] || 'Question');
      body = `<div class="label">${s.review ? '<span class="pill review">Review</span> ' : ''}${esc(kicker)}</div>`;
      if (s.qtype === 'scenario' && s.scenario) body += `<div class="scen"><div class="chips">${(s.scenario.facts || []).map(f => `<span class="chip">${esc(f[0])} <b>${esc(f[1])}</b></span>`).join('')}</div><div class="sit">${esc(s.scenario.situation)}</div></div>`;
      body += `<h2 style="font-size:24px">${esc(s.prompt)}</h2>`;
      const cls = k => { if (!done) return st.sel.includes(k) ? 'sel' : ''; const ok = st.result.correct_idx?.includes(k); return ok ? 'right' : st.sel.includes(k) ? 'wrong' : ''; };
      if (s.qtype === 'tf') body += `<div class="tf">${[0, 1].map(k => `<button class="opt ${cls(k)}" data-o="${k}">${k ? 'FALSE' : 'TRUE'}</button>`).join('')}</div>`;
      else if (['single', 'multi', 'scenario'].includes(s.qtype)) body += st.order.map((k, n) => `<button class="opt ${cls(k)}" data-o="${k}"><span class="k">${s.qtype === 'scenario' ? KEYS[n] : n + 1}</span>${esc(s.options[k])}</button>`).join('');
      else if (s.qtype === 'match') {
        const tag = (side, k) => { const li = side === 'l' ? k : +Object.keys(st.pairs).find(x => st.pairs[x] === k); return (side === 'l' ? st.pairs[k] != null : !isNaN(li)) ? `<span class="k">${(side === 'l' ? k : li) + 1}</span>` : ''; };
        body += `<div class="match"><div>${s.left.map((t, k) => `<button class="opt ${st.left === k ? 'sel' : ''} ${st.pairs[k] != null ? 'done' : ''}" data-ml="${k}" style="margin-bottom:12px">${tag('l', k)}${esc(t)}</button>`).join('')}</div>
          <div>${st.rorder.map(k => `<button class="opt ${Object.values(st.pairs).includes(k) ? 'done' : ''}" data-mr="${k}" style="margin-bottom:12px">${tag('r', k)}${esc(s.right[k])}</button>`).join('')}</div></div>`;
        if (done) body += `<div class="card"><b>Correct pairs</b>${st.result.pairs.map(p => `<div>${esc(p[0])} → <b>${esc(p[1])}</b></div>`).join('')}</div>`;
      } else if (s.qtype === 'hotspot' && s.figure) {
        // Cover printed labels (exact positions) with blank chips so the learner must recognise the part.
        const masks = done ? '' : (s.figure.masks || []).map(h => `<div class="lblmask" style="left:${h.x * 100}%;top:${h.y * 100}%;width:${h.w * 100}%;height:${h.h * 100}%"></div>`).join('');
        const spots = done && st.result.rect ? [{...st.result.rect, cls: 'ok'}] : [];
        const tapm = st.point ? `<div class="tap" style="left:${st.point.x * 100}%;top:${st.point.y * 100}%"></div>` : '';
        body += `<div class="fig"><div class="tools"><button data-zoom>Zoom</button></div><div class="figinner" id="tapfig">${figBox(s.figure, {hotspots: spots, extra: masks + tapm})}</div></div>`;
      }
    }
    const fb = done ? `<div class="${st.result.correct ? 'fb-ok' : 'fb-bad'}"><div class="feedback"><h3>${st.result.correct ? '✓ Correct' : st.result.dont_know ? 'Here is the answer' : '✗ Incorrect'}</h3>
      <div><b>${st.result.correct ? 'Why it works:' : 'Correct answer:'}</b> ${esc(st.result.explanation)}</div>${citeHTML(st.result.citation)}</div></div>` : '';
    const canCheck = s.type === 'question' && !done && (s.qtype === 'match' ? Object.keys(st.pairs).length === s.left.length : s.qtype === 'hotspot' ? !!st.point : st.sel.length > 0);
    const buttons = s.type === 'card' ? `<button class="btn" id="back" ${i === 0 ? 'disabled' : ''}>‹ Back</button><button class="btn primary main" id="next">Next ›</button>`
      : done ? `<button class="btn" id="back" ${i === 0 ? 'disabled' : ''}>‹</button><button class="btn ${st.result.correct ? 'green' : 'redb'} main" id="next">Continue</button>`
      : `<button class="btn" id="back" ${i === 0 ? 'disabled' : ''}>‹</button><button class="btn" id="dk">Don't know</button><button class="btn primary main" id="check" ${canCheck ? '' : 'disabled'}>Check</button>`;
    $app.innerHTML = `<div class="player"><div class="ptop"><button class="x" id="x" title="Close">✕</button>${bar(pct)}<span class="counter">${i + 1} / ${total} ${esc(lesson.short_code)}</span>
      <button class="flag" id="flag" title="Report a problem">⚑</button></div><div class="disclaimer">For training purposes only. Refer to the AFM for the latest FAA-approved information.</div>
      <div class="pbody">${body}</div><div class="pbottom">${fb}<div class="in">${buttons}</div></div></div>`;
    bindFigures($app, figs);
    const q = id => document.getElementById(id);
    q('x').onclick = exit;
    q('flag').onclick = () => reportDialog(lesson.course_id, s.id);
    q('back') && (q('back').onclick = () => { if (i > 0) { i--; st = null; draw(); } });
    q('next') && (q('next').onclick = next);
    q('dk') && (q('dk').onclick = () => check(true));
    q('check') && (q('check').onclick = () => check(false));
    if (!done) {
      $app.querySelectorAll('[data-o]').forEach(b => b.onclick = () => { const k = +b.dataset.o; st.sel = s.qtype === 'multi' ? (st.sel.includes(k) ? st.sel.filter(x => x !== k) : [...st.sel, k]) : [k]; draw(); });
      $app.querySelectorAll('[data-ml]').forEach(b => b.onclick = () => { const k = +b.dataset.ml; if (st.pairs[k] != null) delete st.pairs[k]; st.left = k; draw(); });
      $app.querySelectorAll('[data-mr]').forEach(b => b.onclick = () => { const k = +b.dataset.mr; if (st.left == null) return; for (const x in st.pairs) if (st.pairs[x] === k) delete st.pairs[x]; st.pairs[st.left] = k; st.left = null; draw(); });
      const tf = q('tapfig');
      tf && (tf.onclick = e => { const r = tf.querySelector('img').getBoundingClientRect(); st.point = {x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height}; draw(); });
    }
    $app.querySelector('#tapfig')?.parentElement.querySelector('[data-zoom]')?.addEventListener('click', e => { e.stopPropagation(); lightbox(s.figure); });
  }
  async function check(dontKnow) {
    const s = queue[i];
    const answer = s.qtype === 'match' ? s.left.map((_, k) => st.pairs[k]) : s.qtype === 'hotspot' ? st.point : st.sel;
    try {
      const r = await api('POST', `/api/steps/${s.id}/answer`, {answer, dont_know: dontKnow});
      st.result = {...r, dont_know: dontKnow, correct_idx: r.answer_idx || []};
      if (review && !r.correct) { queue.push({...s}); total = queue.length; }
      draw();
    } catch (e) { alert(e.message); }
  }
  async function next() {
    if (i < queue.length - 1) { i++; st = null; draw(); window.scrollTo(0, 0); return; }
    if (!review) await api('POST', `/api/lessons/${lesson.id}/complete`);
    $app.innerHTML = `<div class="player"><div class="pbody" style="text-align:center;padding-top:18vh"><div class="label">${esc(lesson.short_code)}</div><h1>${review ? 'Review complete' : 'Lesson complete!'}</h1>
      <p class="muted">${esc(lesson.title)}</p>${bar(100)}<p></p><button class="btn primary" id="bk">Back to course</button></div></div>`;
    document.getElementById('bk').onclick = exit;
  }
  draw();
}

/* ---------------- admin ---------------- */
// Vetted manual-search result stored on an aircraft request (abacus_agent): verdict, verified vs unverified facts, candidates.
function searchReport(rep) {
  if (!rep) return '';
  const li = xs => (xs || []).map(f => `<li><b>${esc(f.label)}:</b> ${esc(f.value)}</li>`).join('');
  const ch = rep.chosen;
  const chosen = ch && ch.verified ? `<div class="srep"><div><a href="${esc(ch.url)}" target="_blank" rel="noopener">${esc(ch.title || ch.url)}</a></div>
    <div class="ok">Verified from the PDF</div><ul>${li(ch.verified)}</ul><div class="warn">Not verified</div><ul>${li(ch.unverified)}</ul></div>` : '';
  const cands = (rep.candidates || []).map(c => `<tr><td><span class="pill ${c.status.startsWith('accepted') ? 'pub' : c.status === 'rejected' ? 'flag' : ''}">${esc(c.status)}</span></td>
    <td style="word-break:break-all"><a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.url)}</a>${c.via ? `<br><span class="muted">via ${esc(c.via)}</span>` : ''}</td><td>${esc(c.reason || '')}</td></tr>`).join('');
  return `<div class="srep-v"><b>Search verdict:</b> ${esc(rep.verdict || '')}</div>${chosen}
    ${cands ? `<details><summary class="muted">candidates (${rep.candidates.length})${rep.queries ? ' · queries: ' + esc(rep.queries.join(' | ')) : ''}</summary><table class="srep-t">${cands}</table></details>` : ''}`;
}

async function adminView(tab) {
  const tabs = ['courses', 'upload', 'requests', 'jobs', 'users', 'reports'];
  let html = '';
  if (tab === 'courses') {
    const cs = await api('GET', '/api/admin/courses');
    html = `<table><tr><th>Course</th><th>Status</th><th>Manual</th><th>Reports</th><th></th></tr>${cs.map(c => `<tr><td><b>${esc(c.title)}</b><br><span class="muted">${esc(c.short_code)}</span></td>
      <td><span class="pill ${c.status === 'published' ? 'pub' : ''}">${c.status}</span>${c.gen_state && c.gen_state !== 'generated' ? ` <span class="pill ${c.gen_state === 'awaiting_selection' ? 'flag' : ''}">${esc(GEN[c.gen_state] || c.gen_state)}</span>` : ''}</td><td>${esc(c.filename || '')} ${c.page_count ? `(${c.page_count} p)` : ''}</td><td>${c.open_reports || ''}</td>
      <td class="row"><a class="btn sm ${['awaiting_selection', 'outline_ready', 'paused'].includes(c.gen_state) ? 'primary' : ''}" href="#/admin/select/${c.id}">Sections & cost</a><a class="btn sm" href="#/admin/course/${c.id}">Review / edit</a></td></tr>`).join('') || '<tr><td colspan=5 class="muted">No courses yet. Upload a manual to create one.</td></tr>'}</table>`;
  } else if (tab === 'upload') {
    const reqs = (await api('GET', '/api/admin/requests')).filter(r => r.admin_flag);
    html = `<form class="card" id="uf"><h2>Upload a PIM / POH (PDF)</h2><p class="muted">Course content will be generated only from this document. The PDF is first analyzed locally (free, no AI credits); you then choose the sections, see the estimated cost and confirm. The result is a draft for your review.</p>
      <div class="row"><div class="grow"><label>Make *</label><input name="make" required></div><div class="grow"><label>Model *</label><input name="model" required></div><div class="grow"><label>Variant</label><input name="variant"></div></div>
      <label>Fulfils request (optional)</label><select name="request_id"><option value="">—</option>${reqs.map(r => `<option value="${r.id}">#${r.id} ${esc(r.make + ' ' + r.model + ' ' + r.variant)} (${esc(r.admin_flag)})</option>`).join('')}</select>
      <label>PDF file *</label><input type="file" name="file" accept="application/pdf" required><p class="err" id="uerr"></p><button class="btn primary">Upload & analyze</button></form>`;
  } else if (tab === 'requests') {
    const rs = await api('GET', '/api/admin/requests');
    html = `<table><tr><th>#</th><th>Aircraft</th><th>User</th><th>Status</th><th></th></tr>${rs.map(r => `<tr><td>${r.id}</td><td>${esc([r.make, r.model, r.variant].join(' '))}<br><span class="muted">${esc(r.notes)}</span></td>
      <td>${esc(r.email || '')}</td><td><span class="pill">${esc(r.status)}</span> ${r.admin_flag ? `<span class="pill flag">${esc(r.admin_flag)}</span>` : ''}
      ${searchReport(r.search_report)}
      ${r.admin_note ? `<details><summary class="muted">search details</summary><pre style="white-space:pre-wrap;font-size:11px">${esc(r.admin_note)}</pre></details>` : ''}</td>
      <td class="row">${['pending', 'rejected'].includes(r.status) ? `<button class="btn sm" data-ra="approve" data-id="${r.id}">Approve & search</button>` : ''}
      ${r.admin_flag ? `<a class="btn sm" href="#/admin/upload">Upload manual</a>` : ''}${r.status !== 'rejected' && r.status !== 'published' ? `<button class="btn sm" data-ra="reject" data-id="${r.id}">Reject</button>` : ''}
      ${r.course_id ? `<a class="btn sm" href="#/admin/course/${r.course_id}">Course</a>` : ''}</td></tr>`).join('') || '<tr><td colspan=5 class="muted">No requests.</td></tr>'}</table>`;
  } else if (tab === 'jobs') {
    const js = await api('GET', '/api/admin/jobs');
    html = `<p><button class="btn sm" onclick="render()">Refresh</button></p><table><tr><th>#</th><th>Type</th><th>Status</th><th>Progress</th><th></th></tr>${js.map(j => `<tr><td>${j.id}</td><td>${esc(j.type)}<br><span class="muted">${esc(JSON.stringify(j.payload))}</span></td>
      <td><span class="pill ${j.status === 'failed' ? 'flag' : j.status === 'done' ? 'pub' : ''}">${j.status}</span></td><td style="min-width:200px">${bar(j.progress, 1)}<div>${esc(j.message)}</div>${j.error ? `<div class="err">${esc(j.error)}</div>` : ''}
      <details><summary class="muted">log</summary><pre style="white-space:pre-wrap;font-size:11px">${esc(j.log)}</pre></details></td><td>${['failed', 'done'].includes(j.status) ? `<button class="btn sm" data-rerun="${j.id}">Re-run</button>` : ''}</td></tr>`).join('')}</table>`;
  } else if (tab === 'users') {
    const us = await api('GET', '/api/admin/users');
    html = `<form class="card" id="nf"><h2>Create account</h2><div class="row"><div class="grow"><label>Email</label><input name="email" type="email" required></div><div class="grow"><label>Name</label><input name="name"></div></div>
      <div class="row"><div class="grow"><label>Temporary password (min 8)</label><input name="password" required minlength="8"></div><div><label>Role</label><select name="role"><option>user</option><option>admin</option></select></div></div>
      <p class="err" id="nerr"></p><button class="btn primary">Create</button></form>
      <table><tr><th>User</th><th>Role</th><th>Active</th><th></th></tr>${us.map(u => `<tr><td>${esc(u.email)}<br><span class="muted">${esc(u.name)}</span></td><td>${u.role}</td><td>${u.active ? 'yes' : 'no'}</td>
      <td class="row"><button class="btn sm" data-pw="${u.id}">Reset password</button><button class="btn sm" data-act="${u.id}" data-v="${!u.active}">${u.active ? 'Disable' : 'Enable'}</button>
      <button class="btn sm" data-role="${u.id}" data-v="${u.role === 'admin' ? 'user' : 'admin'}">Make ${u.role === 'admin' ? 'user' : 'admin'}</button></td></tr>`).join('')}</table>`;
  } else if (tab === 'reports') {
    const rs = await api('GET', '/api/admin/reports');
    html = `<table><tr><th>Report</th><th>Item</th><th>Status</th><th></th></tr>${rs.map(r => `<tr><td>${esc(r.note)}<br><span class="muted">${esc(r.email || '')} · ${new Date(r.created_at).toLocaleString()}</span></td>
      <td>${esc(r.course_title || '')}<br><span class="muted">${esc(r.step_data?.title || r.step_data?.prompt || '')}</span></td><td><span class="pill">${r.status}</span></td>
      <td class="row">${r.course_id ? `<a class="btn sm" href="#/admin/course/${r.course_id}">Edit course</a>` : ''}${r.status === 'open' ? `<button class="btn sm" data-res="${r.id}">Mark resolved</button>` : ''}</td></tr>`).join('') || '<tr><td colspan=4 class="muted">No reports.</td></tr>'}</table>`;
  }
  $app.innerHTML = `${nav('admin')}<div class="wrap wide"><div class="label">Admin</div><div class="row" style="margin:10px 0">${tabs.map(t => `<a class="btn sm ${t === tab ? 'primary' : ''}" href="#/admin/${t}">${t}</a>`).join('')}</div>${html}</div>`;
  bindNav();
  const on = (sel, fn) => $app.querySelectorAll(sel).forEach(b => b.onclick = async () => { try { await fn(b); render(); } catch (e) { alert(e.message); } });
  on('[data-ra]', b => api('POST', `/api/admin/requests/${b.dataset.id}/${b.dataset.ra}`));
  on('[data-rerun]', b => api('POST', `/api/admin/jobs/${b.dataset.rerun}/rerun`));
  on('[data-res]', b => api('POST', `/api/admin/reports/${b.dataset.res}/resolve`));
  on('[data-act]', b => api('PATCH', `/api/admin/users/${b.dataset.act}`, {active: b.dataset.v === 'true'}));
  on('[data-role]', b => api('PATCH', `/api/admin/users/${b.dataset.role}`, {role: b.dataset.v}));
  on('[data-pw]', async b => { const p = prompt('New password (min 8 characters). Share it with the user securely.'); if (p) await api('PATCH', `/api/admin/users/${b.dataset.pw}`, {password: p}); });
  const nf = document.getElementById('nf');
  nf && (nf.onsubmit = async e => { e.preventDefault(); try { await api('POST', '/api/admin/users', Object.fromEntries(new FormData(nf))); render(); } catch (err) { document.getElementById('nerr').textContent = err.message; } });
  const uf = document.getElementById('uf');
  uf && (uf.onsubmit = async e => {
    e.preventDefault(); const fd = new FormData(uf); if (!fd.get('request_id')) fd.delete('request_id');
    uf.querySelector('button').disabled = true; document.getElementById('uerr').textContent = 'Uploading…';
    try { const r = await api('POST', '/api/admin/upload', fd, true); location.hash = `#/admin/select/${r.course_id}`; } catch (err) { document.getElementById('uerr').textContent = err.message; uf.querySelector('button').disabled = false; }
  });
}

const GEN = {analyzing: 'converting PDF', awaiting_selection: 'choose sections', queued: 'queued', planning: 'building outline', outline_ready: 'pick lessons',
  generating: 'generating', paused: 'paused (budget)', partial: 'partly generated', failed: 'generation failed'};
const fmt = n => Number(n || 0).toLocaleString();
const usageHTML = u => u ? `<div class="muted" style="font-size:12px">Last run: cheap ${u.calls?.cheap ?? 0} calls (+${u.cached?.cheap ?? 0} cached), strong ${u.calls?.author ?? 0} (+${u.cached?.author ?? 0} cached) ·
  tokens in/out ${fmt((u.tokens_in?.cheap || 0) + (u.tokens_in?.author || 0))} / ${fmt((u.tokens_out?.cheap || 0) + (u.tokens_out?.author || 0))} · ${u.template_questions || 0} template questions (~${fmt(u.template_tokens_saved)} tokens saved)</div>` : '';

/* Stage 0 (free): sections + Markdown preview. Stage 1: outline (1 strong call). Stage 2: pick lessons, budget, generate. */
async function selectView(cid) {
  const a = await api('GET', `/api/admin/courses/${cid}/analysis`);
  const head = `${nav('admin')}<div class="wrap wide"><a href="#/admin/courses">‹ All courses</a><div class="label">Generation · sections, outline & cost</div><h1>${esc(a.course.title)}</h1>`;
  const job = a.job ? `<p class="muted">Last job #${a.job.id} (${esc(a.job.type)}): ${esc(a.job.status)} ${a.job.progress ?? ''}% · ${esc(a.job.message || '')}</p>${a.job.error ? `<p class="err">${esc(a.job.error)}</p>` : ''}${usageHTML(a.job.usage)}` : '';
  const running = a.job && ['queued', 'running'].includes(a.job.status);
  const poll = () => setTimeout(() => { if (location.hash === `#/admin/select/${cid}` && !$modal.innerHTML) render(); }, 3000);
  if (!a.analysis) {
    $app.innerHTML = `${head}<div class="card"><p>${running ? `Converting the PDF locally with ${esc(a.settings.converter === 'docling' ? 'Docling' : 'PyMuPDF + OCR')} (no AI credits; slow is normal)…` : 'This document has not been converted yet.'}</p>
      ${running ? bar(a.job.progress || 0) : ''}${job}${running ? '' : '<button class="btn primary" id="an">Convert & analyze PDF (free)</button>'}</div></div>`;
    bindNav();
    document.getElementById('an')?.addEventListener('click', async () => { await api('POST', `/api/admin/courses/${cid}/analyze`); render(); });
    if (running) poll();
    return;
  }
  const an = a.analysis, S = a.settings, saved = a.course.selection || {};
  const chosen = new Set(Array.isArray(saved.sections) ? saved.sections : an.sections.filter(s => s.default).map(s => s.id));
  const busy = running && ['queued', 'planning', 'generating'].includes(a.course.gen_state);
  const facts = an.facts || [];
  $app.innerHTML = `${head}
    <div class="card"><b>${an.page_count} pages converted locally with ${esc(an.converter || '?')}</b>${an.convert_seconds != null ? ` in ${an.convert_seconds}s` : ''} (no AI credits used):
      ${an.counts.content} content, ${an.counts.blank} blank, ${an.counts.boilerplate} boilerplate (TOC, revision logs, index), ${an.counts.duplicate} duplicate;
      ${an.tables || 0} tables kept as Markdown; OCR on ${an.ocr_pages} page(s); split by <b>${esc(an.split_method || '?')}</b>.
      ${an.converter_error ? `<div class="err">Docling: ${esc(an.converter_error)} (fell back to PyMuPDF)</div>` : ''}
      <div>Aircraft class detected: <b>${esc(an.class_line || '')}</b>. Units that do not apply are skipped.</div>
      <p class="muted">Stage 1 sends a compact digest (titles, headings, fact names; no page text) to the strong model (${esc(S.author_model)}) once to build the outline.
      Stage 2 sends each lesson only its own Markdown + its facts to the low-cost model (${esc(S.cheap_model)}). Numeric questions are built from the extracted facts (0 tokens).
      Cached by content hash. No page images are sent.${S.mock ? ' <b>MOCK_LLM is on (test mode).</b>' : ''}</p>${job}</div>
    <details class="card"><summary><b>${facts.length} numeric facts</b> extracted without AI (used for template questions)</summary>
      <table><tr><th>Fact</th><th>Value</th><th>Page</th><th>Section</th></tr>${facts.map(f => `<tr><td>${esc(f.label)}</td><td><b>${esc(f.value)}</b></td><td>${f.page}</td><td class="muted">${esc(f.section)}</td></tr>`).join('')}</table></details>
    <div class="row" style="align-items:flex-start;gap:16px;flex-wrap:wrap">
    <div class="grow" style="min-width:320px"><div class="row" style="margin-bottom:8px"><button class="btn sm" id="sall">All</button><button class="btn sm" id="snone">None</button><button class="btn sm" id="sdef">Recommended</button></div>
    <table><tr><th></th><th>Section</th><th>Pages</th><th>Content</th><th>Topic</th><th></th></tr>${an.sections.map(s => `<tr class="${s.boilerplate ? 'muted' : ''}">
      <td><input type="checkbox" data-sec="${s.id}" ${chosen.has(s.id) ? 'checked' : ''} style="width:auto"></td><td>${esc(s.title)}</td><td>${s.page_start}–${s.page_end}</td><td>${s.content_pages}</td>
      <td><span class="pill">${esc(s.topic.replace(/_/g, ' '))}</span></td><td><button class="btn sm" data-md="${s.id}">Markdown</button></td></tr>`).join('')}</table></div>
    <div class="card" style="min-width:300px;position:sticky;top:10px"><label>Extra page ranges (optional)</label><input id="ranges" placeholder="e.g. 120-135, 140" value="${esc(saved.ranges || '')}">
      <div id="est" style="margin:12px 0"></div><p class="err" id="gerr"></p>
      <button class="btn primary" id="gen" ${busy ? 'disabled' : ''}>${busy ? 'Job running…' : a.outline ? 'Rebuild outline (1 strong call)' : 'Build outline (1 strong call)'}</button></div></div>
    <div id="outline"></div></div>`;
  bindNav();
  const sel = () => ({sections: [...$app.querySelectorAll('[data-sec]')].filter(x => x.checked).map(x => +x.dataset.sec), ranges: document.getElementById('ranges').value});
  let last = null, timer = null;
  const show = e => {
    last = e;
    document.getElementById('est').innerHTML = `<div class="label">Estimate</div><div><b>${fmt(e.selected_pages)}</b> content pages · ${e.chunks} chunks · ~${e.lessons} lessons · ${e.facts} facts</div>
      ${e.truncated_pages ? `<div class="err">${fmt(e.truncated_pages)} pages over the ${e.max_pages_per_job}-page cap will be skipped</div>` : ''}
      <div>Stage 1 (outline): 1 strong call · ~${fmt(e.stage1_tokens)} tokens</div>
      <div>Stage 2 (all lessons): ${e.calls.cheap} low-cost calls · ~${fmt(e.per_lesson_tokens)} tokens each · ~${fmt(e.tokens.cheap_in + e.tokens.cheap_out)} total</div>
      <div><b>Total ≈ ${fmt(e.total_tokens)} tokens</b>${e.credits != null ? ` · ≈ ${fmt(e.credits)} credits` : ''} · job budget cap ${fmt(e.budget_tokens)}</div>
      <div class="muted" style="font-size:12px">${e.template_questions} numeric questions from templates (~${fmt(e.template_tokens_saved)} tokens saved). v0.2 pipeline on this selection: ~${fmt(e.legacy_tokens)} tokens.</div>`;
  };
  const refresh = () => { clearTimeout(timer); timer = setTimeout(async () => { try { show(await api('POST', `/api/admin/courses/${cid}/estimate`, sel())); } catch (err) { document.getElementById('gerr').textContent = err.message; } }, 250); };
  $app.querySelectorAll('[data-sec]').forEach(x => x.onchange = refresh);
  document.getElementById('ranges').oninput = refresh;
  const setAll = f => { $app.querySelectorAll('[data-sec]').forEach(x => { x.checked = f(an.sections.find(s => s.id === +x.dataset.sec)); }); refresh(); };
  document.getElementById('sall').onclick = () => setAll(s => !s.boilerplate);
  document.getElementById('snone').onclick = () => setAll(() => false);
  document.getElementById('sdef').onclick = () => setAll(s => s.default);
  $app.querySelectorAll('[data-md]').forEach(b => b.onclick = async () => {
    try {
      const r = await api('GET', `/api/admin/courses/${cid}/sections/${b.dataset.md}/markdown`);
      modal(`<div class="row"><h2 class="grow">${esc(r.section.title)}</h2><button class="btn sm" id="mdx">Close</button></div><p class="muted">Pages ${r.section.page_start}–${r.section.page_end} · converted with ${esc(r.converter)} · this is exactly what a lesson call would receive (capped per call).</p>
        <pre class="mdview">${esc(r.markdown)}</pre><label class="row" style="gap:8px"><input type="checkbox" id="mdsel" style="width:auto" ${$app.querySelector(`[data-sec="${b.dataset.md}"]`).checked ? 'checked' : ''}> Include this section</label>`, box => {
        box.querySelector('#mdx').onclick = () => $modal.innerHTML = '';
        box.querySelector('#mdsel').onchange = e => { $app.querySelector(`[data-sec="${b.dataset.md}"]`).checked = e.target.checked; refresh(); };
      });
    } catch (err) { alert(err.message); }
  });
  show(a.estimate); refresh();
  document.getElementById('gen').onclick = async () => {
    const e = last || a.estimate;
    if (!confirm(`Build the course outline from ${e.selected_pages} content pages?\n\n1 strong-model call, ~${fmt(e.stage1_tokens)} tokens. No lessons are written yet: you pick them next.`)) return;
    try { await api('POST', `/api/admin/courses/${cid}/outline`, sel()); render(); } catch (err) { document.getElementById('gerr').textContent = err.message; }
  };
  if (a.outline || a.course.gen_state !== 'awaiting_selection') await outlinePanel(cid, document.getElementById('outline'));
  if (running) poll();
}

async function outlinePanel(cid, el) {
  const o = await api('GET', `/api/admin/courses/${cid}/outline`);
  if (!o.units.length) { el.innerHTML = ''; return; }
  const lessons = o.units.flatMap(u => u.lessons.filter(l => l.kind === 'lesson'));
  const todo = l => ['pending', 'failed', 'paused'].includes(l.gen_state);
  const busy = o.job && ['queued', 'running'].includes(o.job.status);
  const paused = lessons.some(l => l.gen_state === 'paused' || l.gen_state === 'failed');
  let phase = '';
  el.innerHTML = `<div class="card"><div class="label">Stage 2 · pick lessons</div><h2>Course outline ${o.outline?.code ? '· ' + esc(o.outline.code) : ''}</h2>
    <p class="muted">${esc(o.outline?.class_line || '')}. Tick the lessons to generate. Generated lessons are cached: they are never paid for twice. Template-only lessons cost 0 tokens.</p>
    ${o.units.map(u => `${u.group_title !== phase ? `<h3 style="margin-top:14px">${esc(phase = u.group_title || '')}</h3>` : ''}<div class="unit-out"><b>${esc(u.title)}</b> <span class="pill">${esc(u.category)}</span>
      ${u.lessons.filter(l => l.kind === 'lesson').map(l => `<label class="row lrow" style="gap:8px"><input type="checkbox" data-gl="${l.id}" data-tok="${l.est_tokens}" style="width:auto" ${todo(l) ? 'checked' : 'disabled'}>
        <span class="grow">${esc(l.title)} <span class="muted">p.${l.page_start}–${l.page_end}</span></span>
        <span class="pill ${l.gen_state === 'generated' ? 'pub' : l.gen_state === 'paused' || l.gen_state === 'failed' ? 'flag' : ''}">${esc(l.gen_state)}</span>
        <span class="muted" style="min-width:110px;text-align:right">${l.template_only ? 'template · 0' : '~' + fmt(l.est_tokens)} tok${l.steps ? ` · ${l.steps} cards (${l.template_steps} tmpl)` : ''}</span></label>`).join('')}</div>`).join('')}
    <div class="row" style="margin-top:12px;gap:10px;flex-wrap:wrap"><button class="btn sm" id="glall">All pending</button><button class="btn sm" id="glnone">None</button>
      <label>Budget (tokens)</label><input id="gbud" type="number" min="1000" step="1000" value="${o.budget_tokens}" style="width:130px"><span id="gtot" class="grow"></span>
      ${paused ? `<button class="btn" id="gres" ${busy ? 'disabled' : ''}>Resume</button>` : ''}<button class="btn primary" id="ggo" ${busy ? 'disabled' : ''}>${busy ? 'Job running…' : 'Generate selected lessons'}</button></div><p class="err" id="glerr"></p></div>`;
  const picked = () => [...el.querySelectorAll('[data-gl]')].filter(x => x.checked);
  const total = () => { const t = picked().reduce((s, x) => s + +x.dataset.tok, 0); el.querySelector('#gtot').innerHTML = `<b>${picked().length}</b> lessons · ~<b>${fmt(t)}</b> tokens`; return t; };
  el.querySelectorAll('[data-gl]').forEach(x => x.onchange = total); total();
  el.querySelector('#glall').onclick = () => { el.querySelectorAll('[data-gl]:not(:disabled)').forEach(x => x.checked = true); total(); };
  el.querySelector('#glnone').onclick = () => { el.querySelectorAll('[data-gl]').forEach(x => x.checked = false); total(); };
  const budget = () => +el.querySelector('#gbud').value || null;
  el.querySelector('#ggo').onclick = async () => {
    const ids = picked().map(x => +x.dataset.gl), t = total();
    if (!ids.length) return el.querySelector('#glerr').textContent = 'Pick at least one lesson';
    if (!confirm(`Generate ${ids.length} lessons (~${fmt(t)} tokens, low-cost model)? The job stops cleanly at ${fmt(budget())} tokens.`)) return;
    try { await api('POST', `/api/admin/courses/${cid}/generate_lessons`, {lesson_ids: ids, budget_tokens: budget()}); render(); } catch (err) { el.querySelector('#glerr').textContent = err.message; }
  };
  el.querySelector('#gres')?.addEventListener('click', async () => { try { await api('POST', `/api/admin/courses/${cid}/resume`, {budget_tokens: budget()}); render(); } catch (err) { el.querySelector('#glerr').textContent = err.message; } });
}

const TEMPLATES = {
  card: {title: 'New card', body: 'Text from the manual…'},
  tf: {qtype: 'tf', prompt: 'Statement…', options: ['True', 'False'], correct: [0], explanation: ''},
  single: {qtype: 'single', prompt: '', options: ['', '', ''], correct: [0], explanation: ''},
  multi: {qtype: 'multi', prompt: '', options: ['', '', ''], correct: [0, 1], explanation: ''},
  scenario: {qtype: 'scenario', prompt: 'What do you do?', scenario: {facts: [['Phase', '']], situation: ''}, options: ['', '', ''], correct: [0], explanation: ''},
  match: {qtype: 'match', prompt: 'Match the pairs.', pairs: [['', ''], ['', '']], explanation: ''},
  hotspot: {qtype: 'hotspot', prompt: 'Find it on the schematic: tap the …', correct: [0], explanation: ''},
};

async function editorView(cid) {
  const c = await api('GET', `/api/admin/courses/${cid}`);
  const figOpts = sel => `<option value="">— no figure —</option>${c.figures.map(f => `<option value="${f.id}" ${f.id === sel ? 'selected' : ''}>#${f.id} p.${f.page} ${esc(f.caption || f.kind)}</option>`).join('')}`;
  const stepHTML = s => {
    const d = s.data, sum = (s.origin && s.origin !== 'llm' ? `<span class="pill tmpl" title="Built without AI from extracted facts">${esc(s.origin)}</span> ` : '') + (s.type === 'card' ? `<b>Card:</b> ${esc(d.title)}` : `<b>${esc(QLABEL[s.qtype] || s.qtype)}:</b> ${esc(d.prompt)}`);
    return `<div class="step ${!d.explanation && s.type === 'question' ? 'warn' : ''}" data-step="${s.id}"><div class="row"><span class="grow">${sum} <span class="muted">· p.${s.source_page} ${esc(s.source_section)}${s.figure_id ? ' · fig #' + s.figure_id : ''}</span></span>
      <button class="btn sm" data-sup="${s.id}">↑</button><button class="btn sm" data-sdown="${s.id}">↓</button><button class="btn sm" data-sedit="${s.id}">Edit</button>${s.figure_id ? `<button class="btn sm" data-hot="${s.figure_id}">Hotspots</button>` : ''}<button class="btn sm" data-sdel="${s.id}">✕</button></div>
      <div class="sform" hidden><div class="row"><div><label>Source page *</label><input type="number" min="1" name="source_page" value="${s.source_page}"></div><div class="grow"><label>Section</label><input name="source_section" value="${esc(s.source_section)}"></div>
      <div class="grow"><label>Figure</label><select name="figure_id">${figOpts(s.figure_id)}</select></div></div><label>Content (JSON: ${s.type === 'card' ? 'title, body (markdown), callout_heading, callout, highlights' : 'prompt, options, correct (0-based indexes), pairs, scenario {title, facts, situation}, explanation, review'})</label>
      <textarea name="data" rows="10">${esc(JSON.stringify(d, null, 2))}</textarea>${s.figure ? figBox(s.figure, {hotspots: s.figure.hotspots}).replace('class="imgbox"', 'class="imgbox" style="max-width:420px"') : ''}
      <p class="err"></p><button class="btn sm primary" data-ssave="${s.id}" data-type="${s.type}">Save</button></div></div>`;
  };
  $app.innerHTML = `${nav('admin')}<div class="wrap wide"><a href="#/admin/courses">‹ All courses</a><div class="label">Review editor</div><h1>${esc(c.title)} <span class="pill ${c.status === 'published' ? 'pub' : ''}">${c.status}</span></h1>
    <div class="card"><div class="row"><div class="grow"><label>Short code</label><input id="sc" value="${esc(c.short_code)}"></div><div class="grow"><label>Title</label><input id="ct" value="${esc(c.title)}"></div></div>
    <p class="muted">Every item must match the manual. Check citations against the source (<a href="/files/doc/${c.document_id}" target="_blank">open manual</a>) before publishing.</p>
    <div class="row"><button class="btn sm" data-cact="save">Save details</button><a class="btn sm" href="#/course/${c.id}">Preview as learner</a>
    ${c.status === 'published' ? '<button class="btn sm" data-cact="unpublish">Unpublish</button>' : '<button class="btn sm primary" data-cact="publish">Publish</button>'}
    <a class="btn sm" href="#/admin/select/${c.id}">Sections & cost</a><button class="btn sm" data-cact="regenerate">Regenerate course (new draft)</button>
    <button class="btn sm" data-cact="strip_figures">Remove page images from cards</button><button class="btn sm" data-cact="delete">Delete course</button>
    <span class="grow"></span><input id="figpage" type="number" min="1" placeholder="page" style="width:90px"><button class="btn sm" data-cact="addfig">Add figure from page</button></div></div>
    <div class="tree">${c.units.map(u => `<div class="unit"><div class="row"><input value="${esc(u.group_title || '')}" data-ugroup="${u.id}" placeholder="Stage" title="Stage (course map group)" style="width:170px"><input value="${esc(u.category)}" data-ucat="${u.id}" style="width:150px"><input class="grow" value="${esc(u.title)}" data-utitle="${u.id}" style="flex:1">
      <button class="btn sm" data-uup="${u.id}">↑</button><button class="btn sm" data-udown="${u.id}">↓</button><button class="btn sm" data-usave="${u.id}">Save</button><button class="btn sm" data-udel="${u.id}">✕</button></div>
      ${u.lessons.map(l => `<div class="lesson"><div class="row"><span class="pill">${l.kind === 'unit_test' ? 'UNIT TEST' : 'LESSON'}</span><input value="${esc(l.title)}" data-ltitle="${l.id}" style="flex:1">
        <span class="muted">pages</span><input type="number" value="${l.page_start ?? ''}" data-lps="${l.id}" style="width:80px"><input type="number" value="${l.page_end ?? ''}" data-lpe="${l.id}" style="width:80px">
        <button class="btn sm" data-lsave="${l.id}">Save</button>${l.kind === 'lesson' ? `<button class="btn sm" data-lregen="${l.id}">Regenerate</button>` : ''}<button class="btn sm" data-lup="${l.id}">↑</button><button class="btn sm" data-ldown="${l.id}">↓</button><button class="btn sm" data-ldel="${l.id}">✕</button></div>
        ${l.steps.map(stepHTML).join('')}<div class="row"><select data-newtype="${l.id}">${Object.keys(TEMPLATES).map(k => `<option>${k}</option>`).join('')}</select><button class="btn sm" data-sadd="${l.id}">Add item</button></div></div>`).join('')}
      <div class="row"><button class="btn sm" data-ladd="${u.id}">Add lesson</button><button class="btn sm" data-tadd="${u.id}">Add unit test</button></div></div>`).join('')}
      <button class="btn sm" id="uadd">Add unit</button></div></div>`;
  bindNav();
  const on = (attr, fn) => $app.querySelectorAll(`[data-${attr}]`).forEach(b => b.onclick = async () => { try { if (await fn(b.dataset[attr], b) !== false) render(); } catch (e) { alert(e.message); } });
  const val = sel => $app.querySelector(sel)?.value;
  on('cact', async a => {
    if (a === 'save') return saveMeta();
    if (a === 'addfig') { await api('POST', '/api/admin/figures/extract', {document_id: c.document_id, page: +val('#figpage')}); return; }
    if (a === 'delete' && !confirm('Delete this course permanently?')) return false;
    if (a === 'regenerate' && !confirm('Create a NEW draft course from the same manual? This course and its edits stay as they are. You will choose sections and confirm the cost next.')) return false;
    if (a === 'strip_figures' && !confirm('Remove the manual page images from all cards of this course? Figures used by "find it on the schematic" questions are kept.')) return false;
    const r = await api('POST', `/api/admin/courses/${cid}/${a}`);
    if (a === 'strip_figures') alert(`Removed the image from ${r.updated} card(s).`);
    if (a === 'delete' || a === 'regenerate') { location.hash = a === 'delete' ? '#/admin/courses' : `#/admin/select/${r.course_id}`; return false; }
  });
  async function saveMeta() { await api('PUT', `/api/admin/course/${cid}`, {short_code: val('#sc'), title: val('#ct')}); }
  on('usave', id => api('PUT', `/api/admin/units/${id}`, {title: val(`[data-utitle="${id}"]`), category: val(`[data-ucat="${id}"]`), group_title: val(`[data-ugroup="${id}"]`)}));
  on('udel', id => confirm('Delete unit and all its lessons?') ? api('DELETE', `/api/admin/units/${id}`) : false);
  on('uup', id => api('POST', `/api/admin/units/${id}/move`, {dir: 'up'})); on('udown', id => api('POST', `/api/admin/units/${id}/move`, {dir: 'down'}));
  on('lsave', id => api('PUT', `/api/admin/lessons/${id}`, {title: val(`[data-ltitle="${id}"]`), page_start: +val(`[data-lps="${id}"]`) || null, page_end: +val(`[data-lpe="${id}"]`) || null}));
  on('ldel', id => confirm('Delete lesson?') ? api('DELETE', `/api/admin/lessons/${id}`) : false);
  on('lup', id => api('POST', `/api/admin/lessons/${id}/move`, {dir: 'up'})); on('ldown', id => api('POST', `/api/admin/lessons/${id}/move`, {dir: 'down'}));
  on('lregen', async id => { if (!confirm('Replace this lesson with freshly generated content from its page range?')) return false; await api('POST', `/api/admin/lessons/${id}/regenerate`); alert('Regeneration queued — see Admin › Jobs.'); });
  on('ladd', id => api('POST', '/api/admin/lessons', {unit_id: +id, title: 'New lesson', position: 500}));
  on('tadd', id => api('POST', '/api/admin/lessons', {unit_id: +id, title: 'Unit test', position: 999, kind: 'unit_test'}));
  document.getElementById('uadd').onclick = async () => { await api('POST', '/api/admin/units', {course_id: cid, title: 'New unit', position: 999}); render(); };
  on('sup', id => api('POST', `/api/admin/steps/${id}/move`, {dir: 'up'})); on('sdown', id => api('POST', `/api/admin/steps/${id}/move`, {dir: 'down'}));
  on('sdel', id => confirm('Delete item?') ? api('DELETE', `/api/admin/steps/${id}`) : false);
  on('sedit', (id, b) => { const f = b.closest('.step').querySelector('.sform'); f.hidden = !f.hidden; return false; });
  on('sadd', async id => {
    const t = val(`[data-newtype="${id}"]`); const page = +prompt('Source page in the manual for this item (required):'); if (!page) return false;
    await api('POST', '/api/admin/steps', {lesson_id: +id, position: 900, type: t === 'card' ? 'card' : 'question', qtype: t === 'card' ? null : t, data: TEMPLATES[t], source_page: page, source_section: ''});
  });
  on('ssave', async (id, b) => {
    const f = b.closest('.sform'); let data;
    try { data = JSON.parse(f.querySelector('[name=data]').value); } catch { f.querySelector('.err').textContent = 'Content is not valid JSON'; return false; }
    if (b.dataset.type === 'question' && !String(data.explanation || '').trim()) { f.querySelector('.err').textContent = 'An explanation is required'; return false; }
    await api('PUT', `/api/admin/steps/${id}`, {data, qtype: data.qtype || null, source_page: +f.querySelector('[name=source_page]').value, source_section: f.querySelector('[name=source_section]').value,
      figure_id: +f.querySelector('[name=figure_id]').value || null});
  });
  on('hot', id => { hotspotEditor(+id); return false; });
}

async function hotspotEditor(fid) {
  const f = {id: fid, url: `/files/fig/${fid}`, hotspots: (await api('GET', `/api/admin/figure/${fid}`)).hotspots};
  let spots = f.hotspots.map(h => ({...h}));
  const drawUI = () => {
    modal(`<h2>Hotspots · figure #${fid}</h2><p class="muted">Drag on the image to draw a region, then name it exactly as printed on the figure.</p>
      <div class="editor" style="background:#fff;border-radius:10px">${figBox(f, {hotspots: spots})}</div>
      ${spots.map((h, k) => `<div class="row" style="margin-top:6px"><input value="${esc(h.label)}" data-hl="${k}" class="grow" style="flex:1"><button class="btn sm" data-hdel="${k}">✕</button></div>`).join('')}
      <p class="err" id="herr"></p><div class="row" style="margin-top:10px"><button class="btn sm" id="hprop">AI propose (replaces)</button><span class="grow"></span><button class="btn sm" id="hcancel">Cancel</button><button class="btn sm primary" id="hsave">Save</button></div>`, box => {
      box.style.maxWidth = '900px';
      box.querySelectorAll('[data-hl]').forEach(i => i.oninput = () => spots[+i.dataset.hl].label = i.value);
      box.querySelectorAll('[data-hdel]').forEach(b => b.onclick = () => { spots.splice(+b.dataset.hdel, 1); drawUI(); });
      box.querySelector('#hcancel').onclick = () => $modal.innerHTML = '';
      box.querySelector('#hsave').onclick = async () => { await api('PUT', `/api/admin/figures/${fid}`, {hotspots: spots.filter(s => s.label.trim())}); $modal.innerHTML = ''; render(); };
      box.querySelector('#hprop').onclick = async () => { box.querySelector('#herr').textContent = 'Asking the vision model…'; try { spots = (await api('POST', `/api/admin/figures/${fid}/propose`)).hotspots; drawUI(); } catch (e) { box.querySelector('#herr').textContent = e.message; } };
      const ib = box.querySelector('.imgbox'); let start = null, ghost = null;
      const pos = e => { const r = ib.getBoundingClientRect(); return {x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))}; };
      ib.onpointerdown = e => { e.preventDefault(); start = pos(e); ghost = document.createElement('div'); ghost.className = 'hs'; ib.appendChild(ghost); ib.setPointerCapture(e.pointerId); };
      ib.onpointermove = e => { if (!start) return; const p = pos(e); Object.assign(ghost.style, {left: Math.min(p.x, start.x) * 100 + '%', top: Math.min(p.y, start.y) * 100 + '%', width: Math.abs(p.x - start.x) * 100 + '%', height: Math.abs(p.y - start.y) * 100 + '%'}); };
      ib.onpointerup = e => { if (!start) return; const p = pos(e); const h = {x: Math.min(p.x, start.x), y: Math.min(p.y, start.y), w: Math.abs(p.x - start.x), h: Math.abs(p.y - start.y)}; start = null;
        if (h.w > 0.01 && h.h > 0.01) { const label = prompt('Label (as printed on the figure):'); if (label) spots.push({...h, label}); } drawUI(); };
    });
  };
  drawUI();
}

render();
