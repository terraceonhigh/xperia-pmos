#!/usr/bin/env python3
"""Configure the Xperia action key through Phosh's GNOME shortcut service."""

import sys

import gi

from gi.repository import Gio, GLib


MEDIA_KEYS = "org.gnome.settings-daemon.plugins.media-keys"
SHORTCUTS = "custom-keybindings"
PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/pdx213/"
CAMERA = "org.gnome.Snapshot.desktop"


def launch_command(desktop_id):
    return "gtk-launch -- " + GLib.shell_quote(desktop_id)


class SideButton:
    def __init__(self):
        self.settings = Gio.Settings.new(MEDIA_KEYS)
        self.shortcut = Gio.Settings.new_with_path(MEDIA_KEYS + ".custom-keybinding", PATH)

    def command(self):
        if PATH in self.settings.get_strv(SHORTCUTS):
            return self.shortcut.get_string("command")
        return ""

    def apply_default(self):
        # An empty user value means the user picked Unassigned. Do not
        # replace that choice or any shortcuts already configured in Phosh.
        if self.settings.get_user_value(SHORTCUTS) is not None:
            return
        if not self.settings.get_strv(SHORTCUTS) and Gio.DesktopAppInfo.new(CAMERA):
            self.assign(launch_command(CAMERA))

    def assign(self, command):
        # Read on each edit so shortcuts created in Settings are preserved.
        paths = self.settings.get_strv(SHORTCUTS)
        if command:
            self.shortcut.delay()
            self.shortcut.set_string("name", "Xperia side button")
            self.shortcut.set_string("binding", "XF86Launch1")
            self.shortcut.set_boolean("enable-in-lockscreen", False)
            self.shortcut.set_string("command", command)
            self.shortcut.apply()
            if PATH not in paths:
                self.settings.set_strv(SHORTCUTS, paths + [PATH])
        elif PATH in paths:
            self.settings.set_strv(SHORTCUTS, [path for path in paths if path != PATH])
            self.shortcut.delay()
            for key in ("name", "binding", "enable-in-lockscreen", "command"):
                self.shortcut.reset(key)
            self.shortcut.apply()
        Gio.Settings.sync()


def choices():
    yield "Unassigned", "", Gio.ThemedIcon.new("action-unavailable-symbolic")
    apps = sorted(Gio.AppInfo.get_all(), key=lambda app: app.get_display_name().casefold())
    for app in apps:
        desktop_id = app.get_id()
        if not desktop_id or desktop_id == "pdx213-button.desktop" or not app.should_show():
            continue
        # Let the desktop launcher resolve the app, including Flatpak exports.
        command = launch_command(desktop_id)
        yield app.get_display_name(), command, app.get_icon()


def main():
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gtk

    def activate(app):
        if app.get_active_window():
            app.get_active_window().present()
            return

        button = SideButton()
        current = button.command()
        window = Adw.ApplicationWindow(application=app, title="Side Button")
        window.set_default_size(360, 640)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Open an app",
            description="Press the lower right button while the phone is unlocked. "
                        "Your selection is saved immediately.",
        )
        page.add(group)
        view.set_content(page)
        window.set_content(view)

        def selected(check, command):
            if check.get_active():
                button.assign(command)

        first = None
        for name, command, icon in choices():
            row = Adw.ActionRow(title=name, use_markup=False)
            if icon:
                row.add_prefix(Gtk.Image.new_from_gicon(icon))
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if first is None:
                first = check
            else:
                check.set_group(first)
            check.set_active(command == current)
            check.connect("toggled", selected, command)
            row.add_suffix(check)
            row.set_activatable_widget(check)
            group.add(row)
        window.present()

    application = Adw.Application(application_id="local.pdx213.SideButton")
    application.connect("activate", activate)
    return application.run(None)


if __name__ == "__main__":
    if sys.argv[1:] == ["--apply-default"]:
        SideButton().apply_default()
    else:
        raise SystemExit(main())
