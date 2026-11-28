#!/usr/bin/env bash
# Cài toàn bộ phần mềm cho bộ trung tâm IR trên Raspberry Pi 4 (Raspberry Pi OS Trixie). Chạy được nhiều lần.
#
#   cd ~/ir-control && bash deploy/install_pi.sh
#
# Script sẽ hỏi: mật khẩu sudo của Pi, mã PIN giao diện web, mật khẩu MQTT (lần đầu).
# Các bước:
#   1. Bật driver mắt thu (GPIO17) và module phát 360° (GPIO18) trong /boot/firmware/config.txt
#   2. apt: git, python3-venv, mosquitto, mosquitto-clients, v4l-utils (ir-ctl), sqlite3
#   3. Python: backend/.venv + flask, paho-mqtt, waitress, pytest
#   4. backend/.env: chế độ thật, PIN, tài khoản MQTT
#   5. Mosquitto: bắt buộc đăng nhập, mở cổng 1883 cho ESP8266
#   6. Lệnh tắt `ir`
#   7. Dịch vụ irhub tự chạy khi bật Pi
#   8. Khởi động lại nếu vừa bật driver
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
CFG="${IRHUB_CFG:-/boot/firmware/config.txt}"
NEED_REBOOT=0
step() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[LỖI] %s\033[0m\n' "$*"; exit 1; }

[ "$(id -u)" -ne 0 ] || die "Đừng chạy bằng sudo. Chạy: bash deploy/install_pi.sh (script tự hỏi sudo khi cần)."
[ -f "$BACKEND/app.py" ] || die "Không thấy $BACKEND/app.py. Hãy chép cả thư mục ir-control vào ~/ rồi chạy lại."
grep -qi 'raspberry pi' /proc/device-tree/model 2>/dev/null || warn "Máy này không giống Raspberry Pi, vẫn tiếp tục."
sudo -v

# ---------- 1. driver IR ----------
step "1/8 Bật driver mắt thu (GPIO17) và module phát (GPIO18)"
[ -f "$CFG" ] || die "Không thấy $CFG (Raspberry Pi OS cũ dùng /boot/config.txt: sửa biến CFG trong script)."
if grep -q '^dtoverlay=gpio-ir,gpio_pin=17' "$CFG" && grep -q '^dtoverlay=gpio-ir-tx,gpio_pin=' "$CFG"; then     # chân phát có thể đã dời cho micro I2S
  echo "Đã có sẵn 2 dòng dtoverlay."
else
  sudo cp "$CFG" "$CFG.bak-irhub-$(date +%Y%m%d%H%M%S)"
  printf '\n[all]\n# Bộ trung tâm IR (ir-control)\ndtoverlay=gpio-ir,gpio_pin=17\ndtoverlay=gpio-ir-tx,gpio_pin=18\n' | sudo tee -a "$CFG" >/dev/null
  echo "Đã thêm 2 dòng vào $CFG (bản sao lưu: $CFG.bak-irhub-*)."
  NEED_REBOOT=1
fi

# ---------- 2. apt ----------
step "2/8 Cài gói hệ thống"
sudo apt-get update
sudo apt-get install -y git python3-venv python3-pip mosquitto mosquitto-clients v4l-utils sqlite3
if dpkg -s lirc >/dev/null 2>&1; then
  warn "Gói lirc đang cài: dịch vụ lircd sẽ chiếm /dev/lirc*. Tắt nó."
  sudo systemctl disable --now lircd.service lircd.socket 2>/dev/null || true
fi

# ---------- 3. Python ----------
step "3/8 Môi trường Python (backend/.venv)"
cd "$BACKEND"
if [ -d .venv/Scripts ] || { [ -d .venv ] && ! .venv/bin/python -c 'import sys' 2>/dev/null; }; then
  echo "Xóa .venv chép từ Windows (không chạy được trên Pi)."
  rm -rf .venv
fi
[ -d .venv ] || python3 -m venv .venv
if ! .venv/bin/pip install -q -r requirements-dev.txt; then
  warn "pip không tải được thư viện, chuyển sang gói apt."
  sudo apt-get install -y python3-flask python3-paho-mqtt python3-waitress python3-pytest
  rm -rf .venv && python3 -m venv --system-site-packages .venv
fi
.venv/bin/python -c 'import flask, paho.mqtt, waitress; from importlib.metadata import version as v; print("flask", v("flask"), "· paho-mqtt OK · waitress OK")'

# ---------- 4. .env ----------
step "4/8 Cấu hình backend/.env"
[ -f .env ] || cp .env.example .env
chmod 600 .env                                   # file mẫu có thể chỉ đọc; .env chứa mật khẩu nên chỉ chủ đọc/ghi
getenv() { grep -E "^$1=" .env | tail -1 | cut -d= -f2-; }
setenv() { .venv/bin/python - "$1" "$2" <<'PY'
import sys, re
k, v = sys.argv[1], sys.argv[2]
lines = open('.env', encoding='utf-8').read().splitlines()
for i, l in enumerate(lines):
    if re.match(r'^%s=' % re.escape(k), l):
        lines[i] = '%s=%s' % (k, v); break
else:
    lines.append('%s=%s' % (k, v))
open('.env', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
PY
}
PIN="$(getenv IRHUB_PIN)"
if [ -z "$PIN" ]; then
  read -rp "Đặt mã PIN cho giao diện web (4–6 chữ số, Enter = không dùng PIN): " PIN
fi
MQTT_PASS="$(getenv MQTT_PASS)"
NEW_MQTT=0
if [ -z "$MQTT_PASS" ]; then
  while true; do
    read -rsp "Đặt mật khẩu MQTT (ESP8266 dùng chung mật khẩu này): " P1; echo
    read -rsp "Nhập lại: " P2; echo
    [ -n "$P1" ] && [ "$P1" = "$P2" ] && break
    warn "Trống hoặc không khớp, nhập lại."
  done
  MQTT_PASS="$P1"; NEW_MQTT=1
fi
setenv IRHUB_SIMULATE 0
setenv IRHUB_PIN "$PIN"
setenv MQTT_USER irhub
setenv MQTT_PASS "$MQTT_PASS"
echo "Đã ghi .env (chế độ THẬT, MQTT_USER=irhub)."

# ---------- 5. Mosquitto ----------
step "5/8 Mosquitto (MQTT có mật khẩu)"
if [ "$NEW_MQTT" = 1 ] || [ ! -s /etc/mosquitto/passwd ] || ! sudo grep -q '^irhub:' /etc/mosquitto/passwd; then
  sudo touch /etc/mosquitto/passwd
  sudo mosquitto_passwd -b /etc/mosquitto/passwd irhub "$MQTT_PASS"
fi
sudo chown mosquitto: /etc/mosquitto/passwd && sudo chmod 600 /etc/mosquitto/passwd
sudo cp "$ROOT/deploy/mosquitto-irhub.conf" /etc/mosquitto/conf.d/irhub.conf
sudo systemctl enable mosquitto >/dev/null 2>&1
sudo systemctl restart mosquitto
systemctl is-active --quiet mosquitto && echo "Mosquitto đang chạy, cổng 1883." || die "Mosquitto không chạy: journalctl -u mosquitto -n 30"

# ---------- 6. lệnh ir ----------
step "6/8 Lệnh tắt ir"
LINE="alias ir=\"$BACKEND/.venv/bin/python $BACKEND/tools/ir_cli.py\""
if grep -q '^alias ir=' ~/.bashrc 2>/dev/null; then
  sed -i "s|^alias ir=.*|$LINE|" ~/.bashrc
else
  echo "$LINE" >> ~/.bashrc
fi
echo "Đã thêm vào ~/.bashrc (mở cửa sổ SSH mới hoặc chạy: source ~/.bashrc)."

# ---------- 7. dịch vụ ----------
step "7/8 Dịch vụ irhub (tự chạy khi bật Pi)"
sed -e "s|^User=.*|User=$USER|" -e "s|/home/ir/ir-control|$ROOT|g" "$ROOT/deploy/irhub.service" | sudo tee /etc/systemd/system/irhub.service >/dev/null
id -nG "$USER" | grep -qw video || { sudo usermod -aG video "$USER"; NEED_REBOOT=1; }
sudo systemctl daemon-reload
sudo systemctl enable irhub >/dev/null 2>&1
if [ "$NEED_REBOOT" = 0 ]; then
  sudo systemctl restart irhub
  sleep 4
  systemctl is-active --quiet irhub && echo "irhub đang chạy." || warn "irhub chưa chạy: journalctl -u irhub -n 50"
else
  echo "Dịch vụ sẽ tự chạy sau khi khởi động lại."
fi

# ---------- 8. xong ----------
step "8/8 Xong"
IP="$(hostname -I | awk '{print $1}')"
echo "Giao diện web : http://$IP:8000"
echo "Kiểm tra      : ir kiemtra        (sau khi khởi động lại / mở SSH mới)"
echo "Log           : journalctl -u irhub -f"
ls /dev/lirc* 2>/dev/null && echo "Thiết bị IR   : đã có" || echo "Thiết bị IR   : chưa có (cần khởi động lại)"
if [ "$NEED_REBOOT" = 1 ]; then
  read -rp "Cần khởi động lại Pi để bật driver IR. Khởi động lại ngay? (c/k): " A
  case "$A" in c|C|co|y|Y) sudo reboot ;; *) echo "Nhớ chạy: sudo reboot" ;; esac
fi
