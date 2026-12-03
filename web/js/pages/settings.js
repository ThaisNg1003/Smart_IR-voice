// Trang "Cài đặt": thiết bị, phòng, bộ phát IR, Hộp chờ tín hiệu, giọng nói, hệ thống & sao lưu.
import { api } from '../api.js';
import { S, typeOf, roomName, keyLabel, handleErr, EXTRA_KEYS, loadBase } from '../state.js';
import { $, esc, icon, toast, ago, hhmm, confirmBox, promptBox, openDialog, libraryText } from '../util.js';
import { startEdit } from './add.js';

let el = null, captures = [], backups = [], listening = null;

export function render(main) {
  main.innerHTML = `<div class="page mid">
    <div class="ph-text"><h1 style="font-size:28px">Cài đặt</h1>
      <p class="muted">Thiết bị, phòng, bộ phát IR, tín hiệu chờ gán và sao lưu dữ liệu.</p></div>
    <section class="sect" id="s-dev"></section>
    <section class="sect" id="s-room"></section>
    <section class="sect" id="s-slave"></section>
    <section class="sect" id="s-cap"></section>
    <section class="sect" id="s-voice"></section>
    <section class="sect" id="s-sys"></section>
  </div>`;
  el = main.firstElementChild;
  el.addEventListener('click', onClick);
  el.addEventListener('change', onChange);
  el.addEventListener('submit', onSubmit);
  paint();
  loadCaptures();
  loadBackups();
}

const mounted = () => el && el.isConnected;

export function paint() {
  if (!mounted()) return;
  paintDevices(); paintRooms(); paintSlaves(); paintCaptures(); paintVoice(); paintSystem();
}

// ---------- Thiết bị ----------
function paintDevices() {
  const rows = S.devices.map((d) => {
    const t = typeOf(d.type);
    return `<div class="li"><span class="dicon">${icon(t.icon, 22)}</span>
      <div class="li-main"><b>${esc(d.name)}</b><span class="sub">${esc(roomName(d.room_id))} · ${t.label} · ${d.command_count} nút đã học${d.codec ? ` · điều hòa ${esc(d.codec)}: đủ mọi chức năng` : ''}</span></div>
      <div class="li-act"><button type="button" class="btn sm" data-act="dev-edit" data-id="${d.id}">Sửa, học thêm nút</button>
        <button type="button" class="btn sm danger" data-act="dev-del" data-id="${d.id}">Xóa</button></div></div>`;
  }).join('');
  $('#s-dev', el).innerHTML = `<div class="sect-head"><h2>Thiết bị</h2><a class="btn sm pri" href="#them-thiet-bi">${icon('add', 18)}Thêm thiết bị</a></div>` +
    (rows ? `<div class="list">${rows}</div>` : '<p class="muted">Chưa có thiết bị nào.</p>');
}

// ---------- Phòng ----------
function paintRooms() {
  const rows = S.rooms.map((r) => {
    const n = S.devices.filter((d) => d.room_id === r.id).length;
    return `<div class="li"><div class="li-main"><b>${esc(r.name)}</b><span class="sub">${n} thiết bị</span></div>
      <div class="li-act"><button type="button" class="btn sm" data-act="room-ren" data-id="${r.id}">Đổi tên</button>
        <button type="button" class="btn sm danger" data-act="room-del" data-id="${r.id}"${n ? ' disabled title="Phòng còn thiết bị"' : ''}>Xóa</button></div></div>`;
  }).join('');
  $('#s-room', el).innerHTML = `<h2>Phòng</h2>${rows ? `<div class="list">${rows}</div>` : '<p class="muted">Chưa có phòng nào.</p>'}
    <form class="addkey" id="room-form"><label for="room-new" class="sr">Tên phòng mới</label>
      <input id="room-new" class="inp sm" maxlength="24" autocomplete="off" placeholder="Tên phòng mới, VD: Phòng làm việc"><button class="btn">Thêm phòng</button></form>`;
}

// ---------- Bộ phát IR ----------
function paintSlaves() {
  const rows = S.slaves.map((s) => {
    const local = s.kind === 'pi_local';
    const info = [s.id, local ? 'module 360° trên Pi' : 'ESP8266', s.ip, s.rssi != null && !local ? s.rssi + ' dBm' : '', s.fw ? 'v' + s.fw : '']
      .filter(Boolean).join(' · ');
    const opts = `<option value="">Chưa gán phòng</option>` + S.rooms.map((r) => `<option value="${r.id}"${s.room_id === r.id ? ' selected' : ''}>${esc(r.name)}</option>`).join('');
    return `<div class="li"><span class="dot ${s.online ? 'ok' : 'bad'}" aria-hidden="true"></span>
      <div class="li-main"><b>${esc(s.name)}</b><span class="sub">${esc(info)}</span>
        <span class="sub">${s.online ? 'Đang hoạt động' : 'Mất kết nối · thấy lần cuối ' + ago(s.last_seen)}</span></div>
      <div class="li-act"><label class="sr" for="sr-${esc(s.id)}">Phòng của ${esc(s.name)}</label>
        <select class="select" id="sr-${esc(s.id)}" data-act="slave-room" data-id="${esc(s.id)}">${opts}</select>
        <button type="button" class="btn sm" data-act="slave-ren" data-id="${esc(s.id)}">Đổi tên</button>
        ${!local && s.online ? `<button type="button" class="btn sm" data-act="slave-id" data-id="${esc(s.id)}">Nháy đèn</button>` : ''}
        ${!local && !s.online ? `<button type="button" class="btn sm danger" data-act="slave-del" data-id="${esc(s.id)}">Xóa</button>` : ''}</div></div>`;
  }).join('');
  $('#s-slave', el).innerHTML = `<div class="sect-head"><h2>Bộ phát IR</h2></div>
    <p class="muted">Gán mỗi bộ phát vào phòng đặt nó. Thiết bị sẽ phát qua bộ phát đang hoạt động trong phòng của mình. ESP8266 mới cắm điện sẽ tự hiện ở đây.</p>
    ${rows ? `<div class="list">${rows}</div>` : '<p class="muted">Chưa có bộ phát nào kết nối.</p>'}`;
}

// ---------- Hộp chờ tín hiệu ----------
async function loadCaptures() {
  try { captures = await api('GET', '/api/captures'); paintCaptures(); } catch (e) { handleErr(e); }
}

function capInfo(c) {
  const kind = c.kind === 'protocol' ? `${c.protocol} ${c.value}` : `RAW · ${c.raw_len} giá trị`;
  const g = c.goi_y ? ` · Gợi ý: ${c.goi_y.text}` : '';
  return `${kind} · ${c.code_key} · ${hhmm(c.at)}${g}`;
}

function paintCaptures() {
  if (!mounted()) return;
  const online = S.slaves.filter((s) => s.online);
  const rows = captures.map((c) => {
    const dup = ((c.duplicates || {}).commands || [])[0];
    return `<div class="li"><div class="li-main"><b>${esc(c.name)}</b><span class="sub">${esc(capInfo(c))}</span>
        ${dup ? `<span class="sub" style="color:var(--warn)">Trùng mã với ${esc(dup.device)} › ${esc(dup.label)}</span>` : ''}</div>
      <div class="li-act">
        ${online.length ? `<button type="button" class="btn sm" data-act="cap-test" data-id="${c.id}">Phát thử</button>` : ''}
        ${dup ? `<button type="button" class="btn sm" data-act="cap-link" data-id="${c.id}" data-cmd="${dup.id}">Dùng lại nút ${esc(dup.label)}</button>` : ''}
        <button type="button" class="btn sm pri" data-act="cap-assign" data-id="${c.id}">Gán thành nút</button>
        <button type="button" class="btn sm" data-act="cap-skip" data-id="${c.id}">Bỏ qua</button></div></div>`;
  }).join('');
  const slaveSel = online.length > 1 ? `<label class="sr" for="cap-slave">Phát thử qua</label><select class="select" id="cap-slave">${online.map((s) =>
    `<option value="${esc(s.id)}"${s.kind === 'pi_local' ? ' selected' : ''}>Phát thử qua ${esc(s.name)}</option>`).join('')}</select>` : '';
  $('#s-cap', el).innerHTML = `<div class="sect-head"><h2>Hộp chờ tín hiệu</h2>
      <div class="li-act">${slaveSel}<button type="button" class="btn sm pri" data-act="cap-listen"${listening ? ' disabled' : ''}>${icon('signal', 18)}Thu tín hiệu mới</button></div></div>
    <p class="muted">Tín hiệu thu bằng lệnh <code>ir hoc</code> hoặc nút “Thu tín hiệu mới”, chưa gán vào nút nào.</p>
    <p class="kst ${listening ? listening.cls : ''}" id="cap-st" aria-live="polite">${listening ? esc(listening.text) : ''}</p>
    ${rows ? `<div class="list">${rows}</div>` : '<p class="muted">Không có tín hiệu nào đang chờ.</p>'}`;
}

async function listen() {
  let r;
  try { r = await api('POST', '/api/captures/listen', { force: true }); } catch (e) { return handleErr(e); }
  listening = { text: 'Bấm nút trên điều khiển gốc 3 lần…', cls: 'learning blink' };
  paintCaptures();
  const end = Date.now() + (r.timeout_s + 3) * 1000;
  while (Date.now() < end) {
    await new Promise((ok) => setTimeout(ok, 400));
    let s;
    try { s = await api('GET', '/api/captures/listen/' + r.session); } catch (e) { break; }
    if (s.state === 'waiting') { listening = { text: `Đã nhận ${s.count}/${s.captures} lần, bấm tiếp…`, cls: 'learning blink' }; setCapSt(); continue; }
    listening = s.state === 'done' ? null : { text: s.state === 'mismatch' ? 'Các lần bấm không giống nhau, thử lại' : 'Hết giờ, chưa nhận đủ tín hiệu', cls: 'bad' };
    if (s.state === 'done') toast('Đã thu tín hiệu vào Hộp chờ');
    break;
  }
  if (listening && listening.cls.includes('learning')) listening = null;
  await loadCaptures();
  setTimeout(() => { if (listening && listening.cls === 'bad') { listening = null; paintCaptures(); } }, 5000);
}
function setCapSt() { const p = mounted() && $('#cap-st', el); if (p) { p.textContent = listening.text; p.className = 'kst ' + listening.cls; } }

function keyChoices(d) {
  const base = (S.controls.wizard_keys[d.type] || ['power']).concat(EXTRA_KEYS[d.type] || []);
  const out = base.map((k) => ({ key: k, label: keyLabel(k) }));
  for (const c of d.commands) if (!out.some((o) => o.key === c.key)) out.push({ key: c.key, label: c.label });
  return out.map((o) => Object.assign(o, { learned: d.commands.some((c) => c.key === o.key) }));
}

function assignDialog(cap) {
  if (!S.devices.length) return toast('Chưa có thiết bị. Thêm thiết bị trước.', 'err');
  const d = $('#dlg');
  d.innerHTML = `<form method="dialog" id="af"><h2>Gán “${esc(cap.name)}”</h2>
    <div class="field"><label for="adev">Thiết bị</label><select class="select" id="adev">${S.devices.map((x) =>
      `<option value="${x.id}">${esc(x.name)} · ${esc(roomName(x.room_id))}</option>`).join('')}</select></div>
    <div class="field"><label for="akey">Nút</label><select class="select" id="akey"></select></div>
    <div class="field" id="alw" hidden><label for="alabel">Tên nút mới</label><input id="alabel" class="inp sm" maxlength="20" autocomplete="off"></div>
    <p class="err" id="aerr" role="alert"></p>
    <div class="dlg-act"><button type="button" class="btn" data-close>Hủy</button><button class="btn pri" id="ago">Gán</button></div></form>`;
  const dev = () => S.devices.find((x) => x.id === +$('#adev', d).value);
  const fill = () => {
    $('#akey', d).innerHTML = keyChoices(dev()).map((k) => `<option value="${esc(k.key)}">${esc(k.label)}${k.learned ? ' (thay mã cũ)' : ''}</option>`).join('') +
      '<option value="__new">Nút mới…</option>';
    $('#alw', d).hidden = true;
  };
  $('#adev', d).onchange = fill;
  $('#akey', d).onchange = () => { $('#alw', d).hidden = $('#akey', d).value !== '__new'; };
  fill();
  $('#af', d).onsubmit = async (e) => {
    e.preventDefault();
    const x = dev();
    let key = $('#akey', d).value, label;
    if (key === '__new') {
      label = $('#alabel', d).value.trim();
      if (!label) { $('#aerr', d).textContent = 'Nhập tên nút.'; return; }
      const used = x.commands.map((c) => /^custom_(\d+)$/.exec(c.key)).filter(Boolean).map((m) => +m[1]);
      key = 'custom_' + (Math.max(0, ...used) + 1);
    } else label = keyChoices(x).find((k) => k.key === key).label;
    try {
      const r = await api('POST', `/api/captures/${cap.id}/assign`, { device_id: x.id, key, label, replace: true });
      d.close();
      const lib = libraryText(r && r.library);
      toast(`Đã gán vào ${x.name} › ${label}` + (lib ? '. ' + lib : ''), lib ? 'long' : '');
      await loadBase();
      await loadCaptures();
      paint();
    } catch (err) { $('#aerr', d).textContent = err.message; }
  };
  openDialog(d);
}

// ---------- Giọng nói ----------
function paintVoice() {
  const v = S.voice || { enabled: true, default_room_id: null, module: 'missing' };
  const nlu = { ok: 'Mô hình + luật', off: 'Từ khóa (VOICE_NLU=0)', missing: 'Thiếu file mô hình, đang dùng từ khóa' }[v.nlu] || '—';
  const opts = '<option value="">Không đặt</option>' + S.rooms.map((r) => `<option value="${r.id}"${v.default_room_id === r.id ? ' selected' : ''}>${esc(r.name)}</option>`).join('');
  $('#s-voice', el).innerHTML = `<h2>Giọng nói</h2>
    <div class="kv"><div><span>Micro ESP32-S3</span><b id="vmod">${moduleText()}</b></div>
      <div><span>Bộ hiểu câu</span><b>${nlu}</b></div></div>
    <label class="check"><input type="checkbox" data-act="voice-en"${v.enabled ? ' checked' : ''}>Nhận lệnh từ micro ESP32-S3</label>
    <div class="field"><label for="vroom">Phòng mặc định khi câu nói không nêu phòng</label><select class="select" id="vroom" data-act="voice-room">${opts}</select></div>`;
}

// Micro / dịch vụ bật tắt lúc nào cũng được: lấy theo /api/system (hỏi 5 giây một lần), không theo lúc mở trang
function moduleText() {
  const ok = S.system ? S.system.voice_module === 'ok' : !!S.voice && S.voice.module === 'ok';
  return ok ? 'Sẵn sàng' : 'Chưa nối tới Pi hoặc chưa chạy dịch vụ irhub-voice';
}

function paintModule() {
  const b = $('#vmod', el);
  if (b) b.textContent = moduleText();
}

// ---------- Hệ thống & sao lưu ----------
async function loadBackups() {
  try { backups = (await api('GET', '/api/backups')).items || []; paintSystem(); } catch (e) { /* đã báo ở chỗ khác */ }
}

function paintSystem() {
  if (!mounted()) return;
  const s = S.system || {};
  const st = (v) => v === 'ok' ? 'Hoạt động' : v === 'off' ? 'Tắt' : 'Lỗi';
  const up = s.uptime_s != null ? `${Math.floor(s.uptime_s / 86400)} ngày ${Math.floor(s.uptime_s % 86400 / 3600)} giờ` : '—';
  const list = backups.slice(0, 10).map((b) => `<div class="li"><div class="li-main"><b>${esc(b.name)}</b><span class="sub">${b.size_kb} KB · ${hhmm(b.at)}</span></div>
    <div class="li-act"><a class="btn sm" href="/api/backups/${encodeURIComponent(b.name)}" download>Tải</a>
      <button type="button" class="btn sm" data-act="restore" data-name="${esc(b.name)}">Khôi phục</button></div></div>`).join('');
  $('#s-sys', el).innerHTML = `<div class="sect-head"><h2>Hệ thống &amp; sao lưu</h2>
      <div class="li-act"><a class="btn sm pri" href="/api/backup" download>Tải bản sao lưu</a>
      ${S.auth && S.auth.required ? '<button type="button" class="btn sm" data-act="logout">Đăng xuất</button>' : ''}</div></div>
    <div class="kv">
      <div><span>Phiên bản</span><b>${esc(s.version || '—')}${s.simulate ? ' (giả lập)' : ''}</b></div>
      <div><span>Cơ sở dữ liệu</span><b>v${s.db_schema ?? '—'} · ${s.db_size_kb ?? '—'} KB</b></div>
      <div><span>Mắt thu IR</span><b>${st(s.ir_receiver)}${s.ir_rx_device ? ' · ' + esc(s.ir_rx_device) : ''}</b></div>
      <div><span>Phát tại Pi</span><b>${st(s.pi_local)}${s.pi_local_device ? ' · ' + esc(s.pi_local_device) : ''}</b></div>
      <div><span>MQTT</span><b>${st(s.mqtt)}</b></div>
      <div><span>Nhiệt độ CPU</span><b>${s.cpu_temp_c != null ? s.cpu_temp_c + ' °C' : '—'}</b></div>
      <div><span>Đã chạy</span><b>${up}</b></div>
      <div><span>Thẻ nhớ</span><b>${s.disk_used_mb != null ? `${Math.round(s.disk_used_mb / 1024 * 10) / 10} / ${Math.round(s.disk_total_mb / 1024 * 10) / 10} GB` : '—'}</b></div>
    </div>
    <b>Bản sao lưu tự động (mỗi ngày)</b>
    ${list ? `<div class="list">${list}</div>` : '<p class="muted">Chưa có bản sao lưu tự động.</p>'}`;
}

// ---------- Sự kiện ----------
async function onClick(e) {
  const b = e.target.closest('[data-act]');
  if (!b || !el.contains(b) || b.tagName === 'SELECT' || b.type === 'checkbox') return;
  const id = b.dataset.id, act = b.dataset.act;
  try {
    if (act === 'dev-edit') startEdit(S.devices.find((d) => d.id === +id));
    else if (act === 'dev-del') {
      const d = S.devices.find((x) => x.id === +id);
      if (!(await confirmBox(`Xóa ${d.name}?`, `Thiết bị và ${d.command_count} nút đã học sẽ bị xóa. Lịch sử vẫn giữ.`, 'Xóa', true))) return;
      await api('DELETE', `/api/devices/${id}`);
      await reload();
    } else if (act === 'room-ren') {
      const r = S.rooms.find((x) => x.id === +id);
      const name = await promptBox('Đổi tên phòng', 'Tên phòng', r.name, 'Lưu', 24);
      if (name && name !== r.name) { await api('PATCH', `/api/rooms/${id}`, { name }); await reload(); }
    } else if (act === 'room-del') {
      const r = S.rooms.find((x) => x.id === +id);
      if (!(await confirmBox(`Xóa ${r.name}?`, 'Phòng sẽ bị xóa khỏi danh sách.', 'Xóa', true))) return;
      await api('DELETE', `/api/rooms/${id}`);
      await reload();
    } else if (act === 'slave-ren') {
      const s = S.slaves.find((x) => x.id === id);
      const name = await promptBox('Đổi tên bộ phát', 'Tên bộ phát', s.name, 'Lưu', 30);
      if (name && name !== s.name) { await api('PATCH', `/api/slaves/${encodeURIComponent(id)}`, { name }); await reload(); }
    } else if (act === 'slave-id') {
      await api('POST', `/api/slaves/${encodeURIComponent(id)}/identify`);
      toast('Đèn trên bộ phát đang nháy');
    } else if (act === 'slave-del') {
      if (!(await confirmBox('Xóa bộ phát?', 'Bộ phát đang mất kết nối sẽ bị xóa khỏi danh sách. Cắm điện lại thì nó tự hiện lại.', 'Xóa', true))) return;
      await api('DELETE', `/api/slaves/${encodeURIComponent(id)}`);
      await reload();
    } else if (act === 'cap-listen') listen();
    else if (act === 'cap-test') {
      const sel = $('#cap-slave', el), online = S.slaves.filter((s) => s.online);
      const sid = sel ? sel.value : online[0].id;
      const r = await api('POST', `/api/captures/${id}/test`, { slave_id: sid }, 15000);
      toast(`Đã phát thử (${r.latency_ms} ms)`);
    } else if (act === 'cap-link') {
      await api('POST', `/api/captures/${id}/link`, { command_id: +b.dataset.cmd });
      toast('Đã dùng lại nút cũ');
      await loadCaptures();
    } else if (act === 'cap-assign') assignDialog(captures.find((c) => c.id === +id));
    else if (act === 'cap-skip') {
      await api('PATCH', `/api/captures/${id}`, { status: 'bo_qua' });
      await loadCaptures();
    } else if (act === 'restore') {
      if (!(await confirmBox('Khôi phục bản sao lưu?', `Dữ liệu hiện tại được thay bằng ${b.dataset.name}. Bản hiện tại được tự sao lưu trước.`, 'Khôi phục', true))) return;
      await api('POST', '/api/restore', { name: b.dataset.name }, 30000);
      toast('Đã khôi phục');
      await reload();
      loadBackups();
    } else if (act === 'logout') {
      await api('POST', '/api/logout');
      location.reload();
    }
  } catch (x) { handleErr(x); }
}

async function onChange(e) {
  const t = e.target, act = t.dataset.act;
  try {
    if (act === 'slave-room') {
      await api('PATCH', `/api/slaves/${encodeURIComponent(t.dataset.id)}`, { room_id: t.value ? +t.value : null });
      await reload();
      toast('Đã gán bộ phát');
    } else if (act === 'voice-en') {
      S.voice = await api('POST', '/api/voice', { enabled: t.checked });
    } else if (act === 'voice-room') {
      S.voice = await api('POST', '/api/voice', { default_room_id: t.value ? +t.value : null });
    }
  } catch (x) { handleErr(x); await reload(); }
}

async function onSubmit(e) {
  e.preventDefault();
  if (e.target.id !== 'room-form') return;
  const inp = $('#room-new', el), name = inp.value.trim();
  if (!name) return inp.focus();
  try {
    await api('POST', '/api/rooms', { name });
    inp.value = '';
    await reload();
    $('#room-new', el).focus();
  } catch (x) { handleErr(x); }
}

async function reload() {
  await loadBase();
  paint();
}

/** Gọi từ main.js khi có sự kiện: bộ phát đổi trạng thái, tín hiệu mới vào Hộp chờ, máy khác sửa dữ liệu */
export function onSlave() { if (mounted()) { paintSlaves(); paintCaptures(); } }
export function onCapture() { if (mounted()) loadCaptures(); }
export function onSystem() { if (mounted()) { paintSystem(); paintModule(); } }
