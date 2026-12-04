// Trang "Thêm thiết bị" (3 bước: chọn loại → tên & phòng → học lệnh IR). Dùng lại để sửa thiết bị (từ Cài đặt).
// Thiết bị được tạo khi sang bước 3, để các nút học được lưu ngay vào thiết bị đó.
import { api } from '../api.js';
import { S, TYPE, EXTRA_KEYS as SUGGEST, handleErr, selectDevice, device, keyLabel, autoKey } from '../state.js';
import { $, esc, icon, toast, confirmBox, promptBox } from '../util.js';
import { learnKey } from '../learn.js';

const ORDER = ['tv', 'ac', 'projector', 'other'];
// Remote điều hòa gửi cả trạng thái: 3 lần bấm phải có ít nhất 2 lần ra cùng một mã
const AC_HOWTO = `<div><span class="n">3</span><span>Điều hòa: remote gửi cả trạng thái nên mỗi lần bấm có thể khác nhau.
  <b>Nguồn</b> / <b>Bật</b>: bấm Nguồn 3 lần khi remote đang tắt. <b>Tắt</b>: bấm Nguồn 3 lần khi remote đang bật.
  <b>Bật 24°C</b> (thêm ở ô “Thêm nút khác”): chỉnh remote về 23°C rồi bấm +, −, +. Nhiệt độ +/− báo “không giống nhau” thì dùng cách này.</span></div>`;
// Đã nhận ra giao thức (vd Panasonic) từ nút Nguồn: bộ trung tâm tự dựng mã cho mọi trạng thái
const acHowto = (d) => (d && d.codec
  ? `<div><span class="n">3</span><span>Đã nhận ra điều hòa <b>${d.codec}</b> từ nút Nguồn: bảng điều khiển tự dựng mã cho Bật/Tắt, nhiệt độ 16–30°C, chế độ và tốc độ gió. Không cần học thêm nút nào.</span></div>`
  : AC_HOWTO);

let el = null;

// Điều hòa 1 chiều không có chế độ Sưởi: máy nhận gói mã mang chế độ Sưởi thì bỏ qua cả gói (kể cả Bật/Tắt).
const acKind = (w) => {
  const pill = (v, label) => `<button type="button" class="pill" style="min-height:44px;padding:8px 18px" data-act="coolonly" data-v="${v}" aria-pressed="${w.coolOnly === (v === '1')}">${label}</button>`;
  return `<div class="field"><span class="flabel">Loại điều hòa</span><div class="chips">${pill('0', '2 chiều (có sưởi)')}${pill('1', '1 chiều (chỉ làm mát)')}</div>
    <span class="hint">Máy 1 chiều sẽ ẩn chế độ Sưởi: lỡ phát mã Sưởi thì máy bỏ qua cả lệnh Bật/Tắt sau đó.</span></div>`;
};

function fresh() {
  return { step: 1, type: null, name: '', roomId: S.rooms[0] ? S.rooms[0].id : null, deviceId: null, editing: false,
    created: false, custom: [], status: {}, learning: null, err: '', from: '', coolOnly: false };
}

/** Mở trình ở chế độ sửa một thiết bị đã có */
export function startEdit(d) {
  S.add = Object.assign(fresh(), { step: 2, type: d.type, name: d.name, roomId: d.room_id, deviceId: d.id, editing: true, from: '#cai-dat', coolOnly: !!d.cool_only });
  location.hash = '#them-thiet-bi';
}

export function render(main) {
  if (!S.add) S.add = fresh();
  main.innerHTML = '<div class="page narrow"></div>';
  el = main.firstElementChild;
  el.addEventListener('click', onClick);
  el.addEventListener('input', (e) => {
    if (e.target.id === 'devname') { S.add.name = e.target.value; S.add.err = ''; paintFoot(); }
  });
  el.addEventListener('submit', (e) => { e.preventDefault(); if (e.target.id === 'kform') addKey(); });
  paint();
}

const mounted = () => el && el.isConnected;
const W = () => S.add;

function keyList() {
  const w = W(), d = device(w.deviceId), cmds = d ? d.commands : [];
  const out = (S.controls.wizard_keys[w.type] || ['power']).map((k) => ({ key: k, label: keyLabel(k) }));
  for (const c of cmds) if (!out.some((o) => o.key === c.key)) out.push({ key: c.key, label: c.label });
  for (const c of w.custom) if (!out.some((o) => o.key === c.key)) out.push(c);
  const have = new Set(cmds.map((c) => c.key));
  return out.map((o) => Object.assign(o, { learned: have.has(o.key), auto: !have.has(o.key) && autoKey(d, o.key) }));
}

function canNext() {
  const w = W();
  if (w.step === 1) return !!w.type;
  if (w.step === 2) return w.name.trim().length > 0 && !!w.roomId;
  return keyList().some((k) => k.key === 'power' && k.learned);
}

function paint() {
  if (!mounted()) return;
  const w = W();
  const steps = [[1, 'Chọn loại'], [2, 'Tên & phòng'], [3, 'Học lệnh IR']];
  el.innerHTML = `<div class="ph-text"><h1 style="font-size:28px">${w.editing ? 'Sửa thiết bị' : 'Thêm thiết bị'}</h1>
      <p class="muted">Ba bước: chọn loại, đặt tên, rồi cho hệ thống học tín hiệu từ điều khiển gốc.</p></div>
    <ol class="steps">${steps.map(([n, l]) => `<li class="${w.step === n ? 'cur' : w.step > n ? 'done' : ''}"${w.step === n ? ' aria-current="step"' : ''}><span class="n">${n}</span><span>${l}</span></li>`).join('')}</ol>
    <div class="card"><div id="body" style="display:flex;flex-direction:column;gap:24px">${body()}</div><div class="foot" id="foot"></div></div>`;
  paintFoot();
  if (w.step === 2) { const i = $('#devname', el); if (i && !w.name) i.focus(); }
}

function body() {
  const w = W();
  if (w.step === 1) {
    return `<h2>Bạn muốn điều khiển thiết bị gì?</h2><div class="types">${ORDER.map((t) => `<button type="button" class="type" data-act="type" data-type="${t}" aria-pressed="${w.type === t}">
      ${icon(TYPE[t].icon, 30)}<b>${TYPE[t].add}</b><span>${TYPE[t].desc}</span></button>`).join('')}</div>`;
  }
  if (w.step === 2) {
    const rooms = S.rooms.map((r) => `<button type="button" class="pill" style="min-height:44px;padding:8px 18px" data-act="room" data-id="${r.id}" aria-pressed="${w.roomId === r.id}">${esc(r.name)}</button>`).join('');
    return `<h2>Đặt tên và chọn phòng</h2>
      <div class="field"><label for="devname">Tên thiết bị</label>
        <input id="devname" class="inp" type="text" maxlength="30" autocomplete="off" value="${esc(w.name)}" placeholder="VD: Quạt phòng làm việc">
        <span class="hint">Đặt tên dễ gọi — bạn sẽ dùng tên này khi ra lệnh bằng giọng nói.</span>
        <span class="err" id="nerr" role="alert">${esc(w.err)}</span></div>
      <div class="field"><span class="flabel">Phòng</span><div class="chips">${rooms}
        <button type="button" class="pill" style="min-height:44px;padding:8px 18px" data-act="newroom">+ Thêm phòng</button></div></div>${w.type === 'ac' ? acKind(w) : ''}`;
  }
  const keys = keyList(), n = keys.filter((k) => k.learned || k.auto).length, auto = keys.some((k) => k.auto);
  const sugg = (SUGGEST[w.type] || []).filter((k) => !keys.some((x) => x.key === k));
  return `<h2>Học lệnh từ điều khiển gốc</h2>
    <div class="howto"><div><span class="n">1</span><span>Hướng điều khiển gốc vào bộ thu IR, cách khoảng 5 cm.</span></div>
      <div><span class="n">2</span><span>Nhấn “Học” bên dưới, rồi bấm nút tương ứng trên điều khiển gốc 3 lần.</span></div>${w.type === 'ac' ? acHowto(device(w.deviceId)) : ''}</div>
    <div class="rowhead"><b>Danh sách nút</b><span class="muted" style="font-size:14px">${n} / ${keys.length} nút ${auto ? 'sẵn sàng' : 'đã học'}</span></div>
    <div class="keys">${keys.map(keyRow).join('')}</div>
    <form class="addkey" id="kform"><label for="newkey" class="sr">Tên nút mới</label>
      <input id="newkey" class="inp sm" type="text" maxlength="20" autocomplete="off" list="ksugg" placeholder="Thêm nút khác, VD: Hẹn giờ">
      <datalist id="ksugg">${sugg.map((k) => `<option value="${esc(keyLabel(k))}">`).join('')}</datalist>
      <button class="btn">Thêm nút</button></form>
    <span class="err" id="kerr" role="alert"></span>`;
}

function keyRow(k) {
  const w = W(), st = w.status[k.key], learning = w.learning === k.key;
  if (k.auto && !st) {                 // điều hòa đã nhận ra giao thức: nút này được dựng mã tự động, không cần học
    return `<div class="keyrow auto" data-key="${esc(k.key)}">
      <span class="kname">${esc(k.label)}</span>
      <span class="kst ok">Tự dựng mã ${esc(device(w.deviceId).codec)} · không cần học</span>
    </div>`;
  }
  const text = st ? st.text : k.learned ? 'Đã học' : 'Chưa học';
  const cls = st ? st.cls : k.learned ? 'ok' : '';
  return `<div class="keyrow" data-key="${esc(k.key)}">
    <span class="kname">${esc(k.label)}${k.key === 'power' ? '<i> (bắt buộc)</i>' : ''}</span>
    <span class="kst ${cls}${learning ? ' blink' : ''}" aria-live="polite">${esc(text)}</span>
    <button type="button" class="btn learn ${k.learned ? '' : 'pri'}" data-act="learn" data-key="${esc(k.key)}" data-label="${esc(k.label)}"${w.learning ? ' disabled' : ''}>${k.learned ? 'Học lại' : 'Học'}</button>
  </div>`;
}

function paintFoot() {
  if (!mounted()) return;
  const w = W(), ok = canNext();
  $('#foot', el).innerHTML = `<button type="button" class="btn lg" data-act="back">${w.step === 1 ? 'Hủy' : 'Quay lại'}</button>
    <button type="button" class="btn pri lg" data-act="next"${ok && !w.learning ? '' : ' disabled'}>${w.step === 3 ? 'Lưu thiết bị' : 'Tiếp tục'}</button>`;
}

async function onClick(e) {
  const b = e.target.closest('[data-act]');
  if (!b || !el.contains(b)) return;
  const w = W(), act = b.dataset.act;
  if (act === 'type') { w.type = b.dataset.type; paint(); }
  else if (act === 'room') { w.roomId = +b.dataset.id; paint(); }
  else if (act === 'coolonly') { w.coolOnly = b.dataset.v === '1'; paint(); }
  else if (act === 'newroom') newRoom();
  else if (act === 'learn') learn(b.dataset.key, b.dataset.label);
  else if (act === 'next') next();
  else if (act === 'back') back();
}

async function newRoom() {
  const name = await promptBox('Thêm phòng', 'Tên phòng', '', 'Thêm', 24);
  if (!name) return;
  try {
    const r = await api('POST', '/api/rooms', { name });
    S.rooms.push(r);
    W().roomId = r.id;
    paint();
  } catch (e) { handleErr(e); }
}

async function next() {
  const w = W();
  if (!canNext()) return;
  if (w.step === 1) { w.step = 2; return paint(); }
  if (w.step === 2) {
    const body = { name: w.name.trim(), type: w.type, room_id: w.roomId };
    if (w.type === 'ac') body.cool_only = w.coolOnly;
    try {
      const d = w.deviceId ? await api('PATCH', `/api/devices/${w.deviceId}`, body) : await api('POST', '/api/devices', body);
      if (!w.deviceId) { w.deviceId = d.id; w.created = !w.editing; }
      const i = S.devices.findIndex((x) => x.id === d.id);
      if (i >= 0) S.devices[i] = d; else S.devices.push(d);
      w.step = 3;
      paint();
    } catch (e) {
      if (e.status === 409 || e.status === 400) { w.err = e.message; const n = $('#nerr', el); if (n) n.textContent = e.message; }
      else handleErr(e);
    }
    return;
  }
  const id = w.deviceId, from = w.from;
  selectDevice(id);
  S.add = null;
  toast(w.editing ? 'Đã lưu thay đổi' : 'Đã thêm thiết bị');
  location.hash = from || '#';
}

async function back() {
  const w = W();
  if (w.step > 1) { w.step -= 1; return paint(); }
  if (w.created && w.deviceId) {
    const d = device(w.deviceId);
    const n = d ? d.commands.length : 0;
    if (n && !(await confirmBox('Hủy thêm thiết bị?', `Thiết bị và ${n} nút đã học sẽ bị xóa.`, 'Xóa', true))) return;
    try {
      await api('DELETE', `/api/devices/${w.deviceId}`);
      S.devices = S.devices.filter((x) => x.id !== w.deviceId);
    } catch (e) { handleErr(e); }
  }
  const from = w.from;
  S.add = null;
  location.hash = from || '#';
}

async function learn(key, label) {
  const w = W();
  if (w.learning) return;
  w.learning = key;
  repaintKeys();
  const ok = await learnKey(w.deviceId, key, label, (st) => {
    w.status[key] = st;
    const row = mounted() && el.querySelector(`.keyrow[data-key="${CSS.escape(key)}"] .kst`);
    if (row) { row.textContent = st.text; row.className = `kst ${st.cls}${st.cls === 'learning' ? ' blink' : ''}`; }
  });
  w.learning = null;
  if (ok) {
    try {
      const d = await api('GET', `/api/devices/${w.deviceId}`);
      const i = S.devices.findIndex((x) => x.id === d.id);
      if (i >= 0) S.devices[i] = d;
      w.custom = w.custom.filter((c) => c.key !== key);
    } catch (e) { handleErr(e); }
  }
  repaintKeys();
}

function repaintKeys() {
  if (!mounted() || W().step !== 3) return;
  const typed = $('#newkey', el) ? $('#newkey', el).value : '';
  $('#body', el).innerHTML = body();
  if ($('#newkey', el)) $('#newkey', el).value = typed;
  paintFoot();
}

function addKey() {
  const w = W(), inp = $('#newkey', el), errEl = $('#kerr', el);
  const label = inp.value.trim().replace(/\s+/g, ' ');
  if (!label) return inp.focus();
  const keys = keyList();
  if (keys.some((k) => k.label.toLocaleLowerCase('vi') === label.toLocaleLowerCase('vi'))) { errEl.textContent = 'Đã có nút tên này.'; return; }
  const std = (SUGGEST[w.type] || []).find((k) => keyLabel(k).toLocaleLowerCase('vi') === label.toLocaleLowerCase('vi'));
  let key = std;
  if (!key) {
    const used = keys.map((k) => /^custom_(\d+)$/.exec(k.key)).filter(Boolean).map((m) => +m[1]);
    key = 'custom_' + (Math.max(0, ...used) + 1);
  }
  w.custom.push({ key, label: std ? keyLabel(std) : label });
  inp.value = '';
  repaintKeys();
}

/** Danh sách thiết bị vừa tải lại (máy khác sửa): vẽ lại nếu không đang học */
export function refresh() {
  if (mounted() && !W().learning && W().step !== 2) paint();
}
