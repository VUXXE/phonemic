#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root="$PWD"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
mkdir -p "$data/applications" "$data/icons/hicolor/scalable/apps" "$HOME/.local/bin"
if [[ ! -x .venv/bin/python ]]; then
    uv venv --system-site-packages --python /usr/bin/python3 .venv
fi
uv pip install --python .venv/bin/python 'pyusb==1.3.1'
.venv/bin/python -c 'import usb.core, gi; gi.require_version("Adw", "1"); from gi.repository import Adw'
install -m 644 assets/icon.svg "$data/icons/hicolor/scalable/apps/io.phonemic.Receiver.svg"
printf '#!/usr/bin/env bash\nexec %q %q "$@"\n' "$root/.venv/bin/python" "$root/desktop/app.py" > "$HOME/.local/bin/phonemic"
chmod +x "$HOME/.local/bin/phonemic"
cat > "$data/applications/io.phonemic.Receiver.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Phonemic
Comment=Use an Android microphone over USB or Wi-Fi
Exec="$HOME/.local/bin/phonemic"
Icon=io.phonemic.Receiver
Terminal=false
Categories=AudioVideo;Audio;
Keywords=phone;microphone;USB;Wi-Fi;
DESKTOP
update-desktop-database "$data/applications"
