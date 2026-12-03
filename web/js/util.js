// Hàm nhỏ dùng chung cho mọi trang.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ESC[c]);

/** <svg> dùng biểu tượng trong index.html */
export const icon = (name, size = 20) => `<svg class="ic" width="${size}" height="${size}" aria-hidden="true"><use href="#i-${name}"/></svg>`;

let toastT;
export function toast(msg, kind = '') {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'show ' + kind;
  clearTimeout(toastT);
  toastT = setTimeout(() => { t.className = ''; }, kind === 'err' ? 4500 : kind === 'long' ? 7000 : 2500);
}

/** Kết quả tự điền nút từ thư viện mã (trường "library" khi lưu nút) → câu báo, hoặc '' nếu không điền gì */
export function libraryText(lib) {
  if (lib && lib.codec) {
    return `Nhận ra điều hòa ${lib.codec}: từ mã này bảng điều khiển tự dựng mã cho Bật/Tắt, nhiệt độ 16–30°C, chế độ và tốc độ gió, nói bằng giọng được ngay. Không cần học thêm nút.`;
  }
  if (!lib || !lib.added || !lib.added.length) return '';
  return `Khớp thư viện ${lib.type_label} ${lib.brand}: đã điền thêm ${lib.added.length} nút (${lib.added.join(', ')}). Bấm thử từng nút.`;
}

const pad = (n) => String(n).padStart(2, '0');
/** "08:12" nếu là hôm nay, "18/11 08:12" nếu ngày khác */
export function hhmm(ms) {
  const d = new Date(ms), now = new Date();
  const t = pad(d.getHours()) + ':' + pad(d.getMinutes());
  return d.toDateString() === now.toDateString() ? t : `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${t}`;
}

export function ago(ms) {
  if (!ms) return 'chưa rõ';
  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (s < 60) return 'vừa xong';
  if (s < 3600) return Math.round(s / 60) + ' phút trước';
  if (s < 86400) return Math.round(s / 3600) + ' giờ trước';
  return Math.round(s / 86400) + ' ngày trước';
}

/** Chữ thường ở đầu: "Điều hòa phòng khách" → "điều hòa phòng khách" */
export const lowerFirst = (s) => s ? s.charAt(0).toLowerCase() + s.slice(1) : s;

/** Mở hộp thoại, xóa kết quả của lần đóng trước (Esc không đặt lại returnValue). Nút có data-close đóng hộp thoại. */
export function openDialog(d) {
  d.returnValue = '';
  d.showModal();
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('dialog [data-close]');
  if (b) b.closest('dialog').close('no');
});

/** Hộp thoại xác nhận. Trả Promise<boolean>. */
export function confirmBox(title, text, okText = 'Đồng ý', danger = false) {
  const d = $('#dlg');
  d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2><p class="muted">${esc(text)}</p>
    <div class="dlg-act"><button type="button" class="btn" data-close>Hủy</button><button class="btn ${danger ? 'pri danger-pri' : 'pri'}" value="yes">${esc(okText)}</button></div></form>`;
  openDialog(d);
  return new Promise((res) => d.addEventListener('close', () => res(d.returnValue === 'yes'), { once: true }));
}

/** Hộp thoại nhập một dòng chữ. Trả Promise<string|null>. */
export function promptBox(title, label, value = '', okText = 'Lưu', maxlength = 30) {
  const d = $('#dlg');
  d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>
    <div class="field"><label for="pb">${esc(label)}</label><input id="pb" class="inp" maxlength="${maxlength}" value="${esc(value)}" autocomplete="off"></div>
    <div class="dlg-act"><button type="button" class="btn" data-close>Hủy</button><button class="btn pri" value="yes">${esc(okText)}</button></div></form>`;
  openDialog(d);
  const inp = $('#pb', d);
  inp.select();
  return new Promise((res) => d.addEventListener('close', () => res(d.returnValue === 'yes' ? inp.value.trim() : null), { once: true }));
}
