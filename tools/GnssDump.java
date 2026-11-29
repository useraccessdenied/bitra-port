import android.content.Context;
import android.location.*;
import android.os.*;

public class GnssDump {
    public static void main(String[] a) throws Exception {
        final int secs = a.length > 0 ? Integer.parseInt(a[0]) : 600;
        android.system.Os.setgid(1000); android.system.Os.setuid(1000);
        Looper.prepareMainLooper();
        Class<?> at = Class.forName("android.app.ActivityThread");
        Object t = at.getMethod("systemMain").invoke(null);
        Context ctx = (Context) at.getMethod("getSystemContext").invoke(t);
        final LocationManager lm = (LocationManager) ctx.getSystemService(Context.LOCATION_SERVICE);
        final long t0 = SystemClock.elapsedRealtime();
        System.out.println("GNSS year=" + lm.getGnssYearOfHardware() + " model=" + lm.getGnssHardwareModelName());
        System.out.println("GNSS caps=" + lm.getGnssCapabilities());
        System.out.println("PROVIDERS " + lm.getAllProviders());
        Handler h = new Handler(Looper.getMainLooper());
        lm.registerGnssStatusCallback(new GnssStatus.Callback() {
            public void onStarted() { p("STARTED"); }
            public void onStopped() { p("STOPPED"); }
            public void onFirstFix(int ttff) { p("FIRSTFIX ttff_ms=" + ttff); }
            public void onSatelliteStatusChanged(GnssStatus s) {
                StringBuilder sb = new StringBuilder("SATS n=" + s.getSatelliteCount() + " used=");
                int used = 0;
                for (int i = 0; i < s.getSatelliteCount(); i++) if (s.usedInFix(i)) used++;
                sb.append(used).append(" |");
                for (int i = 0; i < s.getSatelliteCount(); i++)
                    sb.append(" c").append(s.getConstellationType(i)).append(":").append(s.getSvid(i))
                      .append(" cn0=").append(String.format("%.0f", s.getCn0DbHz(i)))
                      .append(" el=").append(String.format("%.0f", s.getElevationDegrees(i)))
                      .append(s.usedInFix(i) ? " U" : "")
                      .append(s.hasCarrierFrequencyHz(i) ? " f=" + (long) s.getCarrierFrequencyHz(i) : "").append(";");
                p(sb.toString());
            }
        }, h);
        lm.addNmeaListener(new OnNmeaMessageListener() {
            public void onNmeaMessage(String m, long ts) { System.out.println("NMEA " + m.trim()); System.out.flush(); }
        }, h);
        lm.registerGnssMeasurementsCallback(new GnssMeasurementsEvent.Callback() {
            int n;
            public void onGnssMeasurementsReceived(GnssMeasurementsEvent e) {
                if (n++ % 10 == 0) p("MEAS n=" + e.getMeasurements().size() + " clk_bias_valid=" + e.getClock().hasBiasNanos());
            }
        }, h);
        LocationListener ll = new LocationListener() {
            public void onLocationChanged(Location l) {
                p("FIX " + l.getProvider() + " acc=" + l.getAccuracy() + " alt=" + l.getAltitude()
                  + " spd=" + l.getSpeed() + " n=" + l.getExtras().getInt("satellites", -1)
                  + " lat=" + String.format("%.2f", l.getLatitude()) + " lon=" + String.format("%.2f", l.getLongitude()));
            }
        };
        lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000, 0, ll, Looper.getMainLooper());
        h.postDelayed(new Runnable() { public void run() { System.out.println("DONE"); System.exit(0); } }, secs * 1000L);
        Looper.loop();
    }
    static void p(String s) {
        System.out.println(String.format("t=%.1f ", (SystemClock.elapsedRealtime() - T0()) / 1000.0) + s);
        System.out.flush();
    }
    static long t0 = SystemClock.elapsedRealtime();
    static long T0() { return t0; }
}
