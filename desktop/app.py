#!/usr/bin/env python3
import subprocess
import threading
import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, GLib, Gtk
from receiver import CONFIG, play, usb_frames, wifi_frames


class ReceiverWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Phonemic", default_width=405, resizable=False)
        self.stop = None
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=28,
                      margin_end=28, margin_top=8, margin_bottom=28)
        view.set_content(box)
        self.set_content(view)
        self.buttons = Gtk.Box(homogeneous=True)
        self.buttons.add_css_class("linked")
        self.usb = Gtk.ToggleButton(label="USB", active=True)
        self.wifi = Gtk.ToggleButton(label="Wi-Fi", group=self.usb)
        self.buttons.append(self.usb)
        self.buttons.append(self.wifi)
        box.append(self.buttons)
        self.address = Gtk.Entry(placeholder_text="Phone IP address or leave blank to find it",
                                 tooltip_text="Enter the Wi-Fi address shown in Phonemic on the phone.")
        if (CONFIG / "address").exists():
            self.address.set_text((CONFIG / "address").read_text().strip())
        self.address.connect("activate", lambda *_: self.toggle())
        box.append(self.address)
        self.icon = Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic")
        self.icon.set_pixel_size(48)
        self.icon.set_margin_top(16)
        box.append(self.icon)
        self.headline = Gtk.Label()
        self.headline.add_css_class("title-1")
        box.append(self.headline)
        self.detail = Gtk.Label(wrap=True, max_width_chars=38, lines=4,
                                justify=Gtk.Justification.CENTER, height_request=62)
        self.detail.add_css_class("dim-label")
        box.append(self.detail)
        self.pair = Gtk.Button(label="Codes match", visible=False)
        self.pair.add_css_class("suggested-action")
        self.pair.connect("clicked", self.approve)
        box.append(self.pair)
        self.action = Gtk.Button(label="Connect")
        self.action.add_css_class("pill")
        self.action.connect("clicked", self.toggle)
        box.append(self.action)
        self.forget = Gtk.Button(label="Forget paired phone")
        self.forget.add_css_class("flat")
        self.forget.connect("clicked", self.clear)
        box.append(self.forget)
        self.wifi.connect("toggled", self.idle)
        self.connect("close-request", self.closing)
        if (CONFIG / "last-wifi").exists():
            self.wifi.set_active(True)
        self.idle()

    def clear(self, *_):
        for filename in ("address", "phone.sha256"):
            (CONFIG / filename).unlink(missing_ok=True)
        self.address.set_text("")
        self.idle()

    def display(self, title, text):
        self.headline.set_text(title)
        self.detail.set_text(text)
        self.icon.set_from_icon_name("audio-input-microphone-symbolic" if title == "Mic live"
                                     else "audio-input-microphone-muted-symbolic")

    def idle(self, *_):
        wifi = self.wifi.get_active()
        self.stop = None
        self.address.set_visible(wifi)
        self.address.set_sensitive(True)
        self.buttons.set_sensitive(True)
        self.action.set_sensitive(True)
        self.action.set_label("Connect")
        self.action.remove_css_class("destructive-action")
        self.action.add_css_class("suggested-action")
        self.pair.set_visible(False)
        self.forget.set_visible(wifi and (CONFIG / "phone.sha256").exists())
        self.display("Mic off", "Start Wi-Fi in Phonemic on your phone, then connect here."
                     if wifi else "Plug in your phone and unlock it. Finish any file transfers before connecting.")

    def closing(self, *_):
        if self.stop:
            self.stop.set()
        return False

    def approve(self, *_):
        self.pair.set_visible(False)
        self.accepted.set()

    def toggle(self, *_):
        if self.stop:
            self.stop.set()
            self.action.set_sensitive(False)
            self.pair.set_visible(False)
            return
        if subprocess.run(["systemctl", "--user", "is-active", "--quiet", "phone-mic.service"]).returncode == 0:
            self.display("Other mic active", "Turn off the old Phone Microphone launcher first. This prevents two apps using the phone at once.")
            return
        self.stop = threading.Event()
        self.accepted = threading.Event()
        self.buttons.set_sensitive(False)
        self.address.set_sensitive(False)
        self.forget.set_visible(False)
        self.action.remove_css_class("suggested-action")
        self.action.add_css_class("destructive-action")
        self.action.set_label("Disconnect")
        self.display("Connecting", "Checking the connection…")
        host = self.address.get_text().strip() if self.wifi.get_active() else None
        threading.Thread(target=self.receive, args=(host, self.stop), daemon=True).start()

    def receive(self, host, stop):
        def status(title, text):
            GLib.idle_add(self.display, title, text)

        def check(code):
            status(code, "Compare both screens. If they match, confirm here and tap Pair this computer on your phone.")
            GLib.idle_add(self.pair.set_visible, True)
            for _ in range(300):
                if stop.is_set():
                    return False
                if self.accepted.wait(0.2):
                    return True
            raise RuntimeError("Pairing timed out. Start again on both devices.")

        problem = None
        try:
            CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
            last = CONFIG / "last-wifi"
            if host is None:
                last.unlink(missing_ok=True)
                frames = usb_frames(stop, status)
            else:
                last.touch()
                frames = wifi_frames(host, stop, status, check)
            play(frames, status)
        except BrokenPipeError:
            problem = "Audio stream closed. Check Phone Sink and reconnect."
        except (ConnectionError, TimeoutError):
            problem = "Start Wi-Fi on your phone and check its IP address." if host is not None else "USB disconnected."
        except Exception as exc:
            problem = str(exc)
        GLib.idle_add(self.idle)
        if problem and not stop.is_set():
            status("Check connection", problem)


def activate(app):
    window = app.get_active_window() or ReceiverWindow(app)
    window.present()


if __name__ == "__main__":
    app = Adw.Application(application_id="io.phonemic.Receiver")
    app.connect("activate", activate)
    app.run()
