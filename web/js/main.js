// Khởi động giao diện: thanh bên, chuyển trang theo #địa-chỉ, kiểm tra kết nối 5 s/lần, sự kiện thời gian thực (SSE), mã PIN.
import { api, onAuthRequired, CLIENT_ID } from './api.js';
import { $, icon, toast } from './util.js';
import { S, loadBase, handleErr } from './state.js';
import * as home from './pages/home.js';
import * as history from './pages/history.js';
import * as add from './pages/add.js';
import * as settings from './pages/settings.js';

const PAGES = {
  '': { label: 'Bảng điều khiển', icon: 'home', page: home },
  'lich-su': { label: 'Lịch sử lệnh', icon: 'history', page: history },
  'them-thiet-bi': { label: 'Thêm thiết bị', icon: 'add', page: add },
  'cai-dat': { label: 'Cài đặt', icon: 'gear', page: settings },
};
const cur = () => { const h = location.hash.replace(/^#/, ''); return h in PAGES ? h : ''; };

function paintNav() {
  const n = (S.system && S.system.captures_new) || 0;
  $('#nav').innerHTML = Object.entries(PAGES).map(([h, p]) => `<a href="#${h}"${cur() === h ? ' aria-current="page"' : ''}>${icon(p.icon, 20)}<span>${p.label}</span>
    ${h === 'cai-dat' && n ? `<span class="badge" aria-label="${n} tín hiệu chờ gán">${n}</span>` : ''}</a>`).join('');
}

function paintStatus() {
  const tx = $('#st-tx'), dtx = $('#dot-tx'), vo = $('#st-voice'), dvo = $('#dot-voice');
  if (S.online === false) {
    tx.textContent = vo.textContent = 'Mất kết nối bộ trung tâm';
    dtx.className = dvo.className = 'dot bad';
    return;
  }
  const on = S.slaves.filter((s) => s.online).length;
  tx.textContent = on ? 'Đã kết nối' + (on > 1 ? ` (${on})` : '') : S.slaves.length ? 'Mất kết nối' : 'Chưa có';
  dtx.className = 'dot ' + (on ? 'ok' : S.slaves.length ? 'bad' : '');
  const module = S.system && S.system.voice_module === 'ok';
  vo.textContent = module ? 'Sẵn sàng' : 'Micro chưa nối';
  dvo.className = 'dot ' + (module ? 'ok' : '');
}

function render() {
  paintNav();
  const main = $('#main');
  if (S.auth && S.auth.required && !S.auth.ok) return;
  if (!S.loaded) { main.innerHTML = '<p class="muted" style="padding:8px">Đang tải…</p>'; return; }
  PAGES[cur()].page.render(main);
}
S.hooks.render = render;

async function poll() {
  try {
    const st = await api('GET', '/api/system');
    const was = S.online;
    S.system = st;
    S.online = true;
    if (was === false) { toast('Đã kết nối lại'); await loadBase(); render(); }
    paintNav();
    settings.onSystem();
  } catch (e) {
    S.online = e.status === 401 ? true : false;    // 401: vẫn kết nối được, chỉ là chưa nhập PIN
  }
  paintStatus();
}
S.hooks.poll = poll;

// ---------- Sự kiện thời gian thực ----------
let es = null;
function connectEvents() {
  if (!window.EventSource) return;
  if (es) es.close();
  es = new EventSource('/api/events');
  const on = (name, fn) => es.addEventListener(name, (e) => { try { fn(JSON.parse(e.data)); } catch (x) { console.error(x); } });
  on('device_state', (x) => {
    const d = S.devices.find((v) => v.id === x.device_id);
    if (d) { d.state = x.state; home.onState(); }
  });
  on('history', (h) => {
    if (h.status === 'ok' && h.label) { S.lastSent = `${h.label} → ${h.device_name}`; home.paintLast(); }
    history.onHistory(h);
  });
  on('voice', (v) => {
    if (v.client === CLIENT_ID) return;             // câu do chính tab này gửi: đã hiện kết quả
    if (v.state === 'listening') home.voiceListening();
    else if (v.state === 'processing') home.voiceProcessing(v);
    else if (v.state === 'result') home.showResult(v);
  });
  on('slave', (s) => {
    const o = S.slaves.find((x) => x.id === s.id);
    if (o) Object.assign(o, s); else S.slaves.push(s);
    paintStatus();
    settings.onSlave();
  });
  on('timers', () => home.loadTimers());
  on('capture', () => { if (S.system) S.system.captures_new = (S.system.captures_new || 0) + 1; paintNav(); settings.onCapture(); });
  on('changed', (x) => { if (x.client !== CLIENT_ID) syncSoon(); });
}

// Máy khác vừa sửa phòng / thiết bị…: tải lại, vẽ lại nếu không làm gián đoạn người dùng
let syncT;
function syncSoon() {
  clearTimeout(syncT);
  syncT = setTimeout(async () => {
    try { await loadBase(); } catch (e) { return; }
    home.loadTimers();              // đổi tên / xóa thiết bị cũng đổi danh sách hẹn giờ
    const busy = $('dialog[open]') || (document.activeElement && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName));
    paintStatus();
    if (busy) return;
    if (cur() === '') home.paint();
    else if (cur() === 'cai-dat') settings.paint();
    else if (cur() === 'them-thiet-bi') add.refresh();
  }, 400);
}

// ---------- Mã PIN ----------
function showLogin() {
  S.auth = { required: true, ok: false };
  const main = $('#main');
  if ($('#lf')) return;
  main.innerHTML = `<div class="login"><form id="lf" novalidate>
    <div class="brand" style="padding:0"><div class="logo">${icon('logo', 22)}</div><div class="brand-text"><span class="brand-name">IR Voice</span><span class="brand-sub">Điều khiển hồng ngoại</span></div></div>
    <h1 style="font-size:24px">Nhập mã PIN</h1>
    <p class="muted">Bộ trung tâm yêu cầu mã PIN trước khi điều khiển. Trình duyệt này sẽ được nhớ.</p>
    <div class="field"><label for="pin">Mã PIN</label><input id="pin" class="inp" type="password" inputmode="numeric" autocomplete="current-password" maxlength="12"></div>
    <p class="err" id="le" role="alert"></p>
    <button class="btn pri lg">Đăng nhập</button></form></div>`;
  $('#lf').onsubmit = async (e) => {
    e.preventDefault();
    const inp = $('#pin'), pin = inp.value.trim();
    if (!pin) { $('#le').textContent = 'Nhập mã PIN.'; return; }
    try {
      S.auth = await api('POST', '/api/login', { pin });
      await start();
    } catch (err) {
      $('#le').textContent = err.status === 0 ? 'Không kết nối được bộ trung tâm.' : err.message;
      inp.select();
    }
  };
  $('#pin').focus();
}
onAuthRequired(showLogin);

async function start() {
  try { await loadBase(); } catch (e) { if (e.code !== 'auth') handleErr(e); }
  render();
  if (cur() !== '') home.loadTimers();
  connectEvents();
  poll();
}

window.addEventListener('hashchange', () => { render(); window.scrollTo(0, 0); $('#main').focus({ preventScroll: true }); });

paintNav();
api('GET', '/api/auth').then((a) => {
  S.auth = a;
  if (a.required && !a.ok) { showLogin(); poll(); } else start();
}, () => start());
setInterval(poll, 5000);

