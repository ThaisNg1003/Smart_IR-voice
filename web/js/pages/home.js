// Trang "Bảng điều khiển": thanh giọng nói, lọc phòng, thẻ thiết bị, bảng điều khiển thiết bị đang chọn.
import { api } from '../api.js';
import { S, typeOf, roomName, handleErr, selectDevice, device } from '../state.js';
import { $, esc, icon, lowerFirst } from '../util.js';
import { learnDialog } from '../learn.js';
import * as V from '../voice.js';

let el = null;
const queues = {};          // id thiết bị → chuỗi thao tác (bấm nhanh nhiều lần thì chạy lần lượt)

export function render(main) {
  main.innerHTML = `<div class="page">
    <header class="ph"><div class="ph-text"><h1>Bảng điều khiển</h1><p id="oncount"></p></div></header>
    <section class="voice" aria-label="Điều khiển bằng giọng nói">
      <div class="mic" id="mic" role="img"></div>
      <div class="vtext" id="vtext" aria-live="polite"></div>
      <div class="vside">
        <form class="vform" id="vform"><label for="cmd" class="sr">Gõ lệnh</label>
          <input id="cmd" type="text" autocomplete="off" enterkeyhint="send" placeholder="Hoặc gõ lệnh, VD: tắt máy chiếu"><button>Gửi</button></form>
        <div class="vsamples" id="vsamples"></div>
      </div>
      <div class="vtimers" id="vtimers" aria-live="polite" hidden></div>
    </section>
    <div class="chips" role="group" aria-label="Lọc theo phòng" id="rooms"></div>
    <div class="home-body">
      <div class="grid" id="grid"></div>
      <section class="detail" id="detail" aria-label="Điều khiển thiết bị đang chọn"></section>
    </div>
  </div>`;
  el = main.firstElementChild;
  el.addEventListener('click', onClick);
  $('#vform', el).addEventListener('submit', (e) => {
    e.preventDefault();
    const inp = $('#cmd', el), t = inp.value.trim();
    if (!t) return inp.focus();
    inp.value = '';
    sendCmd(t, 'typed');
  });
  paint();
  loadTimers();
}

const mounted = () => el && el.isConnected;

/** Vẽ lại mọi phần (giữ nguyên ô gõ lệnh) */
export function paint() {
  if (!mounted()) return;
  paintCount(); paintVoice(); paintSamples(); paintTimers(); paintRooms(); paintGrid(); paintDetail();
}

function selDev() { return device(S.selectedId) || S.devices[0] || null; }

function paintCount() {
  const on = S.devices.filter((d) => d.state.power).length;
  $('#oncount', el).textContent = `${on} / ${S.devices.length} thiết bị đang bật. Bấm vào thẻ để mở bảng điều khiển, hoặc ra lệnh bằng giọng nói.`;
}

// ---------- Thanh giọng nói ----------
function paintVoice() {
  if (!mounted()) return;
  const v = S.vui, listening = v.state === 'listening', mic = $('#mic', el), box = $('#vtext', el);
  mic.className = 'mic' + (listening ? ' listening pulse' : '');
  mic.setAttribute('aria-label', listening ? 'Micro ESP32-S3 đang nghe' : 'Micro ESP32-S3');
  mic.innerHTML = icon('mic', 36);
  if (listening) {
    box.innerHTML = `<div class="v-eq"><span class="v-eq-bars" aria-hidden="true">${[0, .15, .3, .45, .6].map((s) => `<span class="eq" style="animation-delay:${s}s"></span>`).join('')}</span>
      <span class="v-big">Đang nghe…</span></div><span class="v-sub">Giữ nút trên micro ESP32-S3 trong lúc nói, nói xong thả nút.</span>`;
  } else if (v.state === 'done') {
    const src = v.source === 'typed' ? 'gõ lệnh' : 'giọng nói';
    box.innerHTML = (v.text ? `<span class="v-small">Đã nhận (${src}):</span><span class="v-big">“${esc(v.text)}”</span>` : '') +
      `<div class="v-res${v.ok ? '' : ' fail'}">${icon(v.ok ? 'ok' : 'alert', 20)}<span>${esc(v.msg || '')}</span></div>`;
  } else {
    box.innerHTML = '<span class="v-big">Giữ nút trên micro ESP32-S3 rồi nói lệnh</span><span class="v-sub">Ví dụ: “Bật điều hòa 24 độ”, “Tắt tivi”, “Tăng âm lượng tivi”</span>';
  }
}

function samples() {
  const of = (t) => S.devices.filter((d) => d.type === t);
  const out = [];
  const ac = of('ac'), tv = of('tv'), pj = of('projector');
  if (ac.length) out.push(ac.length === 1 ? 'Bật điều hòa 24 độ' : `Bật ${lowerFirst(ac[0].name)} 24 độ`);
  if (tv.length) out.push(tv.length === 1 ? 'Tăng âm lượng tivi' : `Tăng âm lượng ${lowerFirst(tv[0].name)}`);
  if (pj.length) out.push(pj.length === 1 ? 'Bật máy chiếu' : `Bật ${lowerFirst(pj[0].name)}`);
  if (tv.length) out.push(tv.length === 1 ? 'Tắt tivi' : `Tắt ${lowerFirst(tv[0].name)}`);
  for (const d of of('other')) if (out.length < 4) out.push('Bật ' + lowerFirst(d.name));
  return out.length ? out.slice(0, 4) : ['Bật điều hòa 24 độ', 'Tăng âm lượng tivi', 'Bật máy chiếu', 'Tắt tivi'];
}

function paintSamples() {
  $('#vsamples', el).innerHTML = '<span class="lbl">Thử nói:</span>' +
    samples().map((t) => `<button type="button" data-act="sample" data-text="${esc(t)}">${esc(t)}</button>`).join('');
}

// Micro báo đang nghe mà quá 25 giây không có kết quả (ESP rớt mạng giữa chừng): gỡ "Đang nghe…"
let resultWait;
function waitResult() {
  clearTimeout(resultWait);
  resultWait = setTimeout(() => {
    if (S.vui.state !== 'listening') return;
    S.vui = { state: 'done', ok: false, msg: 'Pi không trả kết quả nghe. Xem dịch vụ irhub-voice.' };
    paintVoice();
  }, 25000);
}

// ---------- Hẹn giờ đang chờ ----------
export async function loadTimers() {
  try { S.timers = await api('GET', '/api/timers'); } catch (e) { return; }
  paintTimers();
}

function paintTimers() {
  const box = mounted() && $('#vtimers', el);
  if (!box) return;
  box.hidden = !S.timers.length;
  box.innerHTML = !S.timers.length ? '' : '<span class="lbl">Hẹn giờ đang chờ</span><ul>' + S.timers.map((t) => {
    const at = new Date(t.due_at).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
    const what = `${t.action === 'on' ? 'Bật' : 'Tắt'} ${t.device_name} (${t.room_name})`;
    return `<li><span><b>${at}</b> · ${esc(what)}</span>
      <button type="button" data-act="timer-cancel" data-id="${t.id}" aria-label="${esc(`Hủy hẹn giờ ${at}: ${what}`)}">Hủy</button></li>`;
  }).join('') + '</ul>';
}

async function cancelTimer(btn) {
  btn.disabled = true;
  try { await api('DELETE', `/api/timers/${btn.dataset.id}`); } catch (e) { if (e.status !== 404) handleErr(e); }
  loadTimers();
}

async function sendCmd(text, source) {
  S.vui = { state: 'done', ok: true, text, source, msg: 'Đang xử lý…' };
  paintVoice();
  try {
    showResult(await V.sendText(text, source, (selDev() || {}).id));
  } catch (e) {
    S.vui = { state: 'done', ok: false, text, source, msg: e.message };
    paintVoice();
  }
}

/** Kết quả một câu lệnh (từ trang này, hoặc từ module giọng nói qua sự kiện "voice") */
export function showResult(r) {
  clearTimeout(resultWait);
  S.vui = { state: 'done', ok: r.ok, text: r.text, source: r.source, msg: r.msg };
  if (r.ok && r.device_id) selectDevice(r.device_id);
  if (mounted()) { paintVoice(); paintGrid(); paintDetail(); }
}

export function voiceListening() {
  S.vui = { state: 'listening' };
  paintVoice();
  waitResult();
}

/** Pi đã nghe ra chữ, đang hiểu và phát */
export function voiceProcessing(v) {
  clearTimeout(resultWait);
  S.vui = { state: 'done', ok: true, text: v.text, source: v.source, msg: 'Đang xử lý…' };
  paintVoice();
}

// ---------- Phòng + thẻ thiết bị ----------
function paintRooms() {
  const all = [{ id: 'all', name: 'Tất cả', n: S.devices.length }]
    .concat(S.rooms.map((r) => ({ id: r.id, name: r.name, n: S.devices.filter((d) => d.room_id === r.id).length })));
  $('#rooms', el).innerHTML = all.map((r) => `<button type="button" class="pill" data-act="room" data-id="${r.id}" aria-pressed="${S.room === r.id}">
    ${esc(r.name)} <span class="cnt">(${r.n})</span></button>`).join('');
}

function summary(d) {
  const st = d.state, C = S.controls;
  if (!st.power) return '';
  if (d.type === 'ac') return `· ${st.temp}°C, ${(C.modes.find((m) => m.id === st.mode) || C.modes[0]).label}`;
  if (d.type === 'tv') return `· Kênh ${st.channel}, âm lượng ${st.volume}`;
  if (d.type === 'projector') return `· ${st.input}`;
  return '';
}

function card(d, selId) {
  const t = typeOf(d.type), on = d.state.power;
  return `<div class="dcard${on ? ' on' : ''}${d.id === selId ? ' sel' : ''}">
    <button type="button" class="dcard-open" data-act="select" data-id="${d.id}" aria-label="Mở bảng điều khiển ${esc(d.name)}">
      <span class="dicon">${icon(t.icon, 26)}</span>
      <span class="dname"><b>${esc(d.name)}</b><span>${esc(roomName(d.room_id))} · ${t.label}</span></span>
      <span class="dstat"><span class="dot"></span><b>${on ? 'Đang bật' : 'Đang tắt'}</b><span class="muted">${esc(summary(d))}</span></span>
    </button>
    <button type="button" class="switch" data-act="toggle" data-id="${d.id}" aria-pressed="${on}" aria-label="${on ? 'Tắt' : 'Bật'} ${esc(d.name)}"><span></span></button>
  </div>`;
}

function paintGrid() {
  if (!mounted()) return;
  const grid = $('#grid', el), sel = selDev();
  if (!S.devices.length) {
    grid.innerHTML = `<div class="empty-card"><b>Chưa có thiết bị nào</b>
      <span class="muted">Chọn loại, đặt tên, rồi cho hệ thống học tín hiệu từ điều khiển gốc.</span>
      <a class="btn pri lg" href="#them-thiet-bi">${icon('add', 20)}Thêm thiết bị</a></div>`;
    return;
  }
  const vis = S.room === 'all' ? S.devices : S.devices.filter((d) => d.room_id === S.room);
  grid.innerHTML = vis.length ? vis.map((d) => card(d, sel && sel.id)).join('') : '<p class="empty">Phòng này chưa có thiết bị.</p>';
}

// ---------- Bảng điều khiển thiết bị đang chọn ----------
const opt = (action, value, label, pressed, cls = '') =>
  `<button type="button" class="opt ${cls}" data-act="do" data-action="${action}" data-value="${esc(value)}" aria-pressed="${pressed}">${esc(label)}</button>`;
const step = (action, delta, ic, label, size = 'r48', isz = 20) =>
  `<button type="button" class="round ${size}" data-act="do" data-action="${action}" data-delta="${delta}" aria-label="${label}">${icon(ic, isz)}</button>`;
const key = (k, label, ic) =>
  `<button type="button" data-act="do" data-action="key" data-value="${k}"${ic ? ` aria-label="${label}">${icon(ic, 22)}` : `>${label}`}</button>`;

function acPanel(st, d) {
  const C = S.controls;
  const note = d.codec ? `<p class="muted" style="font-size:13px;margin:0">Điều hòa ${esc(d.codec)}: mỗi lần bấm phát một mã mang đủ nguồn, nhiệt độ, chế độ và gió. Không cần học thêm nút.</p>` : '';
  return `<div class="temp">${step('temp', -1, 'minus', 'Giảm nhiệt độ', 'r60', 24)}
      <div class="temp-val"><b>${st.temp}°C</b><span>Nhiệt độ đặt · ${C.temp_min}–${C.temp_max}°C</span></div>
      ${step('temp', 1, 'plus', 'Tăng nhiệt độ', 'r60', 24)}</div>
    <div class="group"><span class="glabel">Chế độ</span><div class="g4">${C.modes.filter((m) => !(d.cool_only && m.id === 'heat')).map((m) => opt('mode', m.id, m.label, st.mode === m.id)).join('')}</div></div>
    <div class="group"><span class="glabel">Tốc độ gió</span><div class="g4">${C.fans.map((f) => opt('fan', f.id, f.label, st.fan === f.id)).join('')}</div></div>${note}`;
}

function tvPanel(st) {
  const inputs = S.controls.inputs.tv;
  return `<div class="stepper-row">
      <div class="stepper"><span class="glabel">Âm lượng</span><div class="stepper-ctl">${step('volume', -1, 'minus', 'Giảm âm lượng')}<b>${st.volume}</b>${step('volume', 1, 'plus', 'Tăng âm lượng')}</div></div>
      <div class="stepper"><span class="glabel">Kênh</span><div class="stepper-ctl">${step('channel', -1, 'down', 'Kênh trước')}<b>${st.channel}</b>${step('channel', 1, 'up', 'Kênh sau')}</div></div>
    </div>
    <div class="tvnav">
      <div class="dpad"><span></span>${key('up', 'Lên', 'up')}<span></span>${key('left', 'Trái', 'left')}
        <button type="button" class="dok" data-act="do" data-action="key" data-value="ok">OK</button>${key('right', 'Phải', 'right')}<span></span>${key('down', 'Xuống', 'down')}<span></span></div>
      <div class="tvkeys">
        <button type="button" data-act="do" data-action="mute" data-value="toggle" aria-pressed="${!!st.mute}">${st.mute ? 'Đang tắt tiếng' : 'Tắt tiếng'}</button>
        ${key('back', 'Quay lại')}${key('home', 'Trang chủ')}
      </div>
    </div>
    <div class="group"><span class="glabel">Nguồn vào</span><div class="g4">${inputs.map((i) => opt('input', i, i, st.input === i)).join('')}</div></div>`;
}

function pjPanel(st) {
  const inputs = S.controls.inputs.projector;
  return `<div class="group"><span class="glabel">Nguồn vào</span><div class="g3">${inputs.map((i) => opt('input', i, i, st.input === i, 'tall')).join('')}</div></div>
    <div class="inline-stepper"><span class="glabel">Âm lượng</span><div class="stepper-ctl">${step('volume', -1, 'minus', 'Giảm âm lượng')}<b>${st.volume}</b>${step('volume', 1, 'plus', 'Tăng âm lượng')}</div></div>
    <div class="g2">${opt('freeze', 'toggle', 'Dừng hình', !!st.freeze, 'big')}${opt('blank', 'toggle', 'Tắt hình tạm thời', !!st.blank, 'big')}</div>`;
}

function irPanel(d) {
  const keys = d.commands.filter((c) => c.key !== 'power');
  return `<div class="group"><span class="glabel">Các nút đã học từ điều khiển gốc</span>` + (keys.length
    ? `<div class="g2">${keys.map((c) => `<button type="button" class="irkey" data-act="do" data-action="key" data-value="${esc(c.key)}">${icon('signal', 18)}<span>${esc(c.label)}</span></button>`).join('')}</div>`
    : '<p class="muted">Chưa học nút nào khác. Vào Cài đặt › Thiết bị › Sửa để học thêm.</p>') + '</div>';
}

function paintDetail() {
  if (!mounted()) return;
  const box = $('#detail', el), d = selDev();
  if (!d) { box.hidden = true; return; }
  box.hidden = false;
  // giữ chỗ con trỏ bàn phím khi vẽ lại sau mỗi lần bấm
  const a = document.activeElement, focusSig = a && box.contains(a) && a.dataset.act ? sig(a) : null;
  const t = typeOf(d.type), st = d.state, on = st.power;
  let h = `<div class="dhead"><span class="dicon${on ? ' on' : ''}">${icon(t.icon, 28)}</span>
      <div class="dhead-text"><h2>${esc(d.name)}</h2><span class="sub">${esc(roomName(d.room_id))} · ${t.label}${d.brand ? ' ' + esc(d.brand) : ''}</span></div>
      <button type="button" class="pwr" data-act="toggle" data-id="${d.id}" aria-pressed="${on}">${icon('power', 18)}<span>${on ? 'Đang bật' : 'Đang tắt'}</span></button></div>`;
  if (!on) {
    h += `<div class="offbox"><button type="button" class="bigpwr" data-act="toggle" data-id="${d.id}" aria-label="Bật ${esc(d.name)}">${icon('power', 40)}</button>
      <b>Thiết bị đang tắt</b><span class="muted" style="font-size:14px">Nhấn nút nguồn hoặc nói “Bật ${esc(lowerFirst(d.name))}”</span></div>`;
  } else if (d.type === 'ac') h += acPanel(st, d);
  else if (d.type === 'tv') h += tvPanel(st);
  else if (d.type === 'projector') h += pjPanel(st);
  else h += irPanel(d);
  h += `<div class="lastsent">${icon('logo', 18)}<span aria-live="polite">Lệnh IR vừa gửi: <strong id="lastsent">${esc(S.lastSent || '—')}</strong></span></div>`;
  box.innerHTML = h;
  if (focusSig) {
    const again = [...box.querySelectorAll('[data-act]')].find((x) => sig(x) === focusSig);
    if (again) again.focus();
  }
}
const sig = (x) => [x.dataset.act, x.dataset.action, x.dataset.value, x.dataset.delta].join('|');

export function paintLast() {
  const l = mounted() && $('#lastsent', el);
  if (l) l.textContent = S.lastSent || '—';
}

/** Sự kiện device_state: trạng thái một thiết bị vừa đổi */
export function onState() {
  if (!mounted()) return;
  paintCount(); paintGrid(); paintDetail();
}

// ---------- Bấm nút ----------
function onClick(e) {
  const b = e.target.closest('[data-act]');
  if (!b || !el.contains(b)) return;
  const act = b.dataset.act;
  if (act === 'select') {
    selectDevice(+b.dataset.id);
    paintGrid(); paintDetail();
    if (window.innerWidth < 900) $('#detail', el).scrollIntoView({ behavior: 'smooth', block: 'start' });
  } else if (act === 'toggle') {
    // Bỏ qua cú bấm khi lệnh nguồn trước còn đang phát: bấm liên tục sẽ thành Bật, Tắt, Bật… đè nhau
    const id = +b.dataset.id;
    if (powerBusy[id]) return;
    powerBusy[id] = true;
    run(id, () => ({ action: 'power', value: 'toggle' }), b, () => { powerBusy[id] = false; });
  } else if (act === 'do') {
    const d = selDev();
    const { action, value, delta } = b.dataset;
    run(d.id, (st) => ({ action, value: delta ? next(action, st, +delta) : value }), b);
  } else if (act === 'room') {
    S.room = b.dataset.id === 'all' ? 'all' : +b.dataset.id;
    paintRooms(); paintGrid();
  } else if (act === 'timer-cancel') {
    cancelTimer(b);
  } else if (act === 'sample') {
    sendCmd(b.dataset.text, 'typed');
  }
}

function next(action, st, delta) {
  if (action === 'temp') return Math.max(S.controls.temp_min, Math.min(S.controls.temp_max, st.temp + delta));
  if (action === 'volume') return Math.max(0, Math.min(100, st.volume + delta));
  if (action === 'channel') return Math.max(1, st.channel + delta);
  return delta;
}

function setState(id, st) {
  const d = device(id);
  if (d && st) d.state = st;
  onState();
}

/** Gửi một thao tác. thunk(trạng thái hiện tại) → {action, value}: tính lúc tới lượt, nên bấm + liên tục vẫn đúng. */
const powerBusy = {};
function run(id, thunk, btn, done) {
  const prev = queues[id] || Promise.resolve();
  queues[id] = prev.then(async () => {
    const d = device(id);
    if (!d) { if (done) done(); return; }
    const body = thunk(d.state);
    if (btn) btn.setAttribute('aria-busy', 'true');
    try {
      const r = await api('POST', `/api/devices/${id}/action`, body, 90000);
      setState(id, r.state);
    } catch (e) {
      if (e.data && e.data.state) setState(id, e.data.state);
      if (e.code === 'missing_key') {
        if (await learnDialog(d, e.data.key, e.data.label)) {
          Object.assign(d, await api('GET', `/api/devices/${id}`));
          run(id, thunk);
        }
      } else handleErr(e);
    } finally {
      if (btn) btn.removeAttribute('aria-busy');
      if (done) done();
    }
  }).catch(handleErr);
}
