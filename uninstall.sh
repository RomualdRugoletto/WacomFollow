#!/usr/bin/env bash
# Removes the applet and its translations. --purge also deletes the applet settings.
set -euo pipefail

UUID="wacom-follow@romu"
APPLETS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/cinnamon/applets"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}"

rm -rf "${APPLETS_DIR:?}/$UUID"
rm -f "$HOME"/.local/share/locale/*/LC_MESSAGES/"$UUID".mo
[[ "${1:-}" == "--purge" ]] && rm -rf "$CONFIG_DIR/cinnamon/spices/$UUID"
echo "Wacom Follow uninstalled (remove it from the panel if it is still shown)."
