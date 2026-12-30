package io.github.wuwowudao.bookforge;

import android.app.AlertDialog;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.SSLHandshakeException;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class AppUpdaterTest {
    private static final String ROOT = "https://github.com/wuwowudao/legado-bookforge/releases/";
    private static final String PREFIX = ROOT + "download/v0.8.0/";
    private static final String APK = "legado-bookforge-0.8.0.apk";
    private static final String HEX = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

    /** Replay the two GitHub hosts. Reject any unexpected request or APK body read. */
    private static class Feed implements AppUpdater.Connections {
        int apiStatus = -1, calls;
        boolean tls;
        String tag = ROOT + "tag/v0.8.0";
        String sums = HEX + "  " + APK + "\n";
        String asset = "https://release-assets.githubusercontent.com/file";
        long size = 42000000;

        @Override public HttpURLConnection open(URL u) {
            calls++;
            String address = u.toString();
            return new HttpURLConnection(u) {
                @Override public void disconnect() {}
                @Override public boolean usingProxy() { return false; }
                @Override public void connect() {}
                @Override public int getResponseCode() throws IOException {
                    assertFalse(getInstanceFollowRedirects());
                    if (u.getHost().equals("api.github.com")) {
                        if (tls) throw new SSLHandshakeException("untrusted");
                        if (apiStatus < 0) throw new SocketTimeoutException();
                        return apiStatus;
                    }
                    if (address.equals(PREFIX + "SHA256SUMS.txt")) {
                        assertEquals("GET", getRequestMethod());
                        return 200;
                    }
                    assertEquals("HEAD", getRequestMethod());
                    if (address.equals(ROOT + "latest") || address.equals(PREFIX + APK)) return 302;
                    assertEquals("https://release-assets.githubusercontent.com/file", address);
                    return 200;
                }
                @Override public String getHeaderField(String name) {
                    if (!"Location".equalsIgnoreCase(name)) return null;
                    return address.equals(ROOT + "latest") ? tag : asset;
                }
                @Override public long getContentLengthLong() {
                    return address.endsWith("SHA256SUMS.txt") ? sums.length() : size;
                }
                @Override public InputStream getInputStream() {
                    assertEquals(PREFIX + "SHA256SUMS.txt", address);
                    return new ByteArrayInputStream(sums.getBytes(StandardCharsets.UTF_8));
                }
            };
        }
    }

    @Test public void onlySuccessConsumesDailyCheck() {
        long now = 1000000000L, retry = 15 * 60000L, day = 24 * 60 * 60000L;
        assertTrue(AppUpdater.due(now, 0, 0));
        assertFalse(AppUpdater.due(now + retry - 1, 0, now));
        assertTrue(AppUpdater.due(now + retry, now - 1, now));
        assertFalse(AppUpdater.due(now + day - 1, now, 0));
        assertTrue(AppUpdater.due(now + day, now, 0));
        assertTrue(AppUpdater.due(now - 1, now, 0));
    }

    @Test public void timeoutOrApiOutageUsesPinnedReleaseWithoutDownloadingApk() throws Exception {
        for (int status : new int[]{-1, 403, 429, 503}) {
            Feed f = new Feed();
            f.apiStatus = status;
            AppUpdater.Release offer = AppUpdater.lookup("0.7.2", f);
            assertEquals("0.8.0", offer.version);
            assertEquals(HEX, offer.digest);
            assertEquals(PREFIX + APK, offer.url);
            assertEquals(f.size, offer.size);
            assertEquals(5, f.calls);
        }
        for (String installed : new String[]{"0.8.0", "0.10.0"}) {
            Feed f = new Feed();
            assertNull(AppUpdater.lookup(installed, f));
            assertEquals(2, f.calls);
        }
    }

    private static void reject(Feed f) throws Exception {
        try {
            AppUpdater.lookup("0.7.2", f);
            fail("unverified release was accepted");
        } catch (IOException expected) { }
    }

    @Test public void invalidMetadataAndTlsErrorsFailClosed() throws Exception {
        Feed f = new Feed();
        f.tls = true;
        reject(f);
        assertEquals(1, f.calls);
        f = new Feed();
        f.apiStatus = 302;
        reject(f);
        assertEquals(1, f.calls);
        f = new Feed();
        f.tag += "-preview";
        reject(f);
        f = new Feed();
        f.tag = f.tag.replace("github.com/", "github.com.example.org/");
        reject(f);
        f = new Feed();
        f.asset = "https://example.org/file";
        reject(f);
        f = new Feed();
        f.sums += f.sums;
        reject(f);
        f = new Feed();
        f.sums = "z" + f.sums.substring(1);
        reject(f);
        f = new Feed();
        f.sums = f.sums.replace(".apk", ".zip");
        reject(f);
        for (long size : new long[]{-1, 0, 111 * 1024 * 1024}) {
            f = new Feed();
            f.size = size;
            reject(f);
        }
    }

    @Test public void timeoutFallbackCanShowNativeUpdateDialog() throws Exception {
        AppUpdater.Release offer = AppUpdater.lookup("0.7.2", new Feed());
        Context ctx = InstrumentationRegistry.getInstrumentation().getTargetContext();
        Intent intent = new Intent(ctx, MainActivity.class).putExtra("nativeCheck", true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try (ActivityScenario<MainActivity> screen = ActivityScenario.launch(intent)) {
            screen.onActivity(a -> {
                AlertDialog dialog = a.updates.offer(offer);
                try {
                    assertTrue(dialog.isShowing());
                    assertEquals("下载更新", dialog.getButton(DialogInterface.BUTTON_POSITIVE).getText().toString());
                    assertEquals("稍后", dialog.getButton(DialogInterface.BUTTON_NEGATIVE).getText().toString());
                } finally {
                    dialog.dismiss();
                }
            });
        }
    }
}
