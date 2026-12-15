"""Receive Phonemic audio from an Android accessory or a paired Wi-Fi peer."""
import hashlib
import ipaddress
import os
from pathlib import Path
import socket
import ssl
import subprocess
import time

import usb.core
import usb.util

PORT = 46721
ACCESSORY = {(0x18D1, 0x2D00), (0x18D1, 0x2D01)}
IDENTITY = ("Phonemic", "Phone Microphone", "Phone audio for Linux", "1")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "phonemic"


def stream_player():
    sinks = subprocess.check_output(["pactl", "list", "short", "sinks"], text=True)
    if "phone_sink" not in {line.split()[1] for line in sinks.splitlines()}:
        raise RuntimeError("Phone Sink is missing. Check the PipeWire loopback configuration.")
    return subprocess.Popen(
        ["pacat", "--playback", "--raw", "--device=phone_sink", "--client-name=Phonemic",
         "--rate=48000", "--channels=1", "--format=s16le", "--latency-msec=35",
         "--process-time-msec=10", "--property=node.dont-reconnect=true"],
        stdin=subprocess.PIPE, bufsize=0,
    )


def play(frames, status):
    player = None
    try:
        for frame in frames:
            if player is None:
                player = stream_player()
                status("Mic live", "Choose Phone Microphone in your call app.")
            player.stdin.write(frame)
    finally:
        if player is not None:
            player.stdin.close()
            try:
                player.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                player.kill()
                player.wait()
        frames.close()


def phone_device():
    # Only negotiate with a single known Android device. Never detach drivers
    # from arbitrary USB peripherals or use the optional ADB interface.
    candidates = []
    for device in usb.core.find(find_all=True):
        ids = device.idVendor, device.idProduct
        if ids in ACCESSORY:
            candidates.append(device)
        elif (device.idVendor == 0x2717 and device.idProduct in (0xFF08, 0xFF10, 0xFF18, 0xFF40, 0xFF48)
              or device.idVendor == 0x18D1 and 0x4EE1 <= device.idProduct <= 0x4EE9):
            candidates.append(device)
    if len(candidates) > 1:
        raise RuntimeError("Connect just one Android phone and try again.")
    return candidates[0] if candidates else None


def negotiate(device, switch):
    try:
        version = int.from_bytes(device.ctrl_transfer(0xC0, 51, 0, 0, 2, timeout=1000), "little")
        if version < 1:
            raise RuntimeError("The phone did not report USB accessory support.")
        if switch:
            for index, value in enumerate(IDENTITY):
                device.ctrl_transfer(0x40, 52, 0, index, value.encode() + b"\0", timeout=1000)
            device.ctrl_transfer(0x40, 53, 0, 0, b"", timeout=1000)
        return version
    finally:
        usb.util.dispose_resources(device)


def usb_frames(stop, status):
    device = phone_device()
    if device is None:
        raise RuntimeError("Unlock your phone, connect a data cable and select File transfer, then try again.")
    if (device.idVendor, device.idProduct) not in ACCESSORY:
        status("Connecting USB", "Allow Phonemic to open on your phone.")
        negotiate(device, True)
        for _ in range(50):
            if stop.wait(0.2):
                return
            device = phone_device()
            if device and (device.idVendor, device.idProduct) in ACCESSORY:
                break
        else:
            raise RuntimeError("The phone did not enter accessory mode. Reconnect the cable and retry.")
    try:
        interface = device.get_active_configuration()[(0, 0)]
        endpoint = next((ep for ep in interface if usb.util.endpoint_direction(ep.bEndpointAddress)
                         == usb.util.ENDPOINT_IN and usb.util.endpoint_type(ep.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK), None)
        if endpoint is None or interface.bInterfaceClass != 255 or interface.bInterfaceSubClass != 255:
            raise RuntimeError("No Android accessory audio connection. Reconnect your phone.")
        status("Waiting for phone", "Open Phonemic on your phone, choose USB and tap Start microphone.")
        live = False
        deadline = time.monotonic() + 90
        while not stop.is_set():
            try:
                frame = endpoint.read(16384, timeout=300).tobytes()
            except usb.core.USBTimeoutError:
                if time.monotonic() > deadline:
                    raise RuntimeError("No USB audio. Tap Connect and start the phone mic again.") from None
                continue
            if frame == b"PMICHELO":
                status("USB connected", "Tap Start microphone on the phone.")
                live = False
                deadline = time.monotonic() + 90
                continue
            if frame == b"PMIC0001":
                live = True
                deadline = time.monotonic() + 3
                continue
            if not live:
                continue
            if frame:
                deadline = time.monotonic() + 2
                yield frame
    finally:
        usb.util.dispose_resources(device)


def discover(stop):
    proc = subprocess.Popen(["avahi-browse", "-rpt", "_phonemic._tcp"], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True)
    try:
        for _ in range(20):
            if stop.wait(0.15):
                return ""
            if proc.poll() is not None:
                break
    finally:
        if proc.poll() is None:
            proc.terminate()
        lines = proc.communicate()[0].splitlines()
    hosts = set()
    for line in lines:
        fields = line.split(";")
        if len(fields) >= 9 and fields[0] == "=" and fields[2] == "IPv4" and fields[8] == str(PORT):
            hosts.add(fields[7])
    if len(hosts) != 1:
        raise RuntimeError("Enter the Wi-Fi address shown on your phone and click Connect.")
    return hosts.pop()


def identity():
    CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
    key, cert = CONFIG / "pc.key", CONFIG / "pc.crt"
    if not (key.exists() and cert.exists()):
        subprocess.run(["openssl", "req", "-new", "-x509", "-nodes", "-newkey", "ec",
                        "-pkeyopt", "ec_paramgen_curve:P-256", "-days", "3650", "-subj", "/CN=Phonemic",
                        "-keyout", key, "-out", cert], check=True, stderr=subprocess.DEVNULL)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # Private certificates use interactive fingerprint comparison on first
    # connection and exact pinning afterwards, before accepting audio.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.load_cert_chain(cert, key)
    return context, ssl.PEM_cert_to_DER_cert(cert.read_text())


def wifi_frames(host, stop, status, confirm):
    if not host:
        status("Finding phone", "Looking for Phonemic on your local network…")
        host = discover(stop)
    if stop.is_set():
        return
    address = ipaddress.IPv4Address(host)
    if not address.is_private or address.is_multicast or address.is_unspecified:
        raise ValueError("Enter the local Wi-Fi address shown on the phone.")
    context, local = identity()
    pinfile = CONFIG / "phone.sha256"
    saved = pinfile.read_text().strip() if pinfile.exists() else None
    status("Connecting", f"Contacting {address}…")
    with socket.create_connection((str(address), PORT), timeout=4) as raw, \
            context.wrap_socket(raw, server_hostname=None) as peer:
        remote = peer.getpeercert(binary_form=True)
        pin = hashlib.sha256(remote).hexdigest()
        if saved and pin != saved:
            raise RuntimeError("Different phone certificate. Check the address or forget the old phone.")
        peer.sendall(b"\x03" if saved else b"\x01")
        digits = hashlib.sha256(remote + local).hexdigest()[:12].upper()
        code = " ".join(digits[i:i+4] for i in range(0, 12, 4))
        if not saved and not confirm(code):
            return
        status(code, "If prompted, approve this matching code on your phone.")
        peer.sendall(b"\x02")
        peer.settimeout(0.3)
        deadline = time.monotonic() + 65
        while not stop.is_set():
            try:
                ack = peer.recv(1)
                break
            except TimeoutError:
                if time.monotonic() > deadline:
                    raise RuntimeError("Pairing timed out. Reconnect and compare codes again.") from None
        else:
            return
        if ack != b"\x01":
            raise RuntimeError("The phone declined the connection. Check the pairing on both devices.")
        pinfile.write_text(pin)
        (CONFIG / "address").write_text(str(address))
        deadline = time.monotonic() + 3
        while not stop.is_set():
            try:
                frame = peer.recv(3840)
            except TimeoutError:
                if time.monotonic() > deadline:
                    raise RuntimeError("The phone stopped sending audio.") from None
                continue
            if not frame:
                return
            deadline = time.monotonic() + 3
            yield frame
