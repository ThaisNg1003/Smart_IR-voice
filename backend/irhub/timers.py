"""Hẹn giờ một lần: "tắt điều hòa sau 30 phút". Hub gọi tick() 15 giây một lần."""
from .db import now_ms

LATE_MS = 10 * 60000        # quá hạn hơn 10 phút (mất điện, Pi tắt) thì bỏ, không phát muộn


class Timers:
    def __init__(self, hub):
        self.hub = hub

    def add(self, dev, value, minutes, source, text):
        now = now_ms()
        due = now + minutes * 60000
        tid, _ = self.hub.db.run('INSERT INTO timers (device_id, action, due_at, created_at, source, text) VALUES (?, ?, ?, ?, ?, ?)',
                                 (dev['id'], value, due, now, source, text))
        self._changed()
        return {'id': tid, 'due_at': due}

    def list(self):
        return self.hub.db.all(
            'SELECT t.*, d.name AS device_name, r.name AS room_name FROM timers t JOIN devices d ON d.id = t.device_id '
            'JOIN rooms r ON r.id = d.room_id ORDER BY t.due_at, t.id')

    def cancel(self, ids):
        n = sum(self.hub.db.run('DELETE FROM timers WHERE id = ?', (i,))[1] for i in ids)
        if n:
            self._changed()
        return n

    def tick(self, now=None):
        now = now or now_ms()
        for t in self.hub.db.all('SELECT * FROM timers WHERE due_at <= ? ORDER BY due_at, id', (now,)):
            if not self.hub.db.run('DELETE FROM timers WHERE id = ?', (t['id'],))[1]:
                continue                        # vừa được hủy
            self._changed()
            try:
                self._fire(t, now)
            except Exception as e:              # một hẹn giờ lỗi không được chặn các hẹn giờ sau
                self._tell(t, False, 'Hẹn giờ không chạy được: %s' % e)

    def _fire(self, t, now):
        hub, dev = self.hub, self.hub.device_row(t['device_id'])
        if not dev:
            return
        word = 'Bật' if t['action'] == 'on' else 'Tắt'
        if now - t['due_at'] > LATE_MS:
            return self._tell(t, False, 'Bỏ hẹn giờ %s %s vì đã quá hạn hơn 10 phút.' % (word.lower(), dev['name']))
        if hub.already(dev, t['action']):
            return self._tell(t, True, 'Hẹn giờ: %s đã ở trạng thái “%s” nên không phát.' % (dev['name'], word))
        status, _, _, _ = hub.do_action(dev, 'power', t['action'], source=t['source'],
                                        text=('Hẹn giờ: %s' % t['text'])[:200], force=True)
        if status == 'ok':
            self._tell(t, True, 'Hẹn giờ: đã phát %s → %s' % (word, dev['name']))
        else:
            self._tell(t, False, 'Hẹn giờ %s %s: phát không thành công (%s).' % (word.lower(), dev['name'], status))

    def _tell(self, t, ok, msg):
        print('[Hẹn giờ]', msg)
        self.hub.events.publish('voice', {'state': 'result', 'text': t['text'], 'source': t['source'], 'ok': ok, 'msg': msg})

    def _changed(self):
        self.hub.events.publish('timers', {})
