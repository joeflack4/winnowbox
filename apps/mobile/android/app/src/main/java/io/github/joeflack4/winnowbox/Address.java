package io.github.joeflack4.winnowbox;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/** A Winnowbox address is an origin. https anywhere; plain http only for this device or the emulator's host. */
final class Address {
    private static final List<String> PLAIN_HTTP_HOSTS = Arrays.asList("localhost", "127.0.0.1", "10.0.2.2");

    private Address() {}

    /** The origin (scheme://host[:port]) of what was typed, or null when it may not be used. */
    static String origin(String typed) {
        if (typed == null) return null;
        String text = typed.trim();
        if (text.isEmpty()) return null;
        if (!text.contains("://")) text = "https://" + text;
        URI uri;
        try {
            uri = new URI(text);
        } catch (URISyntaxException e) {
            return null;
        }
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (host.isEmpty() || uri.getRawUserInfo() != null || uri.getPort() > 65535) return null;
        boolean https = scheme.equals("https");
        if (!https && !(scheme.equals("http") && PLAIN_HTTP_HOSTS.contains(host))) return null;
        int port = uri.getPort();
        if (port == -1 || port == (https ? 443 : 80)) return scheme + "://" + host;
        return scheme + "://" + host + ":" + port;
    }

    /** True when the URL belongs to the saved origin. */
    static boolean sameOrigin(String saved, String url) {
        if (saved == null || url == null) return false;
        // Only the scheme, host and port matter; the rest of a URL may hold characters java.net.URI refuses.
        int start = url.indexOf("://");
        if (start < 0 || url.indexOf('\\') >= 0) return false;
        int end = start + 3;
        while (end < url.length() && "/?#".indexOf(url.charAt(end)) < 0) end++;
        return saved.equals(origin(url.substring(0, end)));
    }
}
