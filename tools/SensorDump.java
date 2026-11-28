import android.content.Context;
import android.hardware.*;
import android.os.*;
import java.util.*;

public class SensorDump {
    public static void main(String[] a) throws Exception {
        final int secs = a.length > 0 ? Integer.parseInt(a[0]) : 120;
        Looper.prepareMainLooper();
        Class<?> at = Class.forName("android.app.ActivityThread");
        Object t = at.getMethod("systemMain").invoke(null);
        Context ctx = (Context) at.getMethod("getSystemContext").invoke(t);
        SensorManager sm = (SensorManager) ctx.getSystemService(Context.SENSOR_SERVICE);
        List<Sensor> all = sm.getSensorList(Sensor.TYPE_ALL);
        final long t0 = SystemClock.elapsedRealtimeNanos();
        for (Sensor s : all) {
            System.out.println("SENSOR name=\"" + s.getName() + "\" vendor=\"" + s.getVendor() + "\" type=" + s.getType()
                + " strType=" + s.getStringType() + " ver=" + s.getVersion() + " handle=" + s.getId() + " maxRange=" + s.getMaximumRange()
                + " res=" + s.getResolution() + " power_mA=" + s.getPower() + " minDelay_us=" + s.getMinDelay() + " maxDelay_us=" + s.getMaxDelay()
                + " fifoMax=" + s.getFifoMaxEventCount() + " fifoRes=" + s.getFifoReservedEventCount()
                + " reporting=" + s.getReportingMode() + " wakeup=" + s.isWakeUpSensor() + " dynamic=" + s.isDynamicSensor()
                + " addl=" + s.isAdditionalInfoSupported() + " direct=" + s.isDirectChannelTypeSupported(SensorDirectChannel.TYPE_MEMORY_FILE));
        }
        System.out.flush();
        final HashMap<String,int[]> counts = new HashMap<>();
        SensorEventListener l = new SensorEventListener() {
            public void onSensorChanged(SensorEvent e) {
                String n = e.sensor.getName() + (e.sensor.isWakeUpSensor() ? "[w]" : "");
                int[] c = counts.get(n); if (c == null) { c = new int[1]; counts.put(n, c); } c[0]++;
                // log every event of slow sensors, every 20th of fast ones
                if (c[0] <= 5 || c[0] % 20 == 0 || e.sensor.getReportingMode() != Sensor.REPORTING_MODE_CONTINUOUS) {
                    StringBuilder sb = new StringBuilder();
                    sb.append("EV t=").append(String.format("%.3f", (e.timestamp - t0) / 1e9)).append(" ").append(n)
                      .append(" #").append(c[0]).append(" acc=").append(e.accuracy).append(" v=");
                    for (float f : e.values) sb.append(String.format("%.4f", f)).append(' ');
                    System.out.println(sb); System.out.flush();
                }
            }
            public void onAccuracyChanged(Sensor s, int acc) { System.out.println("ACC " + s.getName() + " " + acc); }
        };
        TriggerEventListener tl = new TriggerEventListener() {
            public void onTrigger(TriggerEvent e) {
                System.out.println("TRIG t=" + String.format("%.3f", (e.timestamp - t0) / 1e9) + " " + e.sensor.getName() + " v=" + Arrays.toString(e.values)); System.out.flush();
            }
        };
        for (Sensor s : all) {
            boolean ok;
            if (s.getReportingMode() == Sensor.REPORTING_MODE_ONE_SHOT) {
                ok = sm.requestTriggerSensor(tl, s);
            } else {
                int rate = s.getReportingMode() == Sensor.REPORTING_MODE_CONTINUOUS ? 20000 : SensorManager.SENSOR_DELAY_NORMAL;
                ok = sm.registerListener(l, s, rate, 0);
            }
            System.out.println("REG " + s.getName() + (s.isWakeUpSensor() ? "[w]" : "") + " ok=" + ok);
        }
        System.out.flush();
        new Handler(Looper.getMainLooper()).postDelayed(new Runnable() { public void run() {
            System.out.println("COUNTS " + counts); System.out.println("DONE"); System.out.flush(); System.exit(0);
        }}, secs * 1000L);
        Looper.loop();
    }
}
