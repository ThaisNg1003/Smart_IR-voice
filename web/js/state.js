// Trạng thái chung của giao diện và các hàm tải dữ liệu từ bộ trung tâm.
import { api } from './api.js';
import { toast } from './util.js';

export const store = {
  get(k, d) { try { const v = localStorage.getItem('irvoice.' + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem('irvoice.' + k, JSON.stringify(v)); } catch (e) { /* trình duyệt chặn bộ nhớ */ } },
};

export const S = {
  auth: null,            // GET /api/auth: {required, ok}
  online: null,          // còn kết nối bộ trung tâm?
  loaded: false,
  system: null,          // GET /api/system
  rooms: [], devices: [], slaves: [],
  controls: null,        // GET /api/controls: chế độ, gió, nguồn vào, nút cần học, tên nút
  voice: null,           // GET /api/voice: cài đặt module giọng nói
  room: 'all',           // bộ lọc phòng trên Bảng điều khiển
  selectedId: store.get('sel', null),
  lastSent: null,        // "Bật → Tivi phòng khách"
  timers: [],            // GET /api/timers: hẹn giờ một lần đang chờ
  vui: { state: 'idle' },   // thanh giọng nói: idle | listening | done
  histFilter: 'all',
  add: null,             // trình thêm/sửa thiết bị (pages/add.js)
  hooks: { render() {}, poll() {} },
};

/** Biểu tượng, tên và mô tả theo loại thiết bị — đúng như thiết kế */
export const TYPE = {
  tv: { label: 'Tivi', add: 'Tivi', icon: 'tv', desc: 'Âm lượng, kênh, nguồn vào' },
  ac: { label: 'Điều hòa', add: 'Điều hòa', icon: 'ac', desc: 'Nhiệt độ, chế độ, tốc độ gió' },
  projector: { label: 'Máy chiếu', add: 'Máy chiếu', icon: 'pj', desc: 'Nguồn vào, dừng hình' },
  other: { label: 'Thiết bị IR', add: 'Thiết bị IR khác', icon: 'ir', desc: 'Quạt, loa, đèn… tự học từng nút' },
};
export const typeOf = (code) => TYPE[code] || TYPE.other;
/** Nút chuẩn ngoài danh sách học bắt buộc, gợi ý khi thêm nút: chọn đúng tên này thì bảng điều khiển dùng được ngay */
export const EXTRA_KEYS = {
  tv: ['mute', 'source', 'up', 'down', 'left', 'right', 'ok', 'back', 'home'],
  // Điều hòa: remote gửi cả trạng thái → Bật / Tắt riêng và mã "Bật n°C" (temp_n) dùng chắc chắn hơn Nhiệt độ +/−
  ac: ['power_on', 'power_off', 'fan_speed', ...Array.from({ length: 15 }, (_, i) => 'temp_' + (16 + i))],
  projector: ['freeze', 'blank'], other: [],
};

export async function loadBase() {
  const [rooms, devices, slaves, controls, voice] = await Promise.all([
    api('GET', '/api/rooms'), api('GET', '/api/devices'), api('GET', '/api/slaves'),
    S.controls ? S.controls : api('GET', '/api/controls'), api('GET', '/api/voice').catch(() => null),
  ]);
  Object.assign(S, { rooms, devices, slaves, controls, voice, loaded: true });
  if (S.room !== 'all' && !rooms.some((r) => r.id === S.room)) S.room = 'all';
  if (S.lastSent === null) {
    const h = await api('GET', '/api/history?limit=20').catch(() => []);
    const last = h.find((x) => x.status === 'ok' && x.label);
    S.lastSent = last ? `${last.label} → ${last.device_name}` : '—';
  }
}

export async function reloadDevices() {
  S.devices = await api('GET', '/api/devices');
}

export const device = (id) => S.devices.find((d) => d.id === id);
export const roomName = (id) => (S.rooms.find((r) => r.id === id) || {}).name || 'Chưa gán phòng';
export const keyLabel = (k) => (S.controls && S.controls.key_labels[k]) || k;
// Điều hòa đã nhận ra giao thức (d.codec, vd Panasonic): bộ trung tâm tự dựng mã cho mọi nút trạng thái
// (Bật/Tắt, nhiệt độ, chế độ, gió) từ nút Nguồn, nên các nút này không cần học.
const AC_STATE_KEY = /^(power_on|power_off|temp_.+|mode(_.+)?|fan_.+)$/;
export const autoKey = (d, k) => !!(d && d.type === 'ac' && d.codec && AC_STATE_KEY.test(k));

export function selectDevice(id) {
  S.selectedId = id;
  store.set('sel', id);
}

export function handleErr(e) {
  if (e.code === 'auth') return;   // màn hình nhập PIN đã hiện
  if (e.status === 429 || e.code === 'busy') return toast('Bộ phát đang bận, thử lại sau 1 giây');
  if (e.status === 0) { S.hooks.poll(); return toast('Không kết nối được bộ trung tâm', 'err'); }
  toast(e.message || 'Có lỗi xảy ra', 'err');
}
