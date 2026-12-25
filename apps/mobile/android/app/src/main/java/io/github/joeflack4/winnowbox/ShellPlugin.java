package io.github.joeflack4.winnowbox;

import android.content.Intent;
import android.webkit.CookieManager;
import android.webkit.WebStorage;
import androidx.lifecycle.Lifecycle;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** What the bundled setup screen can do. Your Winnowbox's pages load elsewhere and never see this. */
@CapacitorPlugin(name = "Shell")
public class ShellPlugin extends Plugin {
    @PluginMethod
    public void saved(PluginCall call) {
        JSObject result = new JSObject();
        result.put("address", Saved.address(getContext()));
        call.resolve(result);
    }

    /** Check that a Winnowbox answers at the address, then save it and open it. */
    @PluginMethod
    public void open(PluginCall call) {
        String origin = Address.origin(call.getString("address"));
        if (origin == null) {
            call.reject("Enter an https address. Plain http only works for localhost and 10.0.2.2.");
            return;
        }
        new Thread(() -> {
            if (!answers(origin)) {
                call.reject("No Winnowbox answered at " + origin + ". Check the address and your connection.");
                return;
            }
            getActivity().runOnUiThread(() -> show(origin, call));
        }).start();
    }

    private void show(String origin, PluginCall call) {
        // The owner left the screen while the check ran: change nothing.
        if (!getActivity().getLifecycle().getCurrentState().isAtLeast(Lifecycle.State.RESUMED)) {
            call.reject("Cancelled.");
            return;
        }
        String before = Saved.address(getContext());
        if (before != null && !before.equals(origin)) {
            // A different server: nothing from the old one comes along.
            CookieManager.getInstance().removeAllCookies(null);
            CookieManager.getInstance().flush();
            WebStorage.getInstance().deleteAllData();
        }
        Saved.setAddress(getContext(), origin);
        call.resolve();
        Intent intent = new Intent(getContext(), WebActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        getContext().startActivity(intent);
    }

    private static boolean answers(String origin) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(origin + "/api/health").openConnection();
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(15000);
            connection.setReadTimeout(30000); // a sleeping server takes a while to wake
            if (connection.getResponseCode() != 200) return false;
            ByteArrayOutputStream body = new ByteArrayOutputStream();
            try (InputStream in = connection.getInputStream()) {
                byte[] chunk = new byte[1024];
                for (int n; body.size() < 4096 && (n = in.read(chunk)) > 0; ) body.write(chunk, 0, n);
            }
            return new String(body.toByteArray(), StandardCharsets.UTF_8).replace(" ", "").contains("\"ok\":true");
        } catch (IOException | RuntimeException e) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }
}
