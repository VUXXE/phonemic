package io.phonemic;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.util.AttributeSet;
import android.view.View;

public final class Meter extends View {
    private final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float[] history = new float[38];

    public Meter(Context context, AttributeSet attrs) { super(context, attrs); }

    void sample(float peak) {
        System.arraycopy(history, 1, history, 0, history.length - 1);
        history[history.length - 1] = (float) Math.sqrt(peak);
        invalidate();
    }

    @Override protected void onDraw(Canvas canvas) {
        float step = (float) getWidth() / history.length;
        float center = getHeight() / 2f;
        pen.setStrokeCap(Paint.Cap.ROUND);
        pen.setStrokeWidth(step * 0.5f);
        for (int i = 0; i < history.length; i++) {
            float x = (i + 0.5f) * step;
            float height = center * 0.92f * history[i];
            pen.setColor(height > 1 ? 0xff9df4c9 : 0xff445953);
            canvas.drawLine(x, center - height - 0.5f, x, center + height + 0.5f, pen);
        }
    }
}
