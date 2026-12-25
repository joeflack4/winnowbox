package io.github.joeflack4.winnowbox;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

/** The setup screen (www/), where the address is entered or changed. */
public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(ShellPlugin.class);
        super.onCreate(savedInstanceState);
    }
}
