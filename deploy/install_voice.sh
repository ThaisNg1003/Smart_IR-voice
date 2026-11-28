#!/usr/bin/env bash
# Cài phần nghe tiếng nói offline cho bộ trung tâm IR. Micro là ESP32-S3 (qua Wi-Fi), Pi không gắn micro.
# Chạy được nhiều lần, chưa bật ESP32-S3 vẫn cài được (ESP nối tới là dùng được, không cần chạy lại script).
#
#   cd ~/ir-control && bash deploy/install_voice.sh          (tự hỏi mật khẩu sudo khi cần)
#
#   1. apt: curl                          4. Ghi SHERPA_MODEL vào backend/.env nếu thiếu
#   2. pip: requirements-voice.txt        5. Thử bộ hiểu câu
#   3. Mô hình nhận dạng (~/models)       6. Dịch vụ irhub-voice (cổng WebSocket 8765 cho ESP32-S3)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
PY="$BACKEND/.venv/bin/python"
MODELS="${MODELS_DIR:-$HOME/models}"
step() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[LỖI] %s\033[0m\n' "$*"; exit 1; }

[ "${1:-}" = "" ] || { printf 'Không cần tham số. Dùng: bash deploy/install_voice.sh\n'; exit 1; }

[ "$(id -u)" -ne 0 ] || die "Đừng chạy bằng sudo. Chạy: bash deploy/install_voice.sh"
[ -x "$PY" ] || die "Chưa có backend/.venv. Chạy deploy/install_pi.sh trước."
cd "$BACKEND"

step "1/6 Gói hệ thống"
NEED=()
for p in curl; do dpkg -s "$p" >/dev/null 2>&1 || NEED+=("$p"); done
if [ "${#NEED[@]}" -gt 0 ]; then sudo apt-get update && sudo apt-get install -y "${NEED[@]}"; else echo "Đã đủ."; fi

step "2/6 Thư viện Python"
if "$PY" -c 'import sherpa_onnx, websockets' 2>/dev/null; then echo "Đã có sherpa-onnx, websockets."; else
  "$PY" -m pip install --only-binary=:all: -r requirements-voice.txt
fi

step "3/6 Mô hình nhận dạng"
mkdir -p "$MODELS"
REPO="https://huggingface.co/hynt/Zipformer-30M-RNNT-6000h/resolve/ad6f873b5f5b6ed083821253a88d81afed2505c4"
Z="$MODELS/zipformer-vi-30M-int8"
mkdir -p "$Z"
fetch() {   # tên-gốc tên-lưu sha256
  if [ -f "$Z/$2" ] && echo "$3  $Z/$2" | sha256sum -c --status; then echo "Đã có $2"; return; fi
  curl -fL --retry 3 -o "$Z/$2.tmp" "$REPO/$1" || die "Không tải được $1 (cần Internet khi cài)."
  echo "$3  $Z/$2.tmp" | sha256sum -c --status || die "$2 tải về sai mã kiểm tra."
  mv "$Z/$2.tmp" "$Z/$2"
}
fetch encoder-epoch-20-avg-10.int8.onnx encoder.int8.onnx 8ef5286dd427eb108055c2ddc1982aa31e544706072d5ea228729292dacade68
fetch decoder-epoch-20-avg-10.onnx      decoder.onnx      cf2aa385b82c9d5d40cd29c3188af52d0249b3b78f0d4b7eb84ad502d50c7e7f
fetch joiner-epoch-20-avg-10.int8.onnx  joiner.int8.onnx  7311d2e17b810ecea515d79c71cc4668af8759256a06fa01d27047772320c821
fetch config.json                       tokens.txt        ca8171f8bbd516c050b627582f2125c8f5f1f6ed967ab41b0fa9aae2cf61b492
[ -f "$Z/NGUON.txt" ] || printf '%s\n' "Zipformer-30M-RNNT-6000h, tác giả hynt" "https://huggingface.co/hynt/Zipformer-30M-RNNT-6000h" \
  "Giấy phép CC BY-NC-ND 4.0: phi thương mại, phải ghi nguồn, không phân phối bản chỉnh sửa." > "$Z/NGUON.txt"
echo "Zipformer của hynt: giấy phép CC BY-NC-ND 4.0 (phi thương mại, ghi nguồn khi dùng trong báo cáo)."

step "4/6 Cấu hình backend/.env"
touch .env
if [ -n "$(tail -c1 .env)" ]; then echo >> .env; fi
put() { if grep -q "^$1=" .env; then echo "Giữ $1 đã có"; else echo "$1=$2" >> .env; echo "Thêm $1=$2"; fi; }
put SHERPA_MODEL "$Z"

step "5/6 Thử bộ hiểu câu"
"$PY" "$ROOT/nlu/evaluate.py" --quick || die "Bộ hiểu câu không đạt, chưa khởi động dịch vụ."

step "6/6 Dịch vụ irhub-voice"
UNIT="$(mktemp)"
sed -e "s|^User=.*|User=$(id -un)|" -e "s|/home/ir/ir-control|$ROOT|g" "$ROOT/deploy/irhub-voice.service" > "$UNIT"
sudo install -m 644 "$UNIT" /etc/systemd/system/irhub-voice.service
rm -f "$UNIT"
sudo systemctl daemon-reload
sudo systemctl enable irhub-voice >/dev/null
pkill -u "$(id -un)" -f 'voice_service\.py' 2>/dev/null || true     # bản chạy tay (thử nghiệm) đang giữ cổng 8765
sudo systemctl restart irhub irhub-voice
sleep 6
for s in irhub irhub-voice; do
  if systemctl is-active --quiet "$s"; then echo "$s đang chạy."; else journalctl -u "$s" -n 20 --no-pager; die "$s không chạy."; fi
done
echo "Micro ESP32-S3: tự nối ws://<IP Pi>:8765/, nhấn giữ nút GPIO7 trên ESP để nói."
echo "Xong. Log: journalctl -u irhub-voice -f · thử nhận dạng file: .venv/bin/python voice_service.py --file cau.wav"
