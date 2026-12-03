"""Dịch vụ giọng nói offline trên Pi: micro ESP32-S3 (WebSocket) → nhận dạng → chữ → MQTT → bộ trung tâm.

    python voice_service.py                  chạy dịch vụ (systemd: deploy/irhub-voice.service)
    python voice_service.py --file cau.wav   nhận dạng file WAV 16 kHz mono 16-bit, KHÔNG phát lệnh

Micro di động: ESP32-S3 + INMP441 (firmware Edge Node) nối ws://<Pi>:8765/. Nhấn giữ nút GPIO7 trên ESP để nói:
ESP gửi PCM 16 kHz 16-bit mono; thả nút là Pi nhận dạng cả câu. Pi không gắn micro.
Dịch vụ chỉ gửi chữ; hiểu câu và phát IR (mắt phát của Pi hoặc ESP8266) là việc của irhub (backend/irhub/voice.py).
Nhận dạng: sherpa-onnx + Zipformer tiếng Việt. Cấu hình trong backend/.env: các khóa VOICE_* ở irhub/config.py.
"""
import argparse
import array
import json
import math
import os
import signal
import sys
import threading
import time
import wave

from irhub.config import Config

RATE = 16000
FRAME_S = 0.1
FRAME_BYTES = int(RATE * FRAME_S) * 2
SENS = {'low': 1.5, 'mid': 1.0, 'high': 0.7}         # nhân vào VOICE_LEVEL


def log(msg):
    print('[Giọng nói] %s' % msg, flush=True)


def loudness(frame):
    """Mức âm (RMS) đã trừ lệch DC."""
    a = array.array('h', frame[:len(frame) // 2 * 2])
    if not a:
        return 0.0
    mean = sum(a) / float(len(a))
    return math.sqrt(sum((x - mean) ** 2 for x in a) / float(len(a)))


# ---------- nhận dạng ----------
class SherpaRecognizer:
    """Zipformer RNNT int8: giải mã một lần sau khi nói xong, 0,1–0,8 giây cho một câu lệnh trên Pi 4."""
    name = 'sherpa-onnx Zipformer'
    FILES = ('encoder.int8.onnx', 'decoder.onnx', 'joiner.int8.onnx', 'tokens.txt')

    def __init__(self, cfg):
        paths = [os.path.join(cfg.SHERPA_MODEL, f) for f in self.FILES]
        missing = [p for p in paths if not os.path.isfile(p)]
        if missing:
            raise IOError('thiếu %s (chạy: bash deploy/install_voice.sh)' % missing[0])
        import sherpa_onnx
        self.rec = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=paths[0], decoder=paths[1], joiner=paths[2], tokens=paths[3], num_threads=3, decoding_method='greedy_search')

    def transcribe(self, frames):
        a = array.array('h', b''.join(frames))
        if len(a) < RATE // 2:
            a.extend([0] * (RATE // 2 - len(a)))        # mô hình cần tối thiểu nửa giây
        s = self.rec.create_stream()
        s.accept_waveform(RATE, [x / 32768.0 for x in a])
        self.rec.decode_stream(s)
        return ' '.join(s.result.text.lower().split())


def open_recognizer(cfg):
    return SherpaRecognizer(cfg)


# ---------- micro di động ESP32-S3 qua WebSocket ----------
class EdgeServer:
    """Máy chủ WebSocket cho micro ESP32-S3 (firmware Edge Node). Giao thức đo được từ thiết bị thật (28/11/2026):
    nhấn nút → chữ "START", trong lúc giữ → gói nhị phân 320 byte (10 ms PCM 16 kHz 16-bit mono), thả → chữ "STOP".
    Mất "STOP" (rớt mạng) thì coi ngừng nhận gói GAP_S giây là đã thả nút.
    ESP tự gửi ping 15 giây một lần; Pi ping thưa hơn và chờ lâu (PING_S, PING_WAIT_S) vì ESP đang gửi tiếng có thể
    trả pong chậm: chờ 20 giây đã làm rớt kết nối vài lần khi đo."""
    GAP_S = 1.0
    PING_S = 30
    PING_WAIT_S = 60

    def __init__(self, svc, port, rate=16000, gain=1.0, max_s=10.0, dump=''):
        self.svc, self.port, self.rate, self.gain, self.max_s, self.dump = svc, port, rate, gain, max_s, dump
        self.clients = {}           # địa chỉ → thời điểm nối
        self.lock = threading.Lock()
        self.server = None

    def online(self):
        return bool(self.clients)

    def start(self):
        from websockets.sync.server import serve
        self.server = serve(self.handle, '0.0.0.0', self.port, max_size=2 ** 20,
                            ping_interval=self.PING_S, ping_timeout=self.PING_WAIT_S)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        log('Chờ micro ESP32-S3 ở ws://0.0.0.0:%d/' % self.port)

    def stop(self):
        if self.server:
            self.server.shutdown()

    def handle(self, conn):
        who = '%s:%s' % conn.remote_address[:2]
        with self.lock:
            self.clients[who] = time.time()
        log('Micro ESP32-S3 đã nối: %s' % who)
        self.svc.refresh()
        talk = None                         # None = không nói · dict = một lần nhấn giữ
        try:
            while True:
                try:
                    msg = conn.recv(timeout=self.GAP_S)
                except TimeoutError:
                    msg = None
                if isinstance(msg, str):
                    word = msg.strip().upper()
                    if word == 'START':
                        if talk:
                            self._end(talk)
                        talk = self._begin(who, conn)
                    elif word == 'STOP':
                        if talk:
                            self._end(talk)
                        talk = None
                    else:
                        log('Micro %s gửi: %s' % (who, msg[:200]))
                elif isinstance(msg, (bytes, bytearray)):
                    if talk is None:                # thiếu START: vẫn nhận
                        talk = self._begin(who, conn)
                    if talk['take'] and time.time() - talk['t'] <= self.max_s:
                        talk['pcm'].append(bytes(msg))
                elif talk:                          # im quá lâu mà không có STOP
                    self._end(talk)
                    talk = None
        except Exception as e:                      # ConnectionClosed hoặc lỗi mạng
            if talk:
                self._end(talk)
            log('Micro ESP32-S3 ngắt: %s (%s)' % (who, type(e).__name__))
        finally:
            with self.lock:
                self.clients.pop(who, None)
            self.svc.refresh()

    def _begin(self, who, conn=None):
        return {'who': who, 't': time.time(), 'pcm': [], 'take': self.svc.begin_remote(who), 'conn': conn}

    @staticmethod
    def _reply(conn, text):
        """Trả kết quả về ESP32-S3 (firmware in ra Serial): TEXT:<câu> | ERR:too_short | ERR:empty | ERR:stt.
        ESP32-S3 đã ngắt thì bỏ qua: kết quả vẫn đi tiếp sang irhub qua MQTT."""
        if conn is None:
            return
        try:
            conn.send(text)
        except Exception:          # noqa: BLE001 — mất kết nối giữa chừng không được làm hỏng việc nhận dạng
            pass

    def _end(self, talk):
        if not talk['take']:
            return
        pcm = b''.join(talk['pcm'])
        if self.dump:
            try:
                os.makedirs(self.dump, exist_ok=True)
                with wave.open(os.path.join(self.dump, time.strftime('esp-%Y%m%d-%H%M%S.wav')), 'wb') as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(self.rate)
                    w.writeframes(pcm)
            except OSError as e:
                log('Không lưu được file âm thanh: %s' % e)
        conn = talk.get('conn')
        self.svc.finish_remote(pcm, self.rate, self.gain, reply=lambda msg: self._reply(conn, msg))


def pcm_frames(pcm, rate=16000, gain=1.0):
    """PCM 16-bit mono bất kỳ tần số → khung 0,1 giây 16 kHz (đổi tần số kiểu tuyến tính nếu khác 16 kHz)."""
    a = array.array('h', pcm[:len(pcm) // 2 * 2])
    if rate != RATE and len(a) > 1:
        step = rate / float(RATE)
        a = array.array('h', (a[min(len(a) - 1, int(i * step))] for i in range(int(len(a) / step))))
    if gain != 1.0:
        a = array.array('h', (max(-32768, min(32767, int(v * gain))) for v in a))
    b = a.tobytes()
    return [b[i:i + FRAME_BYTES] for i in range(0, len(b) - FRAME_BYTES + 1, FRAME_BYTES)]


# ---------- dịch vụ ----------
class Service:
    """Nối EdgeServer với bộ trung tâm qua MQTT: status (sẵn sàng khi có micro nối và có mô hình),
    listening (đang nói), result (chữ hoặc lỗi). Nhận config (bật/tắt, độ nhạy) từ bộ trung tâm."""

    def __init__(self, cfg, client, recognizer):
        self.cfg, self.client, self.recognizer = cfg, client, recognizer
        self.p = cfg.MQTT_PREFIX
        self.online = None
        self.enabled, self.factor = True, 1.0
        self._busy = threading.Lock()
        self.edge = None            # EdgeServer

    def publish(self, topic, payload, retain=False):
        self.client.publish('%s/voice/%s' % (self.p, topic), json.dumps(payload, ensure_ascii=False), qos=1, retain=retain)

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            return log('MQTT từ chối kết nối: %s' % reason_code)
        client.subscribe('%s/voice/config' % self.p, 1)
        self.publish('status', {'online': bool(self.online)}, retain=True)

    def on_message(self, client, userdata, msg):
        try:
            if msg.topic.endswith('/voice/config'):
                d = json.loads(msg.payload.decode('utf-8') or '{}')
                self.enabled = bool(d.get('enabled', True))
                self.factor = SENS.get(d.get('sensitivity'), 1.0)
        except Exception as e:                      # lỗi trong callback làm chết luồng MQTT
            log('Bỏ qua tin MQTT hỏng: %r' % e)

    def refresh(self):
        """Báo bộ trung tâm micro có dùng được không: có ESP32-S3 đang nối và có mô hình nhận dạng."""
        online = bool(self.edge and self.edge.online() and self.recognizer)
        if online != self.online:
            self.online = online
            log('Micro: %s' % ('ESP32-S3 sẵn sàng' if online else 'chưa có ESP32-S3 nối tới' if self.recognizer else 'thiếu mô hình'))
            self.publish('status', {'online': online}, retain=True)

    def begin_remote(self, who):
        """ESP32-S3 bắt đầu gửi tiếng (đang nhấn giữ nút). False = bỏ qua lần này (đang tắt hoặc đang nghe)."""
        if not self.enabled or not self.recognizer:
            log('Bỏ qua tiếng từ %s: %s' % (who, 'đang tắt trong Cài đặt' if self.recognizer else 'thiếu mô hình'))
            return False
        if not self._busy.acquire(blocking=False):
            log('Bỏ qua tiếng từ %s: đang nghe câu khác' % who)
            return False
        log('Micro %s: đang nói…' % who)
        self.publish('listening', {})
        return True

    def finish_remote(self, pcm, rate=16000, gain=1.0, reply=None):
        """Đã thả nút: nhận dạng ở luồng riêng để luồng WebSocket nhận tiếp. reply(chuỗi) gửi kết quả về ESP32-S3."""
        threading.Thread(target=self._finish_remote, args=(pcm, rate, gain, reply), daemon=True).start()

    def _finish_remote(self, pcm, rate, gain, reply=None):
        reply = reply or (lambda msg: None)
        try:
            frames = pcm_frames(pcm, rate, gain)
            peak = max((loudness(f) for f in frames), default=0.0)
            ms = int(len(frames) * FRAME_S * 1000)
            need = self.cfg.VOICE_LEVEL * self.factor
            if ms < 300 or peak < need:
                log('Không có tiếng nói từ micro ESP32-S3: %d ms, mức lớn nhất %d, cần ≥ %d' % (ms, peak, need))
                reply('ERR:too_short' if ms < 300 else 'ERR:empty')
                return self.publish('result', {'text': '', 'error': 'no_speech'})
            t = time.time()
            text = self.recognizer.transcribe(iter(frames))
            log("Nghe được (%d ms, nhận dạng %.2f s): '%s'" % (ms, time.time() - t, text))
            reply('TEXT:%s' % text if text else 'ERR:empty')
            self.publish('result', {'text': text} if text else {'text': '', 'error': 'no_speech'})
        except Exception as e:
            log('Lỗi khi nhận dạng tiếng từ ESP32-S3: %s' % e)
            reply('ERR:stt')
            self.publish('result', {'text': '', 'error': 'error'})
        finally:
            self._busy.release()


def serve(cfg):
    import paho.mqtt.client as mqtt
    try:
        recognizer = open_recognizer(cfg)
        log('Bộ nhận dạng: %s' % recognizer.name)
    except Exception as e:
        log('Chưa nhận dạng được: %s' % e)
        recognizer = None
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='irhub-voice')
    if cfg.MQTT_USER:
        client.username_pw_set(cfg.MQTT_USER, cfg.MQTT_PASS)
    svc = Service(cfg, client, recognizer)
    client.will_set('%s/voice/status' % svc.p, json.dumps({'online': False}), qos=1, retain=True)
    client.on_connect, client.on_message = svc.on_connect, svc.on_message
    client.reconnect_delay_set(min_delay=1, max_delay=10)
    svc.edge = EdgeServer(svc, cfg.VOICE_WS_PORT, cfg.VOICE_WS_RATE, cfg.VOICE_WS_GAIN, cfg.VOICE_WS_MAX_S, cfg.VOICE_WS_DUMP)
    try:
        svc.edge.start()
    except OSError as e:
        log('Không mở được cổng %d cho micro ESP32-S3: %s' % (cfg.VOICE_WS_PORT, e))
        return 1
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    svc.refresh()
    client.connect_async(cfg.MQTT_HOST, cfg.MQTT_PORT, keepalive=30)
    client.loop_start()
    log('Sẵn sàng: mô hình %s' % (recognizer.name if recognizer else 'THIẾU'))
    stop.wait()
    client.publish('%s/voice/status' % svc.p, json.dumps({'online': False}), qos=1, retain=True)
    time.sleep(0.2)
    client.disconnect()
    client.loop_stop()
    svc.edge.stop()
    return 0


def main(argv=None, cfg=Config):
    ap = argparse.ArgumentParser(description='Dịch vụ giọng nói offline của bộ trung tâm IR (micro ESP32-S3)')
    ap.add_argument('--file', metavar='WAV', help='nhận dạng một file WAV, không phát lệnh')
    a = ap.parse_args(argv)
    if a.file:
        with wave.open(a.file, 'rb') as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
                print('Cần WAV 16 kHz, mono, 16-bit.')
                return 1
            print(open_recognizer(cfg).transcribe(iter(lambda: w.readframes(FRAME_BYTES // 2), b'')))
        return 0
    return serve(cfg)


if __name__ == '__main__':
    sys.exit(main())
