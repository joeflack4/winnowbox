package io.github.joeflack4.winnowbox;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import androidx.activity.OnBackPressedCallback;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.graphics.Insets;
import androidx.core.splashscreen.SplashScreen;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Scanner;

/**
 * Your Winnowbox, full screen, in a plain WebView: no Capacitor bridge and no JavaScript interface, so the page has
 * exactly the powers it has in a browser. Only the saved origin loads here; other links go to the browser.
 */
public class WebActivity extends AppCompatActivity {
    private static final int BACKGROUND = Color.rgb(10, 12, 16);
    private String origin;
    private WebView web;
    private View problem;
    private boolean failed;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        SplashScreen.installSplashScreen(this);
        super.onCreate(savedInstanceState);
        origin = Saved.address(this);
        if (origin == null) {
            startActivity(new Intent(this, MainActivity.class));
            finish();
            return;
        }
        if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) WebView.setWebContentsDebuggingEnabled(true);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BACKGROUND);
        web = new WebView(this);
        web.setBackgroundColor(BACKGROUND);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebViewClient(new Client());
        root.addView(web);
        problem = problemView();
        problem.setVisibility(View.GONE);
        root.addView(problem);
        setContentView(root);
        fitSystemBars(root);
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                back();
            }
        });
        if (savedInstanceState == null || web.restoreState(savedInstanceState) == null) web.loadUrl(origin + "/");
    }

    /** Keep the page clear of the status bar, navigation bar, camera cutout and keyboard. */
    private void fitSystemBars(View root) {
        WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        WindowInsetsControllerCompat bars = WindowCompat.getInsetsController(getWindow(), root);
        bars.setAppearanceLightStatusBars(false);
        bars.setAppearanceLightNavigationBars(false);
        ViewCompat.setOnApplyWindowInsetsListener(root, (view, insets) -> {
            Insets space = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout() | WindowInsetsCompat.Type.ime());
            view.setPadding(space.left, space.top, space.right, space.bottom);
            return WindowInsetsCompat.CONSUMED;
        });
    }

    /** Close what is open (a menu, a dialog, an email), else go back a page, else leave the app. */
    private void back() {
        if (failed) {
            moveTaskToBack(true);
            return;
        }
        web.evaluateJavascript(backScript(), handled -> {
            if ("true".equals(handled)) return;
            if (web.canGoBack()) web.goBack();
            else moveTaskToBack(true);
        });
    }

    private String backScript() {
        try (InputStream in = getAssets().open("public/back.js");
             Scanner text = new Scanner(in, StandardCharsets.UTF_8.name()).useDelimiter("\\A")) {
            return text.next();
        } catch (IOException e) {
            return "false";
        }
    }

    private View problemView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(BACKGROUND);
        int pad = Math.round(32 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);
        TextView text = new TextView(this);
        text.setText(getString(R.string.cannot_reach, origin));
        text.setTextColor(Color.WHITE);
        text.setTextSize(16);
        text.setGravity(Gravity.CENTER);
        text.setPadding(0, 0, 0, pad);
        box.addView(text);
        Button retry = new Button(this);
        retry.setText(R.string.try_again);
        retry.setOnClickListener(v -> {
            failed = false;
            problem.setVisibility(View.GONE);
            web.loadUrl(origin + "/");
        });
        box.addView(retry);
        Button change = new Button(this);
        change.setText(R.string.change_address);
        change.setOnClickListener(v -> startActivity(new Intent(this, MainActivity.class)));
        box.addView(change);
        return box;
    }

    private void openOutside(Uri url) {
        String scheme = url.getScheme() == null ? "" : url.getScheme();
        if ("accounts.google.com".equals(url.getHost())) {
            // Google refuses embedded views, and a sign-in finished in the browser would not sign the app in.
            Toast.makeText(this, R.string.no_google_sign_in, Toast.LENGTH_LONG).show();
            return;
        }
        if (!(scheme.equals("https") || scheme.equals("http") || scheme.equals("mailto") || scheme.equals("tel"))) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, R.string.no_app_for_link, Toast.LENGTH_LONG).show();
        }
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            if (Address.sameOrigin(origin, request.getUrl().toString())) return false;
            if (request.isForMainFrame()) openOutside(request.getUrl());
            return true;
        }

        @Override
        public void onPageStarted(WebView view, String url, Bitmap favicon) {
            // A backstop for navigations that skip the check above (form posts).
            if (!Address.sameOrigin(origin, url) && !"about:blank".equals(url)) {
                view.stopLoading();
                view.loadUrl(origin + "/");
            }
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            CookieManager.getInstance().flush();
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (!request.isForMainFrame()) return;
            failed = true;
            problem.setVisibility(View.VISIBLE);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        if (web != null) web.saveState(state);
    }

    @Override
    protected void onPause() {
        CookieManager.getInstance().flush();
        super.onPause();
    }
}
