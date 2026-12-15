package io.phonemic;

import android.app.*;
import android.content.*;
import android.hardware.usb.*;
import android.media.*;
import android.net.*;
import android.net.nsd.*;
import android.os.*;
import java.io.*;
import java.net.*;
import java.util.concurrent.*;
import javax.net.ssl.*;

public final class MicService extends Service {
    static volatile boolean active;
    static volatile String state = "", detail = "", failure;
    static volatile float peak;
    static volatile Pairing pending;
    static final class Pairing {
        final CountDownLatch accepted = new CountDownLatch(1);
        final String code;
        Pairing(String hash) {
            code = hash.substring(0,4) + " " + hash.substring(4,8) + " " + hash.substring(8,12);
        }
    }

    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean closed;
    private volatile long lastFrame;
    private volatile Closeable output;
    private volatile ServerSocket server;
    private volatile AudioRecord mic;
    private PowerManager.WakeLock wake;
    private Thread worker;
    private NsdManager.RegistrationListener discovery;

    static UsbAccessory accessory(UsbManager manager) {
        UsbAccessory[] list = manager.getAccessoryList();
        if (list != null) for (UsbAccessory device : list)
            if ("Phonemic".equals(device.getManufacturer()) && "Phone Microphone".equals(device.getModel()))
                return device;
        return null;
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    private Notification notification(String title) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, MicService.class)
                .setAction("stop"), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, "mic").setSmallIcon(R.drawable.mic)
                .setContentTitle(title).setContentText("Phonemic").setContentIntent(open)
                .setOngoing(true).setOnlyAlertOnce(true)
                .addAction(new Notification.Action.Builder(null, "Stop", stop).build()).build();
    }

    private void status(String title, String text) {
        if (closed) return;
        detail = text;
        state = title;
        main.post(() -> {
            if (!closed) getSystemService(NotificationManager.class).notify(1, notification(title));
        });
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        if (intent == null || "stop".equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (worker != null) return START_NOT_STICKY;
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("mic", "Microphone", NotificationManager.IMPORTANCE_LOW));
        state = "Connecting…";
        detail = "";
        startForeground(1, notification(state));
        active = true;
        wake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Phonemic:stream");
        wake.acquire();
        worker = new Thread(() -> {
            try {
                if (intent.getBooleanExtra("usb", true)) usb();
                else wifi();
            } catch (Exception e) {
                if (!closed) {
                    android.util.Log.e("Phonemic", "Stream ended", e);
                    if (lastFrame != 0) failure = "Disconnected. Reconnect from the PC to use the mic again.";
                    else if (e instanceof SocketTimeoutException) failure = "No PC connected. Start again when ready.";
                    else failure = e.getMessage() == null ? "Connection closed. Please reconnect." : e.getMessage();
                }
            } finally {
                close(output);
                close(server);
                if (!closed) stopSelf();
            }
        }, "Phonemic");
        worker.start();
        main.postDelayed(new Runnable() {
            @Override public void run() {
                long last = lastFrame;
                if (last != 0 && SystemClock.elapsedRealtime() - last > 3000) {
                    failure = "The PC stopped receiving audio. Reconnect and start again.";
                    stopSelf();
                } else if (!closed) main.postDelayed(this, 500);
            }
        }, 500);
        return START_NOT_STICKY;
    }

    private void usb() throws Exception {
        UsbManager manager = getSystemService(UsbManager.class);
        UsbAccessory device = accessory(manager);
        if (device == null || !manager.hasPermission(device)) throw new IOException("Reconnect USB and allow Phonemic access.");
        ParcelFileDescriptor fd = manager.openAccessory(device);
        if (fd == null) throw new IOException("USB is busy. Reconnect the cable and try again.");
        try (OutputStream stream = new ParcelFileDescriptor.AutoCloseOutputStream(fd)) {
            output = stream;
            stream.write("PMIC0001".getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            capture(stream, "USB");
        }
    }

    private Inet4Address wifiAddress() throws IOException {
        ConnectivityManager manager = getSystemService(ConnectivityManager.class);
        for (Network network : manager.getAllNetworks()) {
            NetworkCapabilities caps = manager.getNetworkCapabilities(network);
            LinkProperties links = manager.getLinkProperties(network);
            if (caps == null || links == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue;
            for (LinkAddress link : links.getLinkAddresses())
                if (link.getAddress() instanceof Inet4Address) return (Inet4Address) link.getAddress();
        }
        throw new IOException("Connect the phone to Wi-Fi first.");
    }

    private void advertise(int port) {
        NsdServiceInfo service = new NsdServiceInfo();
        service.setServiceName("Phonemic");
        service.setServiceType("_phonemic._tcp.");
        service.setPort(port);
        discovery = new NsdManager.RegistrationListener() {
            public void onServiceRegistered(NsdServiceInfo s) {}
            public void onServiceUnregistered(NsdServiceInfo s) {}
            public void onRegistrationFailed(NsdServiceInfo s, int reason) {}
            public void onUnregistrationFailed(NsdServiceInfo s, int reason) {}
        };
        try { getSystemService(NsdManager.class).registerService(service, NsdManager.PROTOCOL_DNS_SD, discovery); }
        catch (RuntimeException ignored) { discovery = null; } // Manual IP still works.
    }

    private void wifi() throws Exception {
        Inet4Address address = wifiAddress();
        server = PairingTls.listen(address);
        if (closed) return;
        advertise(server.getLocalPort());
        String instructions = "Connect from the PC using " + address.getHostAddress() + ".";
        status("Waiting for PC", instructions);
        server.setSoTimeout(120000);
        while (!closed) {
            SSLSocket socket = (SSLSocket) server.accept();
            output = socket;
            try {
                socket.setSoTimeout(5000);
                socket.setTcpNoDelay(true);
                socket.startHandshake();
                int hello = socket.getInputStream().read();
                if (hello != 1 && hello != 3) throw new IOException("Wrong protocol");
                authorize(socket.getSession(), hello == 1);
                socket.setSoTimeout(65000);
                if (socket.getInputStream().read() != 2) throw new IOException("Pairing cancelled");
            } catch (IOException badClient) {
                android.util.Log.w("Phonemic", "Connection failed", badClient);
                close(socket);
                status("Waiting for PC", instructions + " Check pairing or forget the old computer.");
                continue;
            } finally {
                if (!closed) pending = null;
            }
            server.close();
            socket.getOutputStream().write(1);
            capture(socket.getOutputStream(), "Wi-Fi");
            return;
        }
    }

    private void authorize(SSLSession session, boolean newPhone) throws Exception {
        byte[] pc = session.getPeerCertificates()[0].getEncoded();
        byte[] phone = session.getLocalCertificates()[0].getEncoded();
        SharedPreferences prefs = getSharedPreferences("mic", MODE_PRIVATE);
        String pin = PairingTls.digest(pc);
        if (prefs.contains("peer")) {
            if (!pin.equals(prefs.getString("peer", null))) throw new IOException("Different PC");
            if (!newPhone) return;
        }
        Pairing request = new Pairing(PairingTls.digest(phone, pc));
        status("Check the code", "Pair only if the code below matches the one in Phonemic on your PC.");
        pending = request;
        if (!request.accepted.await(60, TimeUnit.SECONDS) || closed) throw new IOException("Pairing expired");
        prefs.edit().putString("peer", pin).apply();
    }

    private void capture(OutputStream stream, String mode) throws IOException {
        final int rate = 48000;
        final int mono = AudioFormat.CHANNEL_IN_MONO, pcm = AudioFormat.ENCODING_PCM_16BIT;
        int size = AudioRecord.getMinBufferSize(rate, mono, pcm);
        if (size <= 0) throw new IOException("48 kHz audio unavailable.");
        if (closed) return;
        AudioRecord record = new AudioRecord(MediaRecorder.AudioSource.MIC, rate, mono, pcm, Math.max(size * 2, 3840));
        mic = record;
        try {
            if (closed) return;
            record.startRecording();
            if (record.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING)
                throw new IOException("Microphone unavailable. Close other recording apps.");
            status("Mic live", mode + "  ·  48 kHz mono\nSelect Phone Microphone in your call app.");
            byte[] frame = new byte[960]; // 10 ms, short USB packet at both full and high speed
            lastFrame = SystemClock.elapsedRealtime();
            while (!closed) {
                int n = record.read(frame, 0, frame.length);
                if (n <= 0) throw new IOException("Microphone stopped. Check microphone permissions.");
                int level = 0;
                for (int i = 1; i < n; i += 2)
                    level = Math.max(level, Math.abs((frame[i] << 8) | (frame[i - 1] & 255)));
                if (!closed) peak = Math.max(peak * 0.9f, level / 32768f);
                stream.write(frame, 0, n);
                lastFrame = SystemClock.elapsedRealtime();
            }
        } finally {
            mic = null;
            record.release();
        }
    }

    private static void close(Closeable target) {
        if (target != null) try { target.close(); } catch (IOException ignored) {}
    }

    @Override public void onDestroy() {
        closed = true;
        active = false;
        pending = null;
        peak = 0;
        main.removeCallbacksAndMessages(null);
        if (worker != null) worker.interrupt();
        AudioRecord record = mic;
        if (record != null) try { record.stop(); } catch (IllegalStateException ignored) {}
        new Thread(() -> {
            close(server);
            close(output);
        }, "Phonemic-close").start();
        if (discovery != null) try { getSystemService(NsdManager.class).unregisterService(discovery); }
        catch (IllegalArgumentException ignored) {}
        if (wake != null && wake.isHeld()) wake.release();
        super.onDestroy();
    }
}
