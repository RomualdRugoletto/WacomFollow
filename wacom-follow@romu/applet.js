const Clutter = imports.gi.Clutter;
const GLib = imports.gi.GLib;
const Gio = imports.gi.Gio;
const Gettext = imports.gettext;
const Applet = imports.ui.applet;
const PopupMenu = imports.ui.popupMenu;
const Settings = imports.ui.settings;
const Main = imports.ui.main;

const UUID = "wacom-follow@romu";
const TABLET_TYPES = [
    Clutter.InputDeviceType.PEN_DEVICE,
    Clutter.InputDeviceType.ERASER_DEVICE,
    Clutter.InputDeviceType.TABLET_DEVICE,
];
// Settings key -> follow.py button ("<device>:<physical button>").
const BUTTONS = {
    "pen-lower": "stylus:2",
    "pen-upper": "stylus:3",
    "pad-1": "pad:1",
    "pad-2": "pad:2",
    "pad-3": "pad:3",
    "pad-4": "pad:4",
};
// Lets csd-wacom finish configuring a freshly plugged tablet before we map its buttons.
const BUTTONS_DELAY_MS = 1500;

Gettext.bindtextdomain(UUID, GLib.get_home_dir() + "/.local/share/locale");

function _(str) {
    return Gettext.dgettext(UUID, str);
}

// The applet stays hidden until a tablet is plugged. While it is, follow.py runs and maps
// the stylus to the monitor under the mouse; it is stopped when the tablet is unplugged.
class WacomFollowApplet extends Applet.IconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this.script = metadata.path + "/follow.py";
        this._proc = null;
        this._monitor = null;     // monitor the stylus is mapped to, as reported by follow.py
        this._plugged = false;
        this._buttonsTimer = 0;

        this.set_applet_icon_symbolic_name("input-tablet");

        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        this.menuManager.addMenu(this.menu);

        this._status = new PopupMenu.PopupMenuItem("", { reactive: false });
        this.menu.addMenuItem(this._status);
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._switch = new PopupMenu.PopupSwitchMenuItem(_("Follow the mouse"), true);
        this._switch.connect("toggled", (item, state) => {
            this.follow = state;
            this._update();
        });
        this.menu.addMenuItem(this._switch);
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        // Opens the settings on their "Buttons" page (second tab of the layout).
        this.menu.addAction(_("Map the buttons…"), () => this.configureApplet(1));

        this.settings = new Settings.AppletSettings(this, metadata.uuid, instanceId);
        this.settings.bind("follow", "follow", () => this._update());
        for (const key in BUTTONS) {
            this.settings.bind(key, key.replace(/-/g, "_"), () => this._queueButtons());
            this.settings.bind(key + "-shortcut", key.replace(/-/g, "_") + "_shortcut",
                () => this._queueButtons());
        }

        this._seat = Clutter.get_default_backend().get_default_seat();
        this._seatIds = [
            this._seat.connect("device-added", () => this._update()),
            this._seat.connect("device-removed", () => this._update()),
        ];
        this._update();
    }

    _tabletPlugged() {
        return this._seat.list_devices().some(d => TABLET_TYPES.includes(d.get_device_type())
            || /stylus/i.test(d.get_device_name() || ""));
    }

    // Single place that reconciles the worker, the visibility and the menu with the state.
    _update() {
        const plugged = this._tabletPlugged();
        if (plugged && !this._plugged)
            this._queueButtons();
        this._plugged = plugged;
        if (plugged && this.follow)
            this._start();
        else
            this._stop(plugged);

        this.actor.visible = plugged;
        this._switch.setToggleState(this.follow);
        let text;
        if (!this.follow)
            text = _("Tablet mapped to all displays");
        else if (this._monitor)
            text = _("Tablet on %s").format(this._monitor);
        else
            text = _("Waiting for the tablet…");
        this._status.label.set_text(text);
        this.set_applet_tooltip(text);
    }

    _start() {
        if (this._proc)
            return;
        this._proc = Gio.Subprocess.new(["python3", this.script], Gio.SubprocessFlags.STDOUT_PIPE);
        const proc = this._proc;
        const stdout = new Gio.DataInputStream({ base_stream: proc.get_stdout_pipe() });
        const readLine = () => stdout.read_line_async(GLib.PRIORITY_DEFAULT, null, (stream, res) => {
            let line;
            try {
                [line] = stream.read_line_finish_utf8(res);
            } catch (e) {
                line = null;
            }
            if (line === null || this._proc !== proc)
                return;     // worker exited or was replaced
            const m = line.match(/^mapped (\S+)/);
            if (m) {
                this._monitor = m[1];
                this._update();
            }
            readLine();
        });
        readLine();
        proc.wait_async(null, () => {
            if (this._proc !== proc)
                return;     // stopped on purpose
            this._proc = null;
            this._monitor = null;
            Main.notify(_("Wacom Follow"), _("The tablet follower stopped unexpectedly."));
            this._update();
        });
    }

    _stop(tabletPlugged) {
        if (!this._proc)
            return;
        const proc = this._proc;
        this._proc = null;
        this._monitor = null;
        proc.force_exit();
        // Following turned off with the tablet still plugged: give it the whole desktop back.
        if (tabletPlugged)
            Gio.Subprocess.new(["python3", this.script, "reset"], Gio.SubprocessFlags.NONE);
    }

    // Debounced: plugging a tablet adds several devices, and settings change key by key.
    _queueButtons() {
        if (this._buttonsTimer)
            GLib.source_remove(this._buttonsTimer);
        this._buttonsTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, BUTTONS_DELAY_MS, () => {
            this._buttonsTimer = 0;
            if (this._plugged)
                this._applyButtons();
            return GLib.SOURCE_REMOVE;
        });
    }

    _applyButtons() {
        const specs = Object.entries(BUTTONS).map(([key, button]) => {
            const prop = key.replace(/-/g, "_");
            const action = this[prop] === "shortcut" ? "keys:" + this[prop + "_shortcut"] : this[prop];
            return `${button}=${action}`;
        });
        Gio.Subprocess.new(["python3", this.script, "buttons", ...specs], Gio.SubprocessFlags.NONE);
    }

    on_applet_clicked() {
        this.menu.toggle();
    }

    on_applet_removed_from_panel() {
        this._seatIds.forEach(id => this._seat.disconnect(id));
        if (this._buttonsTimer)
            GLib.source_remove(this._buttonsTimer);
        this._stop(this._tabletPlugged());
        this.settings.finalize();
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new WacomFollowApplet(metadata, orientation, panelHeight, instanceId);
}
