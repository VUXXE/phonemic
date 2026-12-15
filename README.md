<p align="center">
  <img src="assets/icon.svg" width="84" height="84" alt="">
</p>
<h1 align="center">Phonemic</h1>
<p align="center">
  Use your Android phone as a Linux microphone over Wi-Fi or USB.<br>
  Leave USB debugging off, even when you use a cable.
</p>
<p align="center">
  <strong><a href="https://github.com/VUXXE/phonemic/releases/latest/download/Phonemic.apk">Android APK</a></strong>
  &nbsp; · &nbsp;
  <strong><a href="https://github.com/VUXXE/phonemic/releases/latest/download/phonemic-linux.tar.gz">Linux receiver</a></strong>
  &nbsp; · &nbsp;
  <a href="https://github.com/VUXXE/phonemic/releases/latest">Release notes and checksums</a>
</p>

Phonemic adds **Phone Microphone** to the input list in apps such as Google Meet, Discord and OBS. The Android app captures 48 kHz, 16-bit mono audio and streams it to PipeWire. You can lock your phone during a call and stop the microphone from its notification.

| Connection | Start on | What you need |
| --- | --- | --- |
| **Wi-Fi** | Phone | Both devices on the same local network. The PC can use Ethernet. |
| **USB** | PC | A data cable and a supported Android Open Accessory device. No tethering required. |

## Install

### 1. Android 9 or newer

Download [Phonemic.apk](https://github.com/VUXXE/phonemic/releases/latest/download/Phonemic.apk) on the phone, open it from Downloads and follow Android's installation prompt. Allow microphone access when you first start streaming. Allow notifications if you want the **Stop** control on the lock screen.

### 2. Linux with PipeWire

The receiver uses GTK 4, libadwaita 1.4+, Python 3.11+, systemd and the PipeWire PulseAudio server. On Arch Linux or CachyOS with PipeWire already set up, install the following packages.

```sh
sudo pacman -S --needed python python-gobject uv gtk4 libadwaita desktop-file-utils \
  libusb openssl libpulse avahi android-udev libmtp
```

Extract the [Linux receiver](https://github.com/VUXXE/phonemic/releases/latest/download/phonemic-linux.tar.gz) into a permanent location. These commands assume the file is in Downloads.

```sh
mkdir -p ~/.local/opt
tar -xzf ~/Downloads/phonemic-linux.tar.gz -C ~/.local/opt
cd ~/.local/opt/phonemic
./install.sh
```

The installer adds **Phonemic** to your applications menu and creates a Python environment inside the folder. Keep the folder in place. If you cloned the repository instead, run `./install.sh` from the project root.

### 3. Add the microphone input

If **Phone Microphone** already appears in your sound settings, skip this step. Otherwise, run these commands from the same folder.

```sh
mkdir -p ~/.config/pipewire/pipewire.conf.d
cp -n pipewire/60-phone-mic.conf ~/.config/pipewire/pipewire.conf.d/
```

Log out and back in to load the [PipeWire configuration](pipewire/60-phone-mic.conf). It gives the phone high input priority, so check your default microphone afterwards.

## Connect

### Wi-Fi

1. On Android, choose **Wi-Fi → Start microphone**. The phone waits up to two minutes.
2. On Linux, open **Phonemic**, choose **Wi-Fi** and click **Connect**. Leave the address empty for automatic discovery or enter the address shown on the phone.
3. On first use, compare the codes on both screens. If they match, click **Codes match** on Linux and tap **Pair this computer** on Android. Disconnect if they differ.
4. When **Mic live** appears, choose **Phone Microphone** in your call app.

The receiver remembers the paired phone and its address. If the address changes, clear the address field and reconnect.

### USB

1. Finish any file transfers, unlock the phone and connect a USB data cable.
2. On Linux, choose **USB → Connect**. If the PC cannot detect the phone, select **File transfer** in Android's USB menu and retry.
3. Allow Android to open Phonemic, then choose **USB → Start microphone** on the phone.
4. Choose **Phone Microphone** in your call app.

USB support currently covers selected Xiaomi, POCO and Google USB identifiers. Phonemic switches the phone into [Android Open Accessory mode](https://source.android.com/docs/core/interaction/accessories/aoa). Unplug and reconnect the cable to return to file transfer.

> **Tested on a POCO X6 5G with CachyOS.** Wi-Fi audio reached the PipeWire input. The phone also completed the USB handshake. Live audio over USB still needs hardware verification.

## During a call

Keep the Linux receiver open. Tap **Stop microphone** on Android to finish or click **Disconnect** on Linux to stop forwarding audio. Stop both sides before changing connection modes.

| Problem | What to check |
| --- | --- |
| No input named Phonemic | Select **Phone Microphone**. **Monitor of Phone Sink** is a separate entry. |
| Missing Phone Microphone or Phone Sink | Check that `pactl list short sources` includes `phone_mic` and `pactl list short sinks` includes `phone_sink`. Revisit step 3 if either is missing. |
| Connected but silent | Check the phone's level meter, microphone permission and the call app's mute button. Stop any older scrcpy mic service. |
| Wi-Fi discovery fails | Enter the phone's Wi-Fi address manually. Automatic discovery requires Avahi and a network that allows mDNS. |
| Certificate changed | Verify the phone's address. After reinstalling or replacing a device, forget the pairing on both sides and compare the new codes. |
| USB access denied | Check the Linux Android and MTP udev rules, then reconnect the unlocked phone. |

## How audio travels

The PC initiates the Wi-Fi connection to the phone on TCP port `46721`. Discovery uses `_phonemic._tcp` over mDNS. Both devices present TLS certificates and remember the peer's SHA-256 fingerprint after pairing. USB sends audio directly over the accessory interface. Phonemic does not save audio files or use a cloud relay.

On Linux, the receiver sends PCM to `phone_sink`. PipeWire exposes the other end of that loopback as `phone_mic`, displayed as **Phone Microphone**.

## Build and test

From a source checkout, install JDK 21, OpenSSL and the Android SDK. The build uses Android platform 35 and build tools 35.0.0. The following commands use the Android CLI.

```sh
android --sdk="$HOME/.cache/phonemic/sdk" sdk install platforms/android-35 build-tools/35.0.0
./android/build.sh
```

Set `SDK` to use another SDK directory. The script creates `build/Phonemic.apk` and signs it with a local key under `${XDG_DATA_HOME:-$HOME/.local/share}/phonemic/signing`. Keep the key and password private. A locally signed build needs the same signing key to update an existing installation.

Run the receiver tests after installation.

```sh
PYTHONPATH=desktop .venv/bin/python -m unittest discover -s tests -v
```
