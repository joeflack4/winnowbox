package io.github.joeflack4.winnowbox;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class AddressTest {
    @Test
    public void takesTheOriginAndRefusesUnsafeAddresses() {
        assertEquals("https://mail.example.com", Address.origin(" Mail.Example.com/inbox?x=1 "));
        assertEquals("https://mail.example.com:8443", Address.origin("https://mail.example.com:8443/"));
        assertEquals("http://127.0.0.1:8000", Address.origin("http://127.0.0.1:8000"));
        assertEquals("http://10.0.2.2:8000", Address.origin("http://10.0.2.2:8000"));
        assertNull(Address.origin("http://mail.example.com"));
        assertNull(Address.origin("https://user:pw@mail.example.com"));
        assertNull(Address.origin("javascript://mail.example.com"));
        assertNull(Address.origin("file:///etc/passwd"));
        assertNull(Address.origin(""));
    }

    @Test
    public void onlyTheSavedOriginMayLoad() {
        String saved = "https://mail.example.com";
        assertTrue(Address.sameOrigin(saved, "https://mail.example.com/runs?a=b|c#d"));
        assertFalse(Address.sameOrigin(saved, "http://mail.example.com/"));
        assertFalse(Address.sameOrigin(saved, "https://mail.example.com.evil.test/"));
        assertFalse(Address.sameOrigin(saved, "https://mail.example.com@evil.test/"));
        assertFalse(Address.sameOrigin(saved, "https://evil.test\\@mail.example.com/"));
        assertFalse(Address.sameOrigin(saved, "https://mail.example.com:8443/"));
    }
}
