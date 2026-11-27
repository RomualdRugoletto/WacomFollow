#!/usr/bin/env python3
"""Map the Wacom stylus to whichever monitor the mouse pointer is on.

Usage:
  follow.py         run until killed; prints "mapped <monitor>" on every remap
  follow.py reset   map the stylus back to the whole desktop and restore its full area
  follow.py buttons <device>:<n>=<action>...
                    map buttons, e.g. `stylus:2=undo pad:1=keys:<Primary><Shift>z`
                    (device: stylus or pad, n: physical button, action: see ACTIONS)

The stylus can't leave its mapped monitor, so any monitor change comes from the
mouse: we poll the pointer position (XQueryPointer via ctypes, no dependency)
and call `xsetwacom set <stylus> MapToOutput <monitor>` when it changes.
The tablet area is cropped to the monitor's aspect ratio (no stretched circles)
and everything is re-applied when the tablet is replugged or monitors change.
Started and stopped by the applet when the tablet is plugged / unplugged.
"""
import ctypes
import re
import subprocess
import sys
import time

POLL_S = 0.25
DEVICE_CHECK_S = 2.0
MONITOR_CHECK_S = 10.0
BUTTONS_WAIT_S = 10.0

# Applet action ids -> xsetwacom actions ("keys:<accel>" is handled in action()).
ACTIONS = {
    "left": "button 1",
    "middle": "button 2",
    "right": "button 3",
    "back": "button 8",
    "forward": "button 9",
    "undo": "key ctrl z",
    "redo": "key ctrl shift z",
    "pan": "pan",
    "disabled": "button 0",
}
# X button numbers of the pad keys, left to right (checked on an Intuos PT M; 4 to 7 are
# reserved for scrolling).
PAD_BUTTONS = [3, 1, 8, 9]
GTK_MODIFIERS = {"primary": "ctrl", "control": "ctrl", "ctrl": "ctrl", "shift": "shift",
                 "alt": "alt", "mod1": "alt", "super": "super", "meta": "meta", "hyper": "hyper"}


def run(*args):
    return subprocess.run(args, capture_output=True, text=True).stdout


def monitors():
    """[(name, x, y, w, h)] from `xrandr --listactivemonitors`."""
    out = []
    for m in re.finditer(r"(\d+)/\d+x(\d+)/\d+\+(\d+)\+(\d+)\s+(\S+)$",
                         run("xrandr", "--listactivemonitors"), re.M):
        w, h, x, y, name = m.groups()
        out.append((name, int(x), int(y), int(w), int(h)))
    return out


def devices():
    """{"stylus": xinput id, "pad": id, ...} from `xsetwacom --list devices`."""
    return {t.lower(): i for i, t in re.findall(r"id:\s*(\d+)\s+type:\s*(\S+)",
                                                run("xsetwacom", "--list", "devices"))}


def stylus():
    """(name, xinput id) of the stylus, or None if the tablet is unplugged."""
    m = re.search(r"^(.*?stylus)\s+id:\s*(\d+)", run("xsetwacom", "--list", "devices"), re.M)
    return (m.group(1).strip(), m.group(2)) if m else None


def action(name, default):
    """xsetwacom action for an applet action id; `default` is the button's own number."""
    if name.startswith("keys:"):
        # GTK accelerator from the settings ("<Primary><Shift>z", several joined by "::").
        accel = name[5:].split("::")[0]
        mods = re.findall(r"<(\w+)>", accel)
        key = re.sub(r"<\w+>", "", accel)
        if not key:
            return str(default)
        words = [GTK_MODIFIERS.get(m.lower(), m.lower()) for m in mods]
        return " ".join(["key"] + words + [key.lower() if len(key) == 1 else key])
    return ACTIONS.get(name, str(default))


def buttons(specs):
    """Apply `<device>:<n>=<action>` specs, waiting for the tablet to show up in xsetwacom."""
    deadline = time.monotonic() + BUTTONS_WAIT_S
    while not (devs := devices()) and time.monotonic() < deadline:
        time.sleep(POLL_S)
    for spec in specs:
        target, _, name = spec.partition("=")
        kind, _, n = target.partition(":")
        if kind not in devs:
            continue
        n = PAD_BUTTONS[int(n) - 1] if kind == "pad" else int(n)
        subprocess.run(["xsetwacom", "set", devs[kind], "Button", str(n), action(name, n)])


def apply(dev, mon):
    name, _, _, w, h = mon
    subprocess.run(["xsetwacom", "set", dev, "ResetArea"])
    ax0, ay0, ax1, ay1 = map(int, run("xsetwacom", "get", dev, "Area").split())
    aw, ah = ax1 - ax0, ay1 - ay0
    if aw / ah > w / h:   # tablet wider than screen: crop width
        aw = round(ah * w / h)
    else:                 # tablet taller: crop height (keeps the top part)
        ah = round(aw * h / w)
    subprocess.run(["xsetwacom", "set", dev, "Area", str(ax0), str(ay0), str(ax0 + aw), str(ay0 + ah)])
    subprocess.run(["xsetwacom", "set", dev, "MapToOutput", name])
    print("mapped", name, flush=True)


def reset():
    dev = stylus()
    if dev:
        subprocess.run(["xsetwacom", "set", dev[0], "ResetArea"])
        subprocess.run(["xsetwacom", "set", dev[0], "MapToOutput", "desktop"])


def follow():
    x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7

    dpy = x11.XOpenDisplay(None)
    if not dpy:
        raise SystemExit("cannot open X display")
    root = x11.XDefaultRootWindow(dpy)
    px, py = ctypes.c_int(), ctypes.c_int()
    dummy_w, dummy_i, dummy_u = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_uint()

    mons, dev = monitors(), stylus()
    applied = None              # (device id, monitor name) last applied
    t_dev = t_mon = time.monotonic()

    while True:
        now = time.monotonic()
        # The applet starts us as soon as the tablet shows up: the stylus may need
        # a moment to appear in xsetwacom, so poll fast until it does.
        if now - t_dev > (DEVICE_CHECK_S if dev else POLL_S):
            dev, t_dev = stylus(), now
            if not dev:         # unplugged: re-apply on next plug (ids may be reused)
                applied = None
        if now - t_mon > MONITOR_CHECK_S:
            new = monitors()
            if new != mons:
                mons, applied = new, None
            t_mon = now

        x11.XQueryPointer(dpy, root, ctypes.byref(dummy_w), ctypes.byref(dummy_w),
                          ctypes.byref(px), ctypes.byref(py),
                          ctypes.byref(dummy_i), ctypes.byref(dummy_i), ctypes.byref(dummy_u))
        mon = next((m for m in mons
                    if m[1] <= px.value < m[1] + m[3] and m[2] <= py.value < m[2] + m[4]), None)

        if dev and mon and applied != (dev[1], mon[0]):
            apply(dev[0], mon)
            applied = (dev[1], mon[0])
        time.sleep(POLL_S)


if __name__ == "__main__":
    if sys.argv[1:] == ["reset"]:
        reset()
    elif sys.argv[1:2] == ["buttons"]:
        buttons(sys.argv[2:])
    else:
        follow()
