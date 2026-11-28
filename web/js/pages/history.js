// Trang "Lịch sử lệnh": mọi lệnh đã phát tới thiết bị, lọc theo cách điều khiển.
import { api } from '../api.js';
import { S, handleErr } from '../state.js';
import { $, esc, hhmm } from '../util.js';

const FILTERS = [['all', 'Tất cả'], ['voice', 'Giọng nói'], ['typed', 'Gõ lệnh'], ['web', 'Bấm nút']];
const SOURCE = { voice: 'Giọng nói', typed: 'Gõ lệnh', web: 'Bấm nút', cli: 'Lệnh ir' };
const RESULT = { ok: 'Đã gửi', not_understood: 'Không hiểu lệnh', offline: 'Bộ phát mất kết nối', timeout: 'Không phản hồi', error: 'Lỗi khi phát' };
const PAGE = 60;

let el = null, rows = [], more = false;

export function render(main) {
  main.innerHTML = `<div class="page mid">
    <div class="ph-text"><h1 style="font-size:28px">Lịch sử lệnh</h1>
      <p class="muted">Mọi lệnh đã phát tới thiết bị, bằng giọng nói, gõ phím hoặc bấm nút.</p></div>
    <div class="chips" role="group" aria-label="Lọc theo cách điều khiển" id="hf"></div>
    <div class="tablebox"><table><thead><tr><th>Thời gian</th><th>Lệnh</th><th>Thiết bị</th><th>Cách điều khiển</th><th>Kết quả</th></tr></thead>
      <tbody id="hb"></tbody></table><p class="empty" id="hempty" hidden>Chưa có lệnh nào.</p></div>
    <button type="button" class="btn more" id="hmore" hidden>Xem thêm</button>
  </div>`;
  el = main.firstElementChild;
  $('#hf', el).addEventListener('click', (e) => {
    const b = e.target.closest('[data-f]');
    if (!b) return;
    S.histFilter = b.dataset.f;
    paintFilters();
    load();
  });
  $('#hmore', el).addEventListener('click', () => load(true));
  paintFilters();
  load();
}

const mounted = () => el && el.isConnected;

function paintFilters() {
  $('#hf', el).innerHTML = FILTERS.map(([f, l]) => `<button type="button" class="pill" data-f="${f}" aria-pressed="${S.histFilter === f}">${l}</button>`).join('');
}

async function load(append = false) {
  const last = append ? rows[rows.length - 1] : null;
  let q = `/api/history?limit=${PAGE}` + (S.histFilter !== 'all' ? '&filter=' + S.histFilter : '');
  if (last) q += `&before=${last.at}&before_id=${last.id}`;
  try {
    const got = await api('GET', q);
    rows = append ? rows.concat(got) : got;
    more = got.length === PAGE;
    paint();
  } catch (e) { handleErr(e); }
}

function row(h) {
  const cmd = h.status === 'not_understood' ? `“${h.text}”` : h.label || h.key || '—';
  const src = h.source in SOURCE ? h.source : 'web';
  return `<tr><td class="t">${hhmm(h.at)}</td><td class="c">${esc(cmd)}</td><td>${esc(h.device_name || '—')}</td>
    <td><span class="src ${src}">${SOURCE[src]}</span></td>
    <td class="res${h.status === 'ok' ? '' : ' fail'}">${RESULT[h.status] || h.status}${h.status === 'ok' && h.latency_ms != null ? ` <span class="muted" style="font-weight:400">· ${h.latency_ms} ms</span>` : ''}</td></tr>`;
}

function paint() {
  if (!mounted()) return;
  $('#hb', el).innerHTML = rows.map(row).join('');
  $('#hempty', el).hidden = rows.length > 0;
  $('#hmore', el).hidden = !more;
}

/** Sự kiện history: một lệnh vừa được ghi */
export function onHistory(h) {
  if (!mounted()) return;
  if (S.histFilter !== 'all' && h.source !== S.histFilter) return;
  rows.unshift(h);
  paint();
}
