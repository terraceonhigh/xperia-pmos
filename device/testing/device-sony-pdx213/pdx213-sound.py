#!/usr/bin/env python3
"""Choose a built-in speaker layout through Nura's PulseAudio UCM profiles."""

import json
import subprocess


CARD = "alsa_card.platform-sound"
MODES = (
    ("Speaker", "Bottom speaker", "Mono, earpiece off"),
    ("Speaker2", "Stereo", "Left at the earpiece, right at the bottom"),
    ("Speaker3", "Reversed stereo", "Right at the earpiece, left at the bottom"),
    ("Speaker4", "Dual mono", "Both speakers play the same mix"),
)


def pactl(*args):
    return subprocess.check_output(["pactl", *args], text=True, timeout=4).strip()


def layouts(card):
    """Use only the profiles advertised by this card. Preserve the active mic."""
    active = card["active_profile"]
    mic = "Mic2" if "Mic2" in active else "Mic1"
    for name, title, description in MODES:
        profile = f"HiFi ({mic}, {name})"
        if profile in card["profiles"] and card["profiles"][profile].get("available") != "no":
            yield profile, title, description


def speaker_profiles(card, sink):
    """Resolve each button against the current mic and active media output."""
    modes = {title: profile for profile, title, _ in layouts(card)}
    if len(modes) < 2:
        raise RuntimeError("This device needs the AW882xx build and two playback paths.")
    for name, title, _ in MODES:
        if (sink == f"alsa_output.platform-sound.HiFi__{name}__sink"
                and modes.get(title) == card["active_profile"]):
            return modes
    raise RuntimeError("Select the phone loudspeaker in Sound settings first.")


def main():
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gtk

    def activate(app):
        if app.get_active_window():
            app.get_active_window().present()
            return

        window = Adw.ApplicationWindow(application=app, title="Enhanced Sound")
        window.set_default_size(360, 540)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Built-in speakers",
            description="Start at low volume and keep the phone away from your ear. "
                        "Use the bottom speaker for normal playback.",
        )
        page.add(group)
        view.set_content(page)
        window.set_content(view)
        rows = {}

        def refresh():
            cards = json.loads(pactl("--format=json", "list", "cards"))
            card = next((item for item in cards if item["name"] == CARD), None)
            if not card:
                raise RuntimeError("The Xperia audio card is unavailable.")
            modes = speaker_profiles(card, pactl("get-default-sink"))
            for title, (row, mark) in rows.items():
                row.set_visible(title in modes)
                mark.set_visible(modes.get(title) == card["active_profile"])
            return modes

        def select(row, title):
            try:
                # The headset and microphone may have changed since activation.
                profile = refresh().get(title)
                if profile:
                    pactl("set-card-profile", CARD, profile)
                    refresh()
            except (subprocess.SubprocessError, OSError, ValueError, RuntimeError) as error:
                show_error(error)

        def show_error(error):
            message = str(error) if isinstance(error, RuntimeError) else "Could not switch audio."
            group.set_description(message + " Reopen Enhanced Sound to retry.")
            group.set_sensitive(False)

        for _, title, subtitle in MODES:
            row = Adw.ActionRow(title=title, subtitle=subtitle, activatable=True)
            mark = Gtk.Image.new_from_icon_name("object-select-symbolic")
            row.add_suffix(mark)
            row.connect("activated", select, title)
            rows[title] = row, mark
            group.add(row)

        try:
            refresh()
        except (subprocess.SubprocessError, OSError, ValueError, RuntimeError) as error:
            show_error(error)
        window.present()

    app = Adw.Application(application_id="local.pdx213.EnhancedSound")
    app.connect("activate", activate)
    return app.run(None)


if __name__ == "__main__":
    raise SystemExit(main())
