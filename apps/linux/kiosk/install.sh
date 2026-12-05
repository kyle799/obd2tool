#!/bin/sh
# Install or remove the obd2tool kiosk boot (ADR-0051, docs/app.md). Run on the laptop, from the repo:
#   sudo apps/linux/kiosk/install.sh            # install, or update after `make app-linux`
#   sudo apps/linux/kiosk/install.sh --remove   # take it all out again
# It adds a boot menu entry "obd2tool kiosk (KERNEL)" next to each kernel's normal one; the normal entry
# stays the default. Needs: Fedora (BLS entries, grubby), docker, cage (`dnf install cage`), the app built.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
BUNDLE="$REPO/apps/obd2tool_app/build/linux/x64/release/bundle"
USER_NAME="${SUDO_USER:-}"
ENTRIES=/boot/loader/entries

[ "$(id -u)" = 0 ] || { echo "Run with sudo." >&2; exit 1; }

if [ "${1:-}" = "--remove" ]; then
  systemctl disable --now obd2tool-kiosk.service obd2tool-serve.service 2>/dev/null || true
  rm -f /etc/systemd/system/obd2tool-kiosk.target /etc/systemd/system/obd2tool-kiosk.service \
        /etc/systemd/system/obd2tool-serve.service /etc/pam.d/obd2tool-kiosk \
        /etc/kernel/install.d/95-obd2tool-kiosk.install /usr/local/libexec/obd2tool-kiosk-entry
  rm -f "$ENTRIES"/*-obd2tool-kiosk.conf
  rm -rf /opt/obd2tool-app
  systemctl daemon-reload
  echo "Removed. /etc/obd2tool/kiosk.env is left in place."
  exit 0
fi

if [ -z "$USER_NAME" ] || [ "$USER_NAME" = root ]; then echo "Run with sudo from your own account." >&2; exit 1
fi
[ -x "$BUNDLE/obd2tool_app" ] || { echo "No app build at $BUNDLE: run \`make app-linux\` first (or copy the bundle there)." >&2; exit 1; }
command -v cage >/dev/null || { echo "cage is not installed: sudo dnf install cage" >&2; exit 1; }
command -v docker >/dev/null || { echo "docker is not installed." >&2; exit 1; }

# The app
rm -rf /opt/obd2tool-app
cp -r "$BUNDLE" /opt/obd2tool-app
chmod -R a+rX /opt/obd2tool-app
restorecon -R /opt/obd2tool-app 2>/dev/null || true

# Services and the target
install -m 644 "$HERE/obd2tool-kiosk.target" /etc/systemd/system/obd2tool-kiosk.target
for unit in obd2tool-serve obd2tool-kiosk; do
  sed -e "s|@USER@|$USER_NAME|g" -e "s|@REPO@|$REPO|g" "$HERE/$unit.service.in" > "/etc/systemd/system/$unit.service"
  chmod 644 "/etc/systemd/system/$unit.service"
done
install -m 644 "$HERE/pam-obd2tool-kiosk" /etc/pam.d/obd2tool-kiosk
mkdir -p /etc/obd2tool
[ -f /etc/obd2tool/kiosk.env ] || printf '%s\n' "# Battle Station's address for the app's button (leave empty for no button)" \
  "#OBD2TOOL_BS_URL=https://..." > /etc/obd2tool/kiosk.env
systemctl daemon-reload

# Boot entries: one per installed kernel now, and the plugin for kernels installed later
mkdir -p /usr/local/libexec /etc/kernel/install.d
install -m 755 "$HERE/kiosk-entry" /usr/local/libexec/obd2tool-kiosk-entry
install -m 755 "$HERE/kernel-install-95-obd2tool-kiosk.install" /etc/kernel/install.d/95-obd2tool-kiosk.install
if ! grub2-editenv list 2>/dev/null | grep -q '^saved_entry=.'; then
  for normal in "$ENTRIES"/*-"$(uname -r)".conf; do
    grub2-set-default "$(basename "$normal" .conf)"    # keep the normal entry the default
    break
  done
fi
for k in /lib/modules/*/vmlinuz; do
  /usr/local/libexec/obd2tool-kiosk-entry add "$(basename "$(dirname "$k")")"
done
grub2-editenv - unset menu_auto_hide 2>/dev/null || true   # show the boot menu so the entry can be picked

echo
echo "Installed. Reboot and pick \"obd2tool kiosk\" in the boot menu."
echo "Without rebooting: sudo systemctl isolate obd2tool-kiosk.target   (back: sudo systemctl isolate graphical.target)"
