// Học một nút từ điều khiển gốc: bộ trung tâm thu 3 lần bấm qua mắt thu IR, so sánh, rồi lưu thành nút của thiết bị.
import { api } from './api.js';
import { $, esc, openDialog, toast, libraryText } from './util.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * @param onStatus ({text, cls}) — cls: learning | ok | warn | bad
 * @returns {Promise<boolean>} đã lưu được nút chưa
 */
export async function learnKey(deviceId, key, label, onStatus) {
  let r;
  try {
    r = await api('POST', '/api/learn', { device_id: deviceId, key, force: true });
  } catch (e) {
    onStatus({ text: e.code === 'ir_receiver' ? 'Mắt thu IR không hoạt động' : e.message, cls: 'bad' });
    return false;
  }
  const sid = r.session, total = r.captures;
  onStatus({ text: 'Đang chờ tín hiệu…', cls: 'learning' });
  const end = Date.now() + (r.timeout_s + 3) * 1000;
  while (Date.now() < end) {
    await sleep(350);
    let s;
    try { s = await api('GET', '/api/learn/' + sid); } catch (e) {
      onStatus({ text: e.status === 0 ? 'Mất kết nối bộ trung tâm' : 'Phiên học đã bị hủy', cls: 'bad' });
      return false;
    }
    if (s.state === 'waiting') {
      onStatus({ text: s.count ? `Đã nhận ${s.count}/${total} lần, bấm tiếp…` : 'Đang chờ tín hiệu…', cls: 'learning' });
      continue;
    }
    if (s.state === 'mismatch') { onStatus({ text: `Các lần bấm không giống nhau (${s.match_pct}%), học lại`, cls: 'bad' }); return false; }
    if (s.state === 'timeout') { onStatus({ text: 'Hết giờ, chưa nhận đủ tín hiệu', cls: 'bad' }); return false; }
    if (s.state !== 'done') { onStatus({ text: 'Phiên học đã bị hủy', cls: 'bad' }); return false; }
    let saved;
    try {
      saved = await api('POST', `/api/learn/${sid}/save`, { label, replace: true });
    } catch (e) {
      onStatus({ text: e.code === 'label_exists' ? 'Thiết bị đã có nút cùng tên' : e.message, cls: 'bad' });
      return false;
    }
    const lib = libraryText(saved && saved.library);
    if (lib) toast(lib, 'long');
    const dup = ((s.duplicates || {}).commands || []);
    if (dup.length) { onStatus({ text: `Đã học · trùng mã với ${dup[0].device} › ${dup[0].label}`, cls: 'warn' }); return true; }
    const L = lib && saved.library;
    onStatus({ text: !L ? 'Đã học' : L.codec ? `Đã học · điều hòa ${L.codec}: đủ mọi chức năng` : `Đã học · khớp ${L.type_label} ${L.brand}, điền thêm ${L.added.length} nút`, cls: 'ok' });
    return true;
  }
  api('DELETE', '/api/learn/' + sid).catch(() => {});
  onStatus({ text: 'Hết giờ, chưa nhận đủ tín hiệu', cls: 'bad' });
  return false;
}

/** Thiết bị chưa học nút cần cho thao tác: mời học ngay. Trả Promise<boolean> (đã học xong). */
export function learnDialog(dev, key, label) {
  const d = $('#dlg');
  const t = /^temp_(\d+)$/.exec(key);        // mã trạng thái điều hòa: remote về n−1 rồi +, −, + (2/3 lần là n°C)
  const how = t ? `bật remote, chỉnh về ${+t[1] - 1}°C, nhấn “Học” rồi bấm Nhiệt độ +, −, + trên điều khiển gốc.`
    : key === 'power_off' ? 'bật remote, nhấn “Học” rồi bấm Nguồn 3 lần trên điều khiển gốc.'
      : `nhấn “Học” rồi bấm nút “${esc(label)}” trên điều khiển gốc 3 lần.`;
  d.innerHTML = `<form method="dialog"><h2>Học nút “${esc(label)}”</h2>
    <p class="muted">${esc(dev.name)} chưa có nút này. Hướng điều khiển gốc vào bộ thu IR, cách khoảng 5 cm, ${how}</p>
    <p class="kst" id="lst" aria-live="polite"></p>
    <div class="dlg-act"><button type="button" class="btn" data-close>Hủy</button><button type="button" class="btn pri" id="lgo">Học</button></div></form>`;
  const st = $('#lst', d), go = $('#lgo', d);
  let done = false;
  go.onclick = async () => {
    go.disabled = true;
    const ok = await learnKey(dev.id, key, label, ({ text, cls }) => { st.textContent = text; st.className = 'kst ' + cls; if (cls === 'learning') st.classList.add('blink'); });
    if (ok) { done = true; setTimeout(() => d.close('yes'), 700); return; }
    go.disabled = false;
    go.textContent = 'Học lại';
  };
  openDialog(d);
  return new Promise((res) => d.addEventListener('close', () => res(done), { once: true }));
}
