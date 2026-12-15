package io.phonemic;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.drawable.*;
import android.hardware.usb.*;
import android.os.*;
import android.view.View;
import android.widget.*;

public final class MainActivity extends Activity {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private RadioGroup mode;
    private TextView status, info, code;
    private Button start, approve, forget;
    private Meter meter;
    private SharedPreferences prefs;
    private String error;
    private MicService.Pairing displayed;
    private boolean starting;
    private boolean usbReady;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(R.layout.main);
        prefs = getSharedPreferences("mic", MODE_PRIVATE);
        mode = findViewById(R.id.mode);
        status = findViewById(R.id.status);
        info = findViewById(R.id.info);
        code = findViewById(R.id.code);
        start = findViewById(R.id.start);
        approve = findViewById(R.id.approve);
        forget = findViewById(R.id.forget);
        meter = findViewById(R.id.meter);
        mode.check(prefs.getBoolean("usb", true) ? R.id.usb : R.id.wifi);
        mode.setOnCheckedChangeListener((group, id) -> {
            error = MicService.failure = null;
            prefs.edit().putBoolean("usb", usb()).apply();
            render();
        });
        selectAccessory(getIntent());
        start.setOnClickListener(v -> {
            if (MicService.active) stopService(new Intent(this, MicService.class));
            else prepare();
        });
        approve.setOnClickListener(v -> {
            if (displayed != null) displayed.accepted.countDown();
        });
        forget.setOnClickListener(v -> {
            prefs.edit().remove("peer").apply();
            render();
        });
    }

    private boolean usb() { return mode.getCheckedRadioButtonId() == R.id.usb; }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        selectAccessory(intent);
    }

    private void selectAccessory(Intent intent) {
        if (UsbManager.ACTION_USB_ACCESSORY_ATTACHED.equals(intent.getAction()) && !MicService.active)
            {
                mode.check(R.id.usb);
                usbReady = false;
                error = null;
            }
    }

    private void prepare() {
        error = MicService.failure = null;
        if (usb()) {
            UsbManager manager = getSystemService(UsbManager.class);
            UsbAccessory device = MicService.accessory(manager);
            if (device == null) {
                error = "Connect a data cable and click Connect in Phonemic on the PC first. Select File transfer if the phone is not detected.";
                return;
            }
            if (!manager.hasPermission(device)) {
                Intent intent = new Intent(getPackageName() + ".USB").setPackage(getPackageName());
                manager.requestPermission(device, PendingIntent.getBroadcast(this, 0, intent,
                        PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
                error = "Allow USB access, then tap Start microphone again.";
                return;
            }
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            String[] permissions = Build.VERSION.SDK_INT >= 33
                    ? new String[]{Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS}
                    : new String[]{Manifest.permission.RECORD_AUDIO};
            requestPermissions(permissions, 1);
            return;
        }
        starting = true;
        start.setEnabled(false);
        startForegroundService(new Intent(this, MicService.class).putExtra("usb", usb()));
    }

    @Override public void onRequestPermissionsResult(int request, String[] names, int[] grants) {
        super.onRequestPermissionsResult(request, names, grants);
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) prepare();
        else error = "Allow microphone access in Settings → Apps → Phonemic to start.";
    }

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            render();
            meter.sample(MicService.peak);
            ui.postDelayed(this, 90);
        }
    };

    @Override public void onResume() {
        super.onResume();
        tick.run();
        if (!usb() || MicService.active || usbReady) return;
        UsbManager manager = getSystemService(UsbManager.class);
        UsbAccessory device = MicService.accessory(manager);
        if (device == null || !manager.hasPermission(device)) return;
        // Confirm the USB data path before requesting any microphone access.
        new Thread(() -> {
            try (ParcelFileDescriptor fd = manager.openAccessory(device)) {
                if (fd == null) return;
                try (java.io.OutputStream out = new ParcelFileDescriptor.AutoCloseOutputStream(fd)) {
                    out.write("PMICHELO".getBytes(java.nio.charset.StandardCharsets.US_ASCII));
                }
                ui.post(() -> usbReady = true);
            } catch (Exception ignored) {
                // Start performs the definitive open and reports any error.
            }
        }, "Phonemic-USB-check").start();
    }
    @Override public void onPause() { ui.removeCallbacks(tick); super.onPause(); }

    private void render() {
        boolean running = MicService.active;
        if (running || MicService.failure != null) starting = false;
        boolean idle = !running && !starting;
        for (int i = 0; i < mode.getChildCount(); i++) mode.getChildAt(i).setEnabled(idle);
        start.setEnabled(!starting);
        String button = running ? "Stop microphone" : "Start microphone";
        if (!button.contentEquals(start.getText())) {
            start.setText(button);
            GradientDrawable shape = new GradientDrawable();
            shape.setCornerRadius(16 * getResources().getDisplayMetrics().density);
            shape.setColor(running ? 0xffffaaa2 : 0xff9df4c9);
            start.setBackground(new RippleDrawable(android.content.res.ColorStateList.valueOf(0x44000000), shape, null));
        }
        displayed = MicService.pending;
        approve.setVisibility(displayed == null ? View.GONE : View.VISIBLE);
        forget.setVisibility(idle && !usb() && prefs.contains("peer") ? View.VISIBLE : View.GONE);
        String problem = error != null ? error : MicService.failure;
        String title = running ? MicService.state : problem == null ? "Mic off" : "Check setup";
        String hint = running ? MicService.detail : problem != null ? problem : usb() && usbReady ? "USB connected. Tap Start microphone to send audio to this PC." : usb()
                ? "Connect your phone by USB. Choose USB in Phonemic on the PC, then tap Start microphone here."
                : "Join the same Wi-Fi network as your PC. Start here, then connect from Phonemic on the PC.";
        if (!title.contentEquals(status.getText())) status.setText(title);
        if (!hint.contentEquals(info.getText())) info.setText(hint);
        if (displayed != null && !displayed.code.contentEquals(code.getText())) code.setText(displayed.code);
        code.setVisibility(displayed == null ? View.GONE : View.VISIBLE);
    }
}
