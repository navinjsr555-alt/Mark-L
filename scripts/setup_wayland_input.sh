#!/usr/bin/env bash
set -euo pipefail

RULE_PATH="/etc/udev/rules.d/99-markl-uinput.rules"
UNIT_NAME="markl-ydotoold.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_PATH="$UNIT_DIR/$UNIT_NAME"

remove_setup() {
    systemctl --user disable --now "$UNIT_NAME" >/dev/null 2>&1 || true
    rm -f "$UNIT_PATH"
    systemctl --user daemon-reload
    sudo rm -f "$RULE_PATH"
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
    sudo udevadm settle
    printf '%s\n' "Removed Mark-L's ydotool service and uinput rule."
}

if [[ "${1:-}" == "--remove" ]]; then
    command -v systemctl >/dev/null || { printf '%s\n' "systemctl was not found." >&2; exit 1; }
    remove_setup
    exit 0
fi

if [[ -n "${1:-}" ]]; then
    printf 'Usage: %s [--remove]\n' "$0" >&2
    exit 2
fi

if [[ "${EUID}" -eq 0 ]]; then
    printf '%s\n' "Run this script as your normal desktop user. It requests sudo only for the udev rule." >&2
    exit 1
fi

YDOTOOLD="$(command -v ydotoold || true)"
if [[ -z "$YDOTOOLD" ]]; then
    printf '%s\n' "ydotoold is missing. Install the ydotool package first." >&2
    exit 1
fi
if [[ ! -c /dev/uinput ]]; then
    printf '%s\n' "/dev/uinput is missing. Enable the kernel uinput device first." >&2
    exit 1
fi
command -v systemctl >/dev/null || { printf '%s\n' "systemctl was not found." >&2; exit 1; }

USER_GROUP="$(id -gn)"
sudo -v
printf 'KERNEL=="uinput", GROUP="%s", MODE="0660"\n' "$USER_GROUP" \
    | sudo tee "$RULE_PATH" >/dev/null
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
sudo udevadm settle

if [[ ! -w /dev/uinput ]]; then
    printf '%s\n' "The uinput device is still not writable. Check the udev rule and your desktop security policy." >&2
    exit 1
fi

mkdir -p "$UNIT_DIR"
cat > "$UNIT_PATH" <<EOF
[Unit]
Description=Mark-L virtual keyboard and mouse input
After=default.target

[Service]
ExecStart=$YDOTOOLD --socket-path=%t/jarvis-ydotool.sock --socket-perm=0600
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now "$UNIT_NAME"
for _ in {1..30}; do
    if [[ -S "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/jarvis-ydotool.sock" ]]; then
        printf '%s\n' "Wayland input is ready. Restart Mark-L to use the virtual input service."
        exit 0
    fi
    sleep 0.2
done

printf '%s\n' "The ydotool service did not create its socket. Check it with: systemctl --user status $UNIT_NAME" >&2
exit 1
