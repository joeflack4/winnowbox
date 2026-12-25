package io.github.joeflack4.winnowbox;

import android.content.Context;
import android.content.SharedPreferences;

/** The only thing the app itself stores: the address. */
final class Saved {
    private Saved() {}

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("winnowbox", Context.MODE_PRIVATE);
    }

    static String address(Context context) {
        return Address.origin(prefs(context).getString("address", null));
    }

    static void setAddress(Context context, String origin) {
        prefs(context).edit().putString("address", origin).commit();
    }
}
