package io.github.wuwowudao.bookforge;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.provider.Settings;
import android.widget.Toast;
import androidx.core.content.FileProvider;

import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.ConnectException;
import java.net.HttpURLConnection;
import java.net.NoRouteToHostException;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.UnknownHostException;
import java.security.MessageDigest;
import java.util.Locale;
import java.util.concurrent.Executor;
import javax.net.ssl.HttpsURLConnection;

/** Fixed GitHub release channel. No installer URL or path comes from a book source. */
final class AppUpdater {
    private static final String REPO = "wuwowudao/legado-bookforge";
    private static final String APP = "io.github.wuwowudao.bookforge";
    private static final String CERT = "78163e5193190aa6b0b5b59865d102c3704b342de5b7e819dab0f197d03b549e";
    private static final String API = "https://api.github.com/repos/" + REPO + "/releases/latest";
    private static final String RELEASES = "https://github.com/" + REPO + "/releases/";
    private static final String FILE = RELEASES + "download/v";
    private static final String TAG = RELEASES + "tag/v";
    private static final String VERSION = "[0-9]{1,6}\\.[0-9]{1,6}\\.[0-9]{1,6}";
    private static final int MAX = 110 * 1024 * 1024;
    private final Activity activity;
    private final Executor executor;
    private final SharedPreferences prefs;
    private final PackageInfo installed;
    private boolean busy;
    private Release pending;

    AppUpdater(Activity activity, Executor executor) {
        this.activity = activity;
        this.executor = executor;
        prefs = activity.getSharedPreferences("updates", Activity.MODE_PRIVATE);
        try {
            installed = activity.getPackageManager().getPackageInfo(
                    activity.getPackageName(), PackageManager.GET_SIGNATURES);
        } catch (PackageManager.NameNotFoundException e) {
            throw new IllegalStateException(e);
        }
    }

    private boolean official() {
        return APP.equals(installed.packageName) && signed(installed);
    }

    void resume() {
        if (pending != null) {
            Release next = pending;
            pending = null;
            if (activity.getPackageManager().canRequestPackageInstalls()) download(next, true);
            else toast("未允许安装，已取消本次更新");
            return;
        }
        if (!busy && prefs.getBoolean("auto", true) && official()
                && due(System.currentTimeMillis(), prefs.getLong("lastSuccess", 0),
                       prefs.getLong("attempt", 0))) check(false);
    }

    static boolean due(long now, long lastSuccess, long attempt) {
        // A failed or interrupted check must not consume the daily check.
        long last = attempt > 0 ? attempt : lastSuccess;
        long interval = attempt > 0 ? 15 * 60_000L : 24 * 60 * 60_000L;
        return last == 0 || now < last || now - last >= interval;
    }

    void show() {
        if (!official()) {
            toast("仅正式签名版支持应用内更新");
            return;
        }
        new AlertDialog.Builder(activity).setTitle("书源工坊 v" + installed.versionName)
                .setMultiChoiceItems(new String[]{"启动时自动检查更新"},
                        new boolean[]{prefs.getBoolean("auto", true)},
                        (dialog, index, on) -> prefs.edit().putBoolean("auto", on).apply())
                .setPositiveButton("立即检查", (dialog, index) -> check(true))
                .setNegativeButton("关闭", null).show();
    }

    static final class Release {
        final String version, url, digest;
        final long size;
        Release(String version, String name, String digest, long size) {
            this.version = version;
            this.digest = digest;
            this.size = size;
            url = FILE + version + "/" + name;
        }
    }

    static Release parse(JSONObject meta, String local) throws Exception {
        String tag = meta.getString("tag_name");
        if (meta.getBoolean("draft") || meta.getBoolean("prerelease") ||
                !tag.matches("v" + VERSION) || !local.matches(VERSION)) return null;
        String latest = tag.substring(1);
        if (!newer(latest, local)) return null;
        String name = "legado-bookforge-" + latest + ".apk";
        JSONArray assets = meta.getJSONArray("assets");
        for (int i = 0; i < assets.length(); i++) {
            JSONObject item = assets.getJSONObject(i);
            if (!name.equals(item.optString("name"))) continue;
            String digest = item.getString("digest");
            long size = item.getLong("size");
            if (size > 0 && size <= MAX && digest.matches("sha256:[0-9a-f]{64}"))
                return new Release(latest, name, digest.substring(7), size);
        }
        throw new IOException("Missing verified release asset");
    }

    private static boolean newer(String latest, String local) {
        String[] to = latest.split("[.]"), from = local.split("[.]");
        for (int i = 0; i < 3; i++) {
            int d = Integer.parseInt(to[i]) - Integer.parseInt(from[i]);
            if (d > 0) break;
            if (d < 0 || i == 2) return false;
        }
        return true;
    }

    interface Connections {
        HttpURLConnection open(URL url) throws IOException;
    }

    private static final Connections HTTPS = url -> (HttpsURLConnection) url.openConnection();

    private static class ApiUnavailable extends IOException {}

    static Release lookup(String local, Connections network) throws Exception {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try {
            fetch(API, bytes, 512 * 1024, network);
        } catch (SocketTimeoutException | ConnectException | NoRouteToHostException
                 | UnknownHostException | ApiUnavailable e) {
            return fromReleasePage(local, network);
        }
        // Never fall back on an invalid response, digest, or TLS error.
        return parse(new JSONObject(bytes.toString("UTF-8")), local);
    }

    private static Release fromReleasePage(String local, Connections network) throws IOException {
        // GitHub redirects /latest to the tag of the current stable release.
        HttpURLConnection latest = network.open(new URL(RELEASES + "latest"));
        String location;
        try {
            configure(latest, false);
            latest.setRequestMethod("HEAD");
            if (!redirect(latest.getResponseCode())) throw new IOException();
            location = latest.getHeaderField("Location");
        } finally { latest.disconnect(); }
        if (location == null || !location.startsWith(TAG)) throw new IOException();
        String version = location.substring(TAG.length());
        if (!version.matches(VERSION) || !local.matches(VERSION)) throw new IOException();
        if (!newer(version, local)) return null;

        // Pin both requests to that exact tag. Only read headers for the APK
        // until the user confirms the download.
        String prefix = FILE + version + "/";
        String name = "legado-bookforge-" + version + ".apk";
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        fetch(prefix + "SHA256SUMS.txt", bytes, 8192, network);
        String digest = null;
        for (String line : bytes.toString("UTF-8").split("\r?\n")) {
            if (!line.endsWith("  " + name)) continue;
            if (digest != null || line.length() != 66 + name.length()) throw new IOException();
            digest = line.substring(0, 64);
        }
        if (digest == null || !digest.matches("[0-9a-f]{64}")) throw new IOException();
        long size = fetch(prefix + name, null, MAX, network);
        return new Release(version, name, digest, size);
    }

    private void check(boolean manual) {
        if (busy) { toast("正在检查或下载更新"); return; }
        busy = true;
        prefs.edit().putLong("attempt", System.currentTimeMillis()).apply();
        if (manual) toast("正在检查 GitHub 正式版…");
        executor.execute(() -> {
            try {
                Release next = lookup(installed.versionName, HTTPS);
                finish(() -> {
                    prefs.edit().putLong("lastSuccess", System.currentTimeMillis()).remove("attempt").apply();
                    if (!manual && !prefs.getBoolean("auto", true)) return;
                    if (next == null) {
                        if (manual) toast("已是最新正式版");
                        return;
                    }
                    offer(next);
                });
            } catch (Exception e) {
                finish(() -> { if (manual) toast("暂时无法核对 GitHub 正式版，请稍后重试"); });
            }
        });
    }

    AlertDialog offer(Release next) {
        return new AlertDialog.Builder(activity).setTitle("发现新版本 v" + next.version)
                .setMessage("从 GitHub 下载约 " + ((next.size + 1048575) / 1048576)
                        + " MB。核对文件和签名后，由系统确认安装。")
                .setPositiveButton("下载更新", (d, i) -> download(next, false))
                .setNegativeButton("稍后", null).show();
    }

    static boolean trusted(URL url) {
        String host = url.getHost();
        return "https".equals(url.getProtocol()) && url.getUserInfo() == null && url.getPort() == -1
                && ("github.com".equals(host) || "release-assets.githubusercontent.com".equals(host)
                    || "objects.githubusercontent.com".equals(host));
    }

    private static void configure(HttpURLConnection conn, boolean download) {
        conn.setInstanceFollowRedirects(false);
        conn.setUseCaches(false);
        conn.setConnectTimeout(download ? 10000 : 6000);
        conn.setReadTimeout(download ? 25000 : 8000);
        conn.setRequestProperty("User-Agent", "Legado-Bookforge-Android");
    }

    private static boolean redirect(int status) {
        return status == 301 || status == 302 || status == 303 || status == 307 || status == 308;
    }

    private static long fetch(String source, java.io.OutputStream out, long limit,
                              Connections network) throws IOException {
        URL url = new URL(source);
        for (int i = 0; i < 5; i++) {
            if (!(i == 0 && source.equals(API)) && !trusted(url)) throw new IOException();
            HttpURLConnection conn = network.open(url);
            try {
                configure(conn, out != null && source.endsWith(".apk"));
                if (out == null) {
                    conn.setRequestMethod("HEAD");
                    conn.setRequestProperty("Accept-Encoding", "identity");
                }
                int status = conn.getResponseCode();
                if (redirect(status)) {
                    String location = conn.getHeaderField("Location");
                    if (source.equals(API) || location == null) throw new IOException();
                    url = new URL(url, location);
                    continue;
                }
                if (source.equals(API) && (status == 403 || status == 429 || status >= 500))
                    throw new ApiUnavailable();
                long size = conn.getContentLengthLong();
                if (status != 200 || size > limit) throw new IOException();
                if (out == null) {
                    if (size <= 0) throw new IOException();
                    return size;
                }
                try (InputStream in = conn.getInputStream()) {
                    byte[] buffer = new byte[32768];
                    for (int n; (n = in.read(buffer)) != -1;) {
                        if ((limit -= n) < 0) throw new IOException();
                        out.write(buffer, 0, n);
                    }
                }
                return size;
            } finally { conn.disconnect(); }
        }
        throw new IOException();
    }

    private static String hex(byte[] bytes) {
        StringBuilder out = new StringBuilder();
        for (byte b : bytes) out.append(String.format(Locale.ROOT, "%02x", b & 255));
        return out.toString();
    }

    private static boolean signed(PackageInfo info) {
        try {
            return info != null && info.signatures != null && info.signatures.length == 1 &&
                    CERT.equals(hex(MessageDigest.getInstance("SHA-256").digest(info.signatures[0].toByteArray())));
        } catch (Exception e) { return false; }
    }

    private void download(Release next, boolean resume) {
        if (busy) return;
        busy = true;
        if (!resume) toast("正在下载更新，请稍候…");
        executor.execute(() -> {
            File apk = new File(activity.getCacheDir(), "updates/bookforge.apk");
            try {
                if (!resume) {
                    apk.getParentFile().mkdirs();
                    try (FileOutputStream out = new FileOutputStream(apk)) {
                        fetch(next.url, out, next.size, HTTPS);
                    }
                }
                if (apk.length() != next.size) throw new IOException();
                MessageDigest sha = MessageDigest.getInstance("SHA-256");
                try (InputStream in = new java.io.FileInputStream(apk)) {
                    byte[] buf = new byte[32768];
                    for (int n; (n = in.read(buf)) != -1;) sha.update(buf, 0, n);
                }
                if (!next.digest.equals(hex(sha.digest()))) throw new IOException();
                PackageInfo info = activity.getPackageManager().getPackageArchiveInfo(
                        apk.getPath(), PackageManager.GET_SIGNATURES);
                if (!signed(info) || !APP.equals(info.packageName) || !next.version.equals(info.versionName)
                        || info.versionCode <= installed.versionCode) throw new IOException();
                finish(() -> install(next, apk));
            } catch (Exception e) {
                apk.delete();
                finish(() -> toast("下载或安全校验失败，已取消安装"));
            }
        });
    }

    private void install(Release next, File apk) {
        try {
            if (!activity.getPackageManager().canRequestPackageInstalls()) {
                pending = next;
                activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + APP)));
                return;
            }
            Uri uri = FileProvider.getUriForFile(activity, APP + ".updates", apk);
            activity.startActivity(new Intent(Intent.ACTION_VIEW)
                    .setDataAndType(uri, "application/vnd.android.package-archive")
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        } catch (RuntimeException e) {
            pending = null;
            toast("无法打开安装程序，请检查系统安装权限");
        }
    }

    private void finish(Runnable task) {
        activity.runOnUiThread(() -> {
            busy = false;
            if (!activity.isDestroyed() && !activity.isFinishing()) task.run();
        });
    }

    private void toast(String text) {
        Toast.makeText(activity, text, Toast.LENGTH_LONG).show();
    }
}
