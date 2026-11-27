# Wacom Follow

Cinnamon applet for Wacom tablets on Linux Mint: the stylus is mapped to **one monitor at a
time, the one the mouse is on**. Move the mouse to another monitor and the tablet follows.

The applet only appears in the panel while a tablet is plugged; its background worker
runs only during that time as well.

| Action | Effect |
|---|---|
| Click on the panel icon | Shows the current monitor and the **Follow the mouse** switch |
| **Follow the mouse** off | Stops the worker and maps the tablet back to all displays |

## Installation

```bash
./install.sh      # symlinks the applet into ~/.local/share/cinnamon/applets, compiles translations
./uninstall.sh    # --purge also deletes the applet settings
```

Then add the applet to a panel: *System Settings → Applets → Wacom Follow*.

Requirements: Cinnamon on X11, `xsetwacom` (package `xserver-xorg-input-wacom`), `xrandr`,
Python 3, and `msgfmt` (gettext) to compile translations.

## How it works

- `applet.js` listens to Clutter's input-device signals: when a pen/tablet device appears
  it shows the icon and starts `follow.py`; when it disappears it hides the icon and kills it.
- `follow.py` polls the pointer position 4 times a second (`XQueryPointer` through ctypes,
  no dependency) and, when the pointer enters another monitor, runs
  `xsetwacom set <stylus> MapToOutput <monitor>`. The stylus can't leave its mapped
  monitor, so a monitor change always comes from the mouse.
- The tablet area is cropped to the monitor's aspect ratio (e.g. 16:10 tablet on a 16:9
  monitor loses a strip at the bottom) so circles aren't stretched.
- Monitor layout changes are picked up within 10 s; `follow.py reset` restores the full
  area and the whole-desktop mapping.
