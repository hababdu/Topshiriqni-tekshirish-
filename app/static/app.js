(() => {
'use strict';

const tg = window.Telegram && window.Telegram.WebApp;
const INIT = tg ? tg.initData : '';
if (tg) {
  tg.ready();
  tg.expand();
  try {
    tg.setHeaderColor('secondary_bg_color');
    tg.setBackgroundColor('secondary_bg_color');
    if (tg.disableVerticalSwipes) tg.disableVerticalSwipes();
  } catch (e) { /* eski versiya */ }
}

// ---------- yordamchilar ----------
// Foydalanuvchi matni hech qachon innerHTML orqali qo'yilmaydi: hamma narsa h() orqali (textContent).
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'value') el.value = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const $ = (s) => document.querySelector(s);
const fmt = (v) => (v == null ? '—' : String(Math.round(v * 10) / 10));
const plural = (n, one) => `${n} ${one}`;
const spinner = () => h('div', { class: 'loader' }, h('div', { class: 'spin' }));

function haptic(kind) {
  try {
    const hf = tg && tg.HapticFeedback;
    if (!hf) return;
    if (kind === 'success' || kind === 'error' || kind === 'warning') hf.notificationOccurred(kind);
    else if (kind === 'select') hf.selectionChanged();
    else hf.impactOccurred('light');
  } catch (e) { /* ignore */ }
}

let toastTimer = null;
function toast(msg, kind) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.add('show');
  if (kind) haptic(kind);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
}

function confirmDialog(message) {
  return new Promise((resolve) => {
    if (tg && tg.showConfirm) tg.showConfirm(message, (ok) => resolve(!!ok));
    else resolve(window.confirm(message));
  });
}

function sheet(content) {
  const back = h('div', { class: 'back', onclick: (e) => { if (e.target === back) close(); } });
  const box = h('div', { class: 'sheet' }, content);
  back.append(box);
  document.body.append(back);
  function close() { back.remove(); }
  return close;
}

// ---------- tarmoq ----------
function apiError(data, status) {
  const err = new Error((data && data.message) || 'Xatolik yuz berdi');
  err.code = data && data.error;
  err.status = status;
  err.data = data || {};
  return err;
}

async function api(path, opts = {}) {
  const headers = { 'X-Telegram-Init-Data': INIT };
  let body;
  if (opts.json) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(opts.json); }
  else if (opts.form) body = opts.form;
  const method = opts.method || (body ? 'POST' : 'GET');

  if (opts.progress && body) {   // yuklash foizini ko'rsatish uchun XHR
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open(method, path);
      for (const [k, v] of Object.entries(headers)) x.setRequestHeader(k, v);
      x.upload.onprogress = (e) => { if (e.lengthComputable) opts.progress(e.loaded / e.total); };
      x.onerror = () => reject(new Error("Internet bilan aloqa yo'q"));
      x.onload = () => {
        let data = null;
        try { data = JSON.parse(x.responseText); } catch (e) { /* ignore */ }
        if (x.status >= 200 && x.status < 300) resolve(data);
        else reject(apiError(data, x.status));
      };
      x.send(body);
    });
  }

  let r;
  try { r = await fetch(path, { method, headers, body }); }
  catch (e) { throw new Error("Internet bilan aloqa yo'q"); }
  if (opts.blob && r.ok) return r.blob();
  let data = null;
  try { data = await r.json(); } catch (e) { /* ignore */ }
  if (!r.ok) throw apiError(data, r.status);
  return data;
}

// ---------- holat va navigatsiya ----------
const S = { me: null, tab: null, tabs: [], stack: [], tasks: [], rf: null, sb: { task: 0, status: 'a' }, ro: 0, lb: 'w' };
const view = $('#view');
const tabsEl = $('#tabs');
let current = null;
let blobUrls = [];

function setView(node) {
  blobUrls.forEach((u) => URL.revokeObjectURL(u));
  blobUrls = [];
  view.replaceChildren(node);
  window.scrollTo(0, 0);
}

function msgView(icon, title, text, action) {
  return h('div', { class: 'empty' },
    h('div', { class: 'big' }, icon),
    h('div', { class: 't' }, title),
    text ? h('div', null, text) : null,
    action ? h('div', { style: 'margin-top:16px' }, action) : null);
}

function errorView(e, retry) {
  if (e.code === 'not_in_group') return msgView('🔒', 'Kirish yopiq', e.message);
  if (e.code === 'unauthorized') return msgView('📱', 'Telegram ichida oching', e.message);
  return msgView('⚠️', 'Xatolik', e.message, h('button', { class: 'btn sec', onclick: retry }, 'Qayta urinish'));
}

async function render(fn) {
  current = fn;
  setView(spinner());
  try {
    const node = await fn();
    if (current === fn) setView(node);
  } catch (e) {
    if (current === fn) setView(errorView(e, () => render(fn)));
  }
}

function syncChrome() {
  document.body.classList.toggle('deep', S.stack.length > 0);
  if (tg && tg.BackButton) { if (S.stack.length) tg.BackButton.show(); else tg.BackButton.hide(); }
}
function openTab(id) {
  S.tab = id;
  S.stack = [];
  syncChrome();
  renderTabs();
  render(S.tabs.find((t) => t.id === id).screen);
}
function push(fn) { S.stack.push(fn); syncChrome(); render(fn); }
function replaceTop(fn) { S.stack[S.stack.length - 1] = fn; render(fn); }
function pop() {
  S.stack.pop();
  syncChrome();
  render(S.stack.length ? S.stack[S.stack.length - 1] : S.tabs.find((t) => t.id === S.tab).screen);
}
if (tg && tg.BackButton) tg.BackButton.onClick(pop);

function renderTabs() {
  tabsEl.hidden = false;
  tabsEl.replaceChildren(...S.tabs.map((t) =>
    h('button', { class: t.id === S.tab ? 'on' : '', onclick: () => { haptic('select'); openTab(t.id); } },
      h('span', null, t.icon), t.label)));
}

// ---------- umumiy bo'laklar ----------
const STATUS = {
  submitted: { icon: '🟢', text: 'Topshirilgan' },
  returned: { icon: '🔁', text: 'Qaytarilgan' },
  missing: { icon: '🔴', text: 'Topshirilmagan' },
};
const scoreClass = (s) => (s >= 8 ? 'ok' : s >= 5 ? 'warn' : 'bad');

function fileSize(n) {
  return n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
}

function notifyBanner() {
  if (S.me.can_message || S.me.role !== 'student') return null;
  const box = h('div', { class: 'banner' },
    h('div', { class: 't' }, '🔔 Eslatma va baholar haqida xabar olish'),
    h('div', { class: 'd' }, "Bot sizga yozishi uchun ruxsat bering. Bo'lmasa, baho va eslatmalarni ko'rmaysiz."),
    h('div', { style: 'margin-top:10px' }, h('button', { class: 'btn', onclick: askWriteAccess }, 'Ruxsat berish')));
  async function askWriteAccess() {
    const done = async () => {
      try {
        const r = await api('/api/write-access', { method: 'POST', json: {} });
        if (r.can_message) { S.me.can_message = true; box.remove(); toast('Tayyor ✅', 'success'); return; }
      } catch (e) { /* pastga */ }
      openBot();
    };
    const openBot = () => {
      const url = `https://t.me/${S.me.bot}`;
      if (tg && tg.openTelegramLink) tg.openTelegramLink(url); else window.open(url, '_blank');
      toast("Botda /start ni bosing, so'ng Mini App'ni qayta oching");
    };
    if (tg && tg.requestWriteAccess) tg.requestWriteAccess((allowed) => { if (allowed) done(); else openBot(); });
    else openBot();
  }
  return box;
}

// =====================================================================
//                              O'QUVCHI
// =====================================================================
async function tasksScreen() {
  const { tasks } = await api('/api/tasks');
  S.tasks = tasks;
  const done = tasks.filter((t) => t.status === 'submitted').length;
  const out = [
    h('h1', null, 'Vazifalar'),
    h('p', { class: 'sub' }, `${S.me.week} · topshirilgan ${done}/${tasks.length}`),
    notifyBanner(),
  ];
  if (!tasks.length) {
    out.push(msgView('🎉', "Hozircha vazifa yo'q", "O'qituvchi yangi vazifa qo'shganda shu yerda ko'rinadi"));
    return h('div', null, out);
  }
  out.push(h('div', { class: 'group' }, tasks.map((t) => {
    const st = STATUS[t.status];
    return h('div', { class: 'row tap', onclick: () => push(() => taskScreen(t.id)) },
      h('div', { class: 'ico' }, st.icon),
      h('div', { class: 'main' },
        h('div', { class: 't' }, t.title),
        h('div', { class: 'd' }, t.status === 'returned' && t.note ? `💬 ${t.note}` : t.comment ? `💬 ${t.comment}` : st.text)),
      h('div', { class: 'end' },
        t.graded ? h('span', { class: 'pill ' + scoreClass(t.score) }, `${fmt(t.score)}/10`)
          : t.status === 'submitted' ? h('span', { class: 'pill' }, 'Tekshirilmoqda') : null),
      h('span', { class: 'chev' }));
  })));
  return h('div', null, out);
}

async function taskScreen(id) {
  let task = S.tasks.find((t) => t.id === id);
  if (!task) { S.tasks = (await api('/api/tasks')).tasks; task = S.tasks.find((t) => t.id === id); }
  if (!task) return msgView('🤷', 'Vazifa topilmadi', null, h('button', { class: 'btn sec', onclick: pop }, 'Orqaga'));
  const st = STATUS[task.status];
  const picked = [];
  const text = h('textarea', { class: 'field', rows: '4', placeholder: 'Izoh yoki havola (ixtiyoriy)', maxlength: '3000' });
  const input = h('input', { type: 'file', multiple: true, hidden: true });
  const list = h('div', { class: 'group', hidden: true });
  const prog = h('div', { class: 'prog', hidden: true }, h('i'));
  const status = h('div', { class: 'note', hidden: true });
  const send = h('button', { class: 'btn', disabled: true, onclick: submit }, '📤 Yuborish');

  const refresh = () => {
    list.hidden = !picked.length;
    list.replaceChildren(...picked.map((f, i) =>
      h('div', { class: 'row' },
        h('div', { class: 'ico' }, f.type.startsWith('image/') ? '🖼' : f.type.startsWith('video/') ? '🎬' : f.type.startsWith('audio/') ? '🎧' : '📄'),
        h('div', { class: 'main' }, h('div', { class: 't' }, f.name), h('div', { class: 'd' }, fileSize(f.size))),
        h('button', { class: 'x', 'aria-label': "Olib tashlash", onclick: () => { picked.splice(i, 1); refresh(); } }, '×'))));
    send.disabled = !picked.length && !text.value.trim();
  };
  text.addEventListener('input', refresh);
  input.addEventListener('change', () => {
    for (const f of input.files) {
      if (f.size > S.me.max_file_mb * 1048576) {
        toast(`«${f.name}» ${S.me.max_file_mb} MB dan katta. Havolasini matnga yozing`, 'error');
        continue;
      }
      if (picked.length < S.me.max_files) picked.push(f);
    }
    input.value = '';
    refresh();
  });

  async function submit() {
    const form = new FormData();   // task_id va text fayllardan oldin bo'lishi shart
    form.append('task_id', String(task.id));
    form.append('text', text.value.trim());
    picked.forEach((f) => form.append('files', f, f.name));
    send.disabled = true;
    prog.hidden = false;
    status.hidden = false;
    status.textContent = 'Yuborilmoqda…';
    try {
      await api('/api/submit', {
        form,
        progress: (p) => {
          prog.firstChild.style.width = Math.round(p * 100) + '%';
          status.textContent = p < 1 ? `Yuborilmoqda… ${Math.round(p * 100)}%` : 'Saqlanmoqda, biroz kuting…';
        },
      });
      toast('Ishingiz qabul qilindi ✅', 'success');
      pop();
    } catch (e) {
      prog.hidden = true;
      status.hidden = true;
      send.disabled = false;
      toast(e.message, 'error');
    }
  }

  return h('div', null,
    h('h1', null, task.title),
    h('p', { class: 'sub' }, `${st.icon} ${st.text}${task.graded ? ` · ${fmt(task.score)}/10` : ''}`),
    task.description ? h('div', { class: 'group' }, h('div', { class: 'row' }, h('div', { class: 'd', style: 'color:var(--text)' }, task.description))) : null,
    task.comment ? h('div', { class: 'banner', style: 'margin-top:12px' }, h('div', { class: 't' }, "💬 O'qituvchi izohi"), h('div', { class: 'd' }, task.comment)) : null,
    task.status === 'returned' ? h('div', { class: 'banner', style: 'margin-top:12px' }, h('div', { class: 't' }, '🔁 Ish qaytarilgan'), h('div', { class: 'd' }, task.note || "Qayta bajarib topshiring.")) : null,
    h('h2', null, task.status === 'submitted' ? "Qo'shimcha topshirish" : 'Topshirish'),
    h('div', { class: 'stack' },
      text,
      list,
      h('button', { class: 'btn sec', onclick: () => input.click() }, '📎 Fayl tanlash (rasm, video, PDF…)'),
      input, prog, status, send),
    h('p', { class: 'note' }, `Har bir fayl ${S.me.max_file_mb} MB gacha, bir martada ${S.me.max_files} tagacha. Katta videoni Google Drive yoki YouTube havolasi qilib matnga yozing.`));
}

async function statsScreen() {
  const d = await api('/api/stats');
  const peak = Math.max(10, ...d.series.map((s) => s.value));
  return h('div', null,
    h('h1', null, 'Natijam'),
    h('p', { class: 'sub' }, S.me.name),
    h('div', { class: 'kpis' },
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.summary.total), h('div', { class: 'l' }, 'Topshirilgan')),
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.summary.graded), h('div', { class: 'l' }, 'Baholangan')),
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, fmt(d.summary.avg)), h('div', { class: 'l' }, "O'rtacha baho"))),
    h('h2', null, 'Shu hafta'),
    d.week
      ? h('div', { class: 'kpis' },
        h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.week.total), h('div', { class: 'l' }, 'Ish')),
        h('div', { class: 'kpi' }, h('div', { class: 'n' }, fmt(d.week.points)), h('div', { class: 'l' }, 'Ball')),
        h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.week.rank ? `${d.week.rank}/${d.week.of}` : '—'), h('div', { class: 'l' }, "Reytingdagi o'rin")))
      : h('div', { class: 'group' }, h('div', { class: 'row' }, h('div', { class: 'd' }, "Bu hafta hali ish topshirmagansiz"))),
    h('h2', null, "Oxirgi haftalar bo'yicha o'rtacha baho"),
    d.series.length
      ? h('div', null,
        h('div', { class: 'cols' }, d.series.map((s) =>
          h('div', { class: 'col' }, h('span', null, fmt(s.value)), h('i', { style: `height:${Math.max(2, (s.value / peak) * 100)}%` })))),
        h('div', { class: 'labels' }, d.series.map((s) => h('span', null, s.label))))
      : h('div', { class: 'group' }, h('div', { class: 'row' }, h('div', { class: 'd' }, "Hali baholangan ishlar yo'q"))));
}

// =====================================================================
//                              O'QITUVCHI
// =====================================================================
const FILTERS = [['p', '⏳ Tekshirilmagan'], ['d', '✅ Tekshirilgan'], ['r', '🔁 Qaytarilgan'], ['a', '📚 Hammasi']];
const matches = (f, t) => f === 'a' || (f === 'p' && t.p > 0) || (f === 'd' && t.p === 0 && t.g > 0) || (f === 'r' && t.r > 0);

async function reviewScreen() {
  const { tasks } = await api('/api/admin/review');
  if (!S.rf) S.rf = tasks.some((t) => t.p > 0) ? 'p' : 'a';
  const shown = tasks.filter((t) => matches(S.rf, t));
  const pend = tasks.reduce((n, t) => n + t.p, 0);
  return h('div', null,
    h('h1', null, 'Tekshirish'),
    h('p', { class: 'sub' }, `Tekshirilmagan ishlar: ${pend}`),
    h('div', { class: 'chips' }, FILTERS.map(([k, label]) =>
      h('button', { class: 'chip' + (S.rf === k ? ' on' : ''), onclick: () => { S.rf = k; haptic('select'); render(current); } }, label))),
    shown.length
      ? h('div', { class: 'group' }, shown.map((t) =>
        h('div', { class: 'row tap', onclick: () => push(() => taskPanel(t.id)) },
          h('div', { class: 'ico' }, t.p ? '⏳' : t.r ? '🔁' : t.g ? '✅' : '⚪'),
          h('div', { class: 'main' }, h('div', { class: 't' }, t.title), h('div', { class: 'd' }, `⏳ ${t.p}  ·  ✅ ${t.g}  ·  🔁 ${t.r}`)),
          h('span', { class: 'chev' }))))
      : msgView('📭', "Bu bo'limda ish yo'q", 'Boshqa filtrni tanlang'));
}

function nameList(title, rows, withAvg) {
  if (!rows.length) return null;
  return h('div', null,
    h('h2', null, `${title} (${rows.length})`),
    h('div', { class: 'group' }, rows.map((r) =>
      h('div', { class: 'row' },
        h('div', { class: 'main' }, h('div', { class: 't' }, withAvg ? r.name : r)),
        withAvg && r.avg != null ? h('div', { class: 'end' }, h('span', { class: 'pill ' + scoreClass(r.avg) }, `${fmt(r.avg)}/10`)) : null))));
}

async function taskPanel(id) {
  const d = await api(`/api/admin/task/${id}`);
  return h('div', null,
    h('h1', null, d.task.title),
    d.task.description ? h('p', { class: 'sub' }, d.task.description) : null,
    h('div', { class: 'kpis' },
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.pending.length), h('div', { class: 'l' }, 'Tekshirilmagan')),
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.graded.length), h('div', { class: 'l' }, 'Baholangan')),
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.missing.length + d.returned.length), h('div', { class: 'l' }, 'Qolgan'))),
    h('div', { class: 'btns' },
      d.pending.length ? h('button', { class: 'btn', onclick: () => push(() => reviewWork(id, 'p', 0)) }, '▶️ Tekshirishni boshlash') : null,
      d.graded.length ? h('button', { class: 'btn sec', onclick: () => push(() => reviewWork(id, 'g', 0)) }, '✏️ Qayta ko‘rish') : null),
    nameList('⏳ Tekshirilmagan', d.pending, true),
    nameList('✅ Baholangan', d.graded, true),
    nameList('🔁 Qaytarilgan', d.returned, true),
    nameList('🔴 Topshirmaganlar', d.missing, false));
}

// Faylni Telegramdan (server orqali) olib ko'rsatadi. Sarlavha bilan olinadi — initData havolada yurmaydi.
async function loadMedia(f, holder) {
  const sendToChat = async () => {
    try { await api('/api/admin/send-file', { json: { sub_id: f.id } }); toast('Fayl bot chatiga yuborildi ✅', 'success'); }
    catch (e) { toast(e.message, 'error'); }
  };
  const fallback = (msg) => holder.replaceChildren(h('div', { class: 'pad' },
    h('div', { class: 'd', style: 'margin-bottom:10px' }, msg),
    h('button', { class: 'btn sec', onclick: sendToChat }, '📨 Botga yuborish')));
  try {
    const blob = await api(`/api/file/${f.id}`, { blob: true });
    const url = URL.createObjectURL(blob);
    blobUrls.push(url);
    const t = blob.type || '';
    if (t.startsWith('image/')) holder.replaceChildren(h('img', { src: url, alt: '' }));
    else if (t.startsWith('video/')) holder.replaceChildren(h('video', { src: url, controls: true, playsinline: true, preload: 'metadata' }));
    else if (t.startsWith('audio/')) holder.replaceChildren(h('div', { class: 'pad' }, h('audio', { src: url, controls: true })));
    else fallback("📄 Bu fayl turini shu yerda ochib bo'lmaydi.");
  } catch (e) {
    fallback(e.code === 'too_big' ? '📦 Fayl 20 MB dan katta, shu yerda ko‘rsatib bo‘lmaydi.' : e.message);
  }
}

async function reviewWork(scope, mode, after) {
  const g = await api(`/api/admin/next?task=${scope}&after=${after}&mode=${mode}`);
  if (g.done) {
    return msgView('🎉', mode === 'g' ? "Baholanganlarning hammasi ko'rib chiqildi" : 'Hammasi tekshirildi!',
      g.skipped ? `${g.skipped} ta ish o'tkazib yuborilgan` : null,
      h('button', { class: 'btn sec', onclick: pop }, 'Orqaga'));
  }
  const next = (after2) => replaceTop(() => reviewWork(scope, mode, after2));
  const files = g.files.map((f) => {
    if (f.kind === 'text') return h('div', { class: 'text-file' }, f.text);
    const holder = h('div', { class: 'media' }, h('div', { class: 'pad d' }, 'Yuklanmoqda…'));
    if (f.kind !== 'document') loadMedia(f, holder);
    else {
      holder.replaceChildren(h('div', { class: 'pad' },
        h('div', { class: 't', style: 'margin-bottom:10px' }, '📄 Hujjat'),
        h('div', { class: 'btns', style: 'margin-top:0' },
          h('button', { class: 'btn sec', onclick: () => { holder.replaceChildren(h('div', { class: 'pad d' }, 'Yuklanmoqda…')); loadMedia(f, holder); } }, '👁 Ko‘rish'),
          h('button', { class: 'btn sec', onclick: async () => {
            try { await api('/api/admin/send-file', { json: { sub_id: f.id } }); toast('Fayl bot chatiga yuborildi ✅', 'success'); }
            catch (e) { toast(e.message, 'error'); }
          } }, '📨 Botga yuborish'))));
    }
    return holder;
  });

  async function act(path, payload, okMsg) {
    try {
      const r = await api(path, { json: { first: g.first, last: g.last, mode, ...payload } });
      toast(okMsg + (r.notified ? '' : " (o'quvchiga xabar bormadi)"), 'success');
      next(r.after);
    } catch (e) {
      toast(e.message, 'error');
      if (e.code === 'reviewed') next(g.last);
    }
  }
  function askReturn() {
    const note = h('textarea', { class: 'field', rows: '3', placeholder: 'Sabab (ixtiyoriy)', maxlength: '500' });
    const close = sheet([
      h('h1', null, '🔁 Ishni qaytarish'),
      note,
      h('div', { class: 'btns' },
        h('button', { class: 'btn sec', onclick: () => close() }, 'Bekor qilish'),
        h('button', { class: 'btn', onclick: () => { close(); act('/api/admin/return', { note: note.value.trim() }, 'Ish qaytarildi 🔁'); } }, 'Qaytarish')),
    ]);
    setTimeout(() => note.focus(), 50);
  }

  const comment = h('textarea', { class: 'field', rows: '2', placeholder: "💬 Izoh (ixtiyoriy) — o'quvchiga baho bilan birga boradi", maxlength: '500' });
  return h('div', null,
    h('h1', null, g.student),
    h('p', { class: 'sub' }, `📌 ${g.task_title} · 🗓 ${g.date}` + (g.left != null ? ` · yana ${g.left} ta` : '') + (g.current != null ? ` · hozirgi baho: ${fmt(g.current)}` : '')),
    h('div', { class: 'files' }, files),
    h('h2', null, g.current != null ? 'Yangi baho' : 'Baho (0–10)'),
    comment,
    h('div', { class: 'scores', style: 'margin-top:10px' }, Array.from({ length: 11 }, (_, i) =>
      h('button', { class: 'sc' + (g.current === i ? ' cur' : ''), onclick: () => act('/api/admin/grade', { score: i, comment: comment.value.trim() }, `Baho: ${i}/10 ✅`) }, i))),
    h('div', { class: 'btns' },
      h('button', { class: 'btn danger', onclick: askReturn }, '🔁 Qaytarish'),
      h('button', { class: 'btn sec', onclick: () => next(g.last) }, "⏭ O'tkazish")));
}

async function studentsScreen() {
  const d = await api(`/api/admin/students?task=${S.sb.task}&status=${S.sb.status}`);
  const MARK = { ok: '🟢', ret: '🔁', miss: '🔴', none: '⚪' };
  const taskSel = h('select', { class: 'field', onchange: (e) => { S.sb.task = +e.target.value; render(current); } },
    h('option', { value: '0' }, `Hamma vazifalar (${d.tasks.length})`),
    d.tasks.map((t) => h('option', { value: String(t.id), selected: t.id === d.task_id }, t.title)));
  const STATUSES = [['a', `Hammasi ${d.total}`], ['g', `✅ ${d.n_ok}`], ['r', `🔴 ${d.n_bad}`]];
  return h('div', null,
    h('h1', null, "O'quvchilar"),
    h('p', { class: 'sub' }, 'Shu haftaning vazifalari bo‘yicha holat'),
    d.tasks.length ? taskSel : null,
    h('div', { class: 'chips', style: 'margin-top:10px' }, STATUSES.map(([k, label]) =>
      h('button', { class: 'chip' + (d.status === k ? ' on' : ''), onclick: () => { S.sb.status = k; haptic('select'); render(current); } }, label))),
    d.rows.length
      ? h('div', { class: 'group' }, d.rows.map((r) =>
        h('div', { class: 'row' },
          h('div', { class: 'ico' }, MARK[r.mark]),
          h('div', { class: 'main' },
            h('div', { class: 't' }, r.name),
            !r.started ? h('div', { class: 'd' }, '⚠️ Botga /start bosmagan — xabar yetmaydi') : null,
            r.marks ? h('div', { class: 'd' }, r.marks.map((m) => MARK[m]).join(' ')) : null),
          h('div', { class: 'end' }, r.graded ? h('span', { class: 'pill ' + scoreClass(r.score) }, `${fmt(r.score)}/10`) : r.mark === 'ok' && d.task_id ? h('span', { class: 'pill' }, 'Kutilmoqda') : null))))
      : msgView('🙌', "Bu bo'limda o'quvchi yo'q"));
}

async function reportScreen() {
  const d = await api(`/api/admin/report?offset=${S.ro}`);
  const total = d.submitted_slots + d.missing_slots;
  const pct = total ? Math.round((d.submitted_slots / total) * 100) : 0;
  async function sendToGroup() {
    if (!(await confirmDialog('Hisobotni guruhga yuborasizmi?'))) return;
    try { await api('/api/admin/report/send', { json: { offset: S.ro } }); toast('Hisobot guruhga yuborildi ✅', 'success'); }
    catch (e) { toast(e.message, 'error'); }
  }
  return h('div', null,
    h('h1', null, 'Hisobot'),
    h('p', { class: 'sub' }, d.period),
    h('div', { class: 'chips' }, [[0, 'Shu hafta'], [1, "O'tgan hafta"]].map(([k, label]) =>
      h('button', { class: 'chip' + (S.ro === k ? ' on' : ''), onclick: () => { S.ro = k; haptic('select'); render(current); } }, label))),
    h('div', { class: 'kpis' },
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, `${d.active}/${d.students}`), h('div', { class: 'l' }, 'Faol')),
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, d.tasks_count), h('div', { class: 'l' }, 'Vazifalar')),
      h('div', { class: 'kpi' }, h('div', { class: 'n' }, pct + '%'), h('div', { class: 'l' }, 'Bajarilgan'))),
    h('h2', null, 'Reyting'),
    d.ranking.length
      ? h('div', { class: 'group' }, d.ranking.map((r, i) =>
        h('div', { class: 'row' },
          h('div', { class: 'ico' }, ['🥇', '🥈', '🥉'][i] || String(i + 1)),
          h('div', { class: 'main' },
            h('div', { class: 't' }, r.name),
            h('div', { class: 'd' }, `📤 ${r.total} ta · 🏅 ${fmt(r.points)} ball`),
            h('div', { class: 'bar' }, h('i', { style: `width:${Math.min(100, (r.avg || 0) * 10)}%` }))),
          h('div', { class: 'end' }, r.avg != null ? h('span', { class: 'pill ' + scoreClass(r.avg) }, `${fmt(r.avg)}/10`) : '—'))))
      : h('div', { class: 'group' }, h('div', { class: 'row' }, h('div', { class: 'd' }, "O'quvchilar yo'q"))),
    d.tasks.length ? h('div', null,
      h('h2', null, 'Vazifalar bo‘yicha'),
      h('div', { class: 'group' }, d.tasks.map((t) => {
        const all = t.done + t.missing;
        return h('div', { class: 'row' },
          h('div', { class: 'main' }, h('div', { class: 't' }, t.title),
            h('div', { class: 'bar g' }, h('i', { style: `width:${all ? (t.done / all) * 100 : 0}%` }))),
          h('div', { class: 'end' }, `${t.done}/${all}`));
      }))) : null,
    d.silent.length ? nameList('❗ Hech narsa topshirmaganlar', d.silent, false) : null,
    h('div', { style: 'margin-top:16px' }, h('button', { class: 'btn', onclick: sendToGroup }, '📣 Guruhga yuborish')));
}

const PERIODS = [['w0', 'Shu hafta'], ['w1', "O'tgan hafta"], ['m', 'Shu oy'], ['all', 'Hammasi']];

async function manageScreen() {
  const title = h('input', { class: 'field', placeholder: 'Vazifa nomi', maxlength: '120' });
  const desc = h('textarea', { class: 'field', rows: '4', placeholder: 'Tavsif (ixtiyoriy)', maxlength: '2000' });
  const create = h('button', { class: 'btn', onclick: async () => {
    if (!title.value.trim()) { toast('Vazifa nomini yozing', 'error'); return; }
    create.disabled = true;
    try {
      const r = await api('/api/admin/task', { json: { title: title.value.trim(), description: desc.value.trim() } });
      toast(r.announced ? "Vazifa e'lon qilindi 📌" : "Vazifa qo'shildi, lekin guruhga yuborilmadi", r.announced ? 'success' : 'warning');
      title.value = ''; desc.value = ''; S.rf = null;
    } catch (e) { toast(e.message, 'error'); }
    create.disabled = false;
  } }, "📌 E'lon qilish");

  const call = async (path, json, okMsg) => {
    try { await api(path, { method: 'POST', json: json || {} }); toast(okMsg, 'success'); }
    catch (e) { toast(e.message, 'error'); }
  };

  const file = h('input', { type: 'file', hidden: true });
  file.addEventListener('change', async () => {
    if (!file.files.length) return;
    const form = new FormData();
    form.append('file', file.files[0]);
    file.value = '';
    try {
      const p = await api('/api/admin/restore/preview', { form });
      if (!(await confirmDialog(`Zaxirada: ${p.students} o'quvchi, ${p.tasks} vazifa, ${p.submissions} ish.\nHozirgi ma'lumotlar almashtiriladi (avval zaxirasi chatga yuboriladi). Davom etasizmi?`))) return;
      const r = await api('/api/admin/restore/confirm', { json: { token: p.token } });
      toast('Ma\'lumotlar tiklandi ✅', 'success');
      S.rf = null;
      return r;
    } catch (e) { toast(e.message, 'error'); }
  });

  return h('div', null,
    h('h1', null, 'Boshqaruv'),
    h('h2', null, 'Yangi vazifa'),
    h('div', { class: 'stack' }, title, desc, create),
    h('p', { class: 'note' }, "Vazifa guruhga «Topshirish» tugmasi bilan e'lon qilinadi."),
    h('h2', null, 'Excel statistika'),
    h('div', { class: 'chips', style: 'flex-wrap:wrap' }, PERIODS.map(([k, label]) =>
      h('button', { class: 'chip', onclick: () => call('/api/admin/excel', { period: k }, 'Excel fayl bot chatiga yuborildi 📥') }, label))),
    h('h2', null, "Zaxira"),
    h('div', { class: 'stack' },
      h('button', { class: 'btn sec', onclick: () => call('/api/admin/backup', {}, 'Zaxira bot chatiga yuborildi 💾') }, '💾 Zaxira nusxasini olish'),
      h('button', { class: 'btn danger', onclick: () => file.click() }, '♻️ Zaxiradan tiklash'),
      file),
    h('p', { class: 'note' }, 'Fayllar sizning bot bilan suhbatingizga yuboriladi. Zaxira har kuni tunda ham avtomatik yuboriladi.'));
}

// ---------- reyting (o'quvchi va o'qituvchi uchun umumiy) ----------
const BOARD = [['w', 'Hafta'], ['m', 'Oy'], ['all', 'Hammasi']];
const MEDAL = { 1: '🥇', 2: '🥈', 3: '🥉' };
async function leaderboardScreen() {
  const d = await api(`/api/leaderboard?period=${S.lb}`);
  const row = (r) => h('div', { class: 'row' + (r.me ? ' me' : '') },
    h('div', { class: 'ico' }, MEDAL[r.rank] || String(r.rank)),
    h('div', { class: 'main' },
      h('div', { class: 't' }, r.name + (r.me ? ' (siz)' : '')),
      h('div', { class: 'd' }, `${r.tasks} ta ish · o'rtacha ${fmt(r.avg)}`)),
    h('div', { class: 'end' }, h('span', { class: 'pill ' + (r.points > 0 ? 'ok' : '') }, `${fmt(r.points)} ball`)));
  return h('div', null,
    h('h1', null, '🏆 Reyting'),
    h('p', { class: 'sub' }, `${d.label} · ${d.total} ta o'quvchi`),
    h('div', { class: 'chips' }, BOARD.map(([k, label]) =>
      h('button', { class: 'chip' + (S.lb === k ? ' on' : ''), onclick: () => { S.lb = k; haptic('select'); render(leaderboardScreen); } }, label))),
    d.top.length
      ? h('div', { class: 'group' }, d.top.map(row))
      : msgView('📭', "Hali ma'lumot yo'q", "Ishlar baholangach, reyting shu yerda ko'rinadi"),
    d.mine ? h('div', null, h('h2', null, 'Sizning o‘rningiz'), h('div', { class: 'group' }, row(d.mine))) : null,
    h('p', { class: 'note' }, "Ball — har vazifa uchun olingan baholar yig'indisi. Teng ballda o'rin bir xil."));
}

// ---------- ishga tushirish ----------
async function boot() {
  if (!INIT) {
    setView(msgView('📱', 'Telegram ichida oching', 'Bu ilova faqat Telegram Mini App sifatida ishlaydi. Botga /start yuboring va tugmani bosing.'));
    return;
  }
  setView(spinner());
  try { S.me = await api('/api/me'); }
  catch (e) { setView(errorView(e, boot)); return; }
  S.tabs = S.me.role === 'admin'
    ? [{ id: 'review', icon: '📝', label: 'Tekshirish', screen: reviewScreen },
       { id: 'students', icon: '👥', label: "O'quvchilar", screen: studentsScreen },
       { id: 'board', icon: '🏆', label: 'Reyting', screen: leaderboardScreen },
       { id: 'report', icon: '📊', label: 'Hisobot', screen: reportScreen },
       { id: 'manage', icon: '⚙️', label: 'Boshqaruv', screen: manageScreen }]
    : [{ id: 'tasks', icon: '📋', label: 'Vazifalar', screen: tasksScreen },
       { id: 'board', icon: '🏆', label: 'Reyting', screen: leaderboardScreen },
       { id: 'stats', icon: '📊', label: 'Natijam', screen: statsScreen }];
  openTab(S.tabs[0].id);
}
boot();
})();
