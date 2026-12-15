from array import array
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import receiver


class UsbTests(unittest.TestCase):
    @patch("receiver.usb.util.dispose_resources")
    def test_switch_includes_terminated_identity_and_version(self, dispose):
        device = MagicMock()
        device.ctrl_transfer.return_value = b"\x02\x00"
        self.assertEqual(receiver.negotiate(device, True), 2)
        calls = [call.args for call in device.ctrl_transfer.call_args_list]
        self.assertEqual([c[1] for c in calls], [51, 52, 52, 52, 52, 53])
        self.assertEqual([c[3] for c in calls[1:-1]], [0, 1, 2, 3])
        self.assertEqual(calls[2][4], b"Phone Microphone\x00")
        self.assertEqual(calls[4][4], b"1\x00")
        dispose.assert_called_once_with(device)

    @patch("receiver.usb.core.find")
    def test_multiple_devices(self, find):
        phone = SimpleNamespace(idVendor=0x2717, idProduct=0xFF40)
        find.return_value = [phone, phone]
        with self.assertRaisesRegex(RuntimeError, "just one"):
            receiver.phone_device()

    @patch("receiver.usb.util.dispose_resources")
    @patch("receiver.phone_device")
    def test_hello_does_not_start_audio(self, get, dispose):
        device = get.return_value
        device.idVendor, device.idProduct = 0x18D1, 0x2D00
        interface = device.get_active_configuration.return_value.__getitem__.return_value
        interface.bInterfaceClass = interface.bInterfaceSubClass = 255
        ep = MagicMock(bEndpointAddress=129, bmAttributes=2)
        interface.__iter__.return_value = [ep]
        pcm = b"\x00\x11" * 480
        ep.read.side_effect = [array("B", frame) for frame in (b"unrelated", b"PMICHELO", b"PMIC0001", pcm)]
        events = []
        frames = receiver.usb_frames(Event(), lambda title, _: events.append(title))
        self.assertEqual(next(frames), pcm)
        self.assertEqual(events, ["Waiting for phone", "USB connected"])
        frames.close()
        dispose.assert_called_once_with(device)

    @patch("receiver.subprocess.Popen")
    @patch("receiver.subprocess.check_output", return_value="1\tspeakers\tPipeWire")
    def test_never_falls_back_to_speakers(self, _, popen):
        with self.assertRaisesRegex(RuntimeError, "Phone Sink"):
            receiver.stream_player()
        popen.assert_not_called()


class PairingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name)
        self.enterContext(patch.object(receiver, "CONFIG", self.config))
        self.enterContext(patch("receiver.socket.create_connection"))
        context = MagicMock()
        self.enterContext(patch.object(receiver, "identity", return_value=(context, b"desktop")))
        self.peer = context.wrap_socket.return_value.__enter__.return_value
        self.peer.getpeercert.return_value = b"android"
        self.confirm = MagicMock(return_value=True)

    def receive(self):
        return list(receiver.wifi_frames("192.168.1.20", Event(), MagicMock(), self.confirm))

    def test_confirm_and_reconnect(self):
        self.peer.recv.side_effect = [b"\x01", b"audio", b"", b"\x01", b"more", b""]
        self.assertEqual(self.receive(), [b"audio"])
        self.assertEqual(self.receive(), [b"more"])
        expected = hashlib.sha256(b"androiddesktop").hexdigest().upper()
        self.confirm.assert_called_once_with(f"{expected[:4]} {expected[4:8]} {expected[8:12]}")

    def test_reject_mismatch(self):
        (self.config / "phone.sha256").write_text("old fingerprint")
        with self.assertRaisesRegex(RuntimeError, "Different phone"):
            self.receive()
        self.peer.sendall.assert_not_called()
        self.peer.recv.assert_not_called()

    def test_no_audio_before_confirmation(self):
        self.confirm.return_value = False
        self.assertEqual(self.receive(), [])
        self.peer.recv.assert_not_called()
        self.assertFalse((self.config / "phone.sha256").exists())

    def test_no_pin_on_rejection(self):
        self.peer.recv.return_value = b""
        with self.assertRaisesRegex(RuntimeError, "declined"):
            self.receive()
        self.assertFalse((self.config / "phone.sha256").exists())


if __name__ == "__main__":
    unittest.main()
