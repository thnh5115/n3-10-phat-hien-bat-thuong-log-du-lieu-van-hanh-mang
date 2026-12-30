/* Shared click-to-select filters, bound to a complete selected source. */
((root) => {
  'use strict';
  function utcValue(value) {
    if (!value || /(?:Z|[+-]\d\d:\d\d)$/i.test(value)) return value;
    return /^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?$/.test(value) ? `${value}Z` : value;
  }

  function rangeValues(time, preset) {
    if (preset === 'all') return { start: '', end: '' };
    const durations = { hour: 3600000, day: 86400000, week: 604800000 };
    if (!time?.known || !Object.hasOwn(durations, preset)) return null;
    const first = Date.parse(time.min), last = Date.parse(time.max);
    if (!Number.isFinite(first) || !Number.isFinite(last) || first > last) return null;
    return { start: new Date(Math.max(first, last - durations[preset])).toISOString(),
      end: new Date(last + 1).toISOString() };
  }

  function validOptions(data, binding) {
    if (!data || !Number.isInteger(data.total) || data.total < 0 || !data.values || !data.time) return false;
    if (Object.entries(binding).some(([key, value]) => data[key] !== value)) return false;
    if (!Number.isInteger(data.time.known) || !Number.isInteger(data.time.unknown)
      || data.time.known < 0 || data.time.unknown < 0 || data.time.known + data.time.unknown !== data.total) return false;
    for (const key of ['severity', 'source_id', 'metric_name', 'entity']) {
      if (!Array.isArray(data.values[key]) || data.values[key].length > data.total) return false;
      const seen = new Set();
      for (const item of data.values[key]) {
        if (typeof item?.value !== 'string' || !item.value || item.value.length > 128
          || !Number.isInteger(item.count) || item.count < 1 || item.count > data.total || seen.has(item.value)) return false;
        seen.add(item.value);
      }
    }
    if (data.time.known) {
      const a = Date.parse(data.time.min), b = Date.parse(data.time.max);
      return typeof data.time.min === 'string' && typeof data.time.max === 'string'
        && /(?:Z|[+-]\d\d:\d\d)$/i.test(data.time.min) && /(?:Z|[+-]\d\d:\d\d)$/i.test(data.time.max)
        && Number.isFinite(a) && Number.isFinite(b) && a <= b;
    }
    return data.time.min === null && data.time.max === null;
  }

  function create({ fields, start, end, range, note, onChange, document: doc = document, fetcher = fetch }) {
    const get = id => doc.getElementById(id);
    let turn = 0, request = null, key = null, time = null;
    const names = { severity: 'Tất cả mức độ', source_id: 'Mọi nguồn con',
      metric_name: 'Tất cả phép đo', entity: 'Tất cả đối tượng' };
    function fill(field, choices) {
      const select = get(fields[field]);
      if (!select) return;
      const previous = select.value;
      const all = doc.createElement('option');
      all.value = ''; all.textContent = names[field];
      select.replaceChildren(all);
      for (const choice of choices) {
        const option = doc.createElement('option');
        option.value = choice.value; option.textContent = `${choice.value} (${choice.count})`;
        select.append(option);
      }
      select.value = choices.some(c => c.value === previous) ? previous : '';
      select.disabled = choices.length === 0;
    }
    function syncTime() {
      const usable = Boolean(time?.known);
      if (get(range)) {
        for (const option of get(range).options) option.disabled = option.value !== 'all' && !usable;
        if (!usable) get(range).value = 'all';
      }
      const selected = rangeValues(time, get(range)?.value || 'all');
      if (selected) {
        if (get(start)) get(start).value = selected.start.replace(/Z$/, '');
        if (get(end)) get(end).value = selected.end.replace(/Z$/, '');
      }
      const manual = usable && get(range)?.value === 'custom';
      for (const id of [start, end]) {
        if (get(id)) get(id).disabled = !manual;
      }
    }
    function reset() {
      for (const id of [...Object.values(fields), start, end]) if (get(id)) get(id).value = '';
      if (get(range)) get(range).value = 'all';
      syncTime();
    }
    for (const id of Object.values(fields)) get(id)?.addEventListener('change', () => onChange());
    get(range)?.addEventListener('change', () => {
      const selected = rangeValues(time, get(range).value);
      if (selected) {
        get(start).value = selected.start.replace(/Z$/, '');
        get(end).value = selected.end.replace(/Z$/, '');
      }
      syncTime();
      if (get(range).value !== 'custom') onChange();
    });
    for (const id of [start, end]) get(id)?.addEventListener('change', () => onChange());

    async function load(url, binding) {
      const myTurn = ++turn;
      request?.abort();
      request = new AbortController();
      if (key !== url) { key = url; time = null; reset(); }
      for (const id of Object.values(fields)) if (get(id)) get(id).disabled = true;
      if (get(note)) get(note).textContent = 'Đang nạp lựa chọn từ nguồn đang xem…';
      try {
        const response = await fetcher(url, { credentials: 'same-origin', cache: 'no-store', signal: request.signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (myTurn !== turn) return false;
        if (!validOptions(data, binding)) throw new Error('Lựa chọn không khớp nguồn hoặc dữ liệu chưa đầy đủ');
        for (const field of Object.keys(fields)) fill(field, data.values[field]);
        time = data.time;
        syncTime();
        if (get(note)) get(note).textContent = data.total === 0 ? 'Nguồn chưa có bản ghi để lọc.'
          : !time.known ? 'Nguồn chưa rõ múi giờ: chưa thể lọc thời gian. Bạn vẫn có thể chọn các bộ lọc khác.'
          : `Chọn để lọc ngay · Lịch dùng giờ UTC${time.unknown ? ` · ${time.unknown} dòng chưa rõ múi giờ sẽ bị loại khi lọc thời gian` : ''}.`;
        return true;
      } catch (error) {
        if (myTurn !== turn) return false;
        time = null;
        for (const field of Object.keys(fields)) fill(field, []);
        reset();
        if (get(note)) get(note).textContent = `Chưa nạp được lựa chọn (${error.message}). Bấm Nạp lại để thử lại.`;
        return true;
      }
    }
    return { load, reset, cancel() { turn += 1; request?.abort(); } };
  }

  const exported = { utcValue, rangeValues, validOptions, create };
  if (typeof module !== 'undefined' && module.exports) module.exports = exported;
  if (root) root.N310Filters = exported;
})(typeof window === 'undefined' ? null : window);
