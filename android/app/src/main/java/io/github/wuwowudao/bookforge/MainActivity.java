package io.github.wuwowudao.bookforge;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;

import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import androidx.webkit.JavaScriptReplyProxy;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final String ORIGIN = "https://appassets.androidplatform.net";
    private static final int PICK = 11, SAVE = 12;
    private final ExecutorService workers = Executors.newFixedThreadPool(3);
    private ValueCallback<Uri[]> picker;
    private String exportText;
    private boolean exportHelper;
    WebView web;
    NativeCheck nativeCheck;
    AppUpdater updates;

    @Override protected void onResume() {
        super.onResume();
        updates.resume();
    }
    private static final String OPENING = "openingWebView";
    private boolean awaitingPage;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        updates = new AppUpdater(this, workers);
        ScriptSandbox.init(this);
        WebEngine.init(this);
        FrameLayout container = new FrameLayout(this);
        container.setBackgroundColor(getColor(R.color.canvas));
        if (Build.VERSION.SDK_INT >= 35) {
            container.setOnApplyWindowInsetsListener((view, insets) -> {
                android.graphics.Insets gap = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(gap.left, gap.top, gap.right, gap.bottom);
                return WindowInsets.CONSUMED;
            });
        }
        setContentView(container);
        if (getIntent().getBooleanExtra("nativeCheck", false) ||
                getPreferences(MODE_PRIVATE).getBoolean(OPENING, false)) {
            showReload(container);
        } else {
            openPage(container);
        }
    }

    private void pageReady() {
        if (!awaitingPage) return;
        awaitingPage = false;
        getPreferences(MODE_PRIVATE).edit().remove(OPENING).apply();
    }

    @SuppressLint({"SetJavaScriptEnabled", "ApplySharedPref"})
    private void openPage(FrameLayout container) {
        // A native crash during provider startup kills the whole app, before
        // onRenderProcessGone can run. Persist only a bit, never the document.
        awaitingPage = true;
        getPreferences(MODE_PRIVATE).edit().putBoolean(OPENING, true).commit();
        try {
            if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
                showReload(container);
                return;
            }
            web = new WebView(this);
        } catch (RuntimeException | LinkageError e) {
            showReload(container);
            return;
        }
        ScriptSandbox.nativeOnly = WebEngine.nativeOnly = false;
        container.addView(web);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptCookie(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                if (view != web) return true;
                web = null;
                picker = null;
                container.removeView(view);
                container.post(view::destroy);
                if (!isFinishing() && !isDestroyed()) showReload(container);
                return true;
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                return req.isForMainFrame() ||
                        !(ORIGIN + "/static/legado-device.html").equals(req.getUrl().toString());
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest req) {
                return resource(req.getUrl());
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (picker != null) picker.onReceiveValue(null);
                picker = cb;
                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE,
                                params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                try {
                    startActivityForResult(intent, PICK);
                } catch (RuntimeException ex) {
                    picker = null;
                    cb.onReceiveValue(null);
                    notice("无法打开系统文件选择器");
                }
                return true;
            }
        });
        WebViewCompat.addWebMessageListener(web, "Bookforge", Collections.singleton(ORIGIN),
                (view, msg, origin, main, reply) -> {
                    if (view == web && main && ORIGIN.equals(origin.toString())) {
                        pageReady();
                        handle(view, msg.getData(), reply);
                    }
                });
        web.loadUrl(ORIGIN + "/");
    }

    private void showReload(FrameLayout container) {
        if (nativeCheck != null) return;
        ScriptSandbox.nativeOnly = WebEngine.nativeOnly = true;
        nativeCheck = new NativeCheck(this, workers, () -> {
            if (isFinishing() || isDestroyed() || web != null) return;
            nativeCheck = null;
            container.removeAllViews();
            openPage(container);
        });
        container.addView(nativeCheck);
    }

    private WebResourceResponse resource(Uri uri) {
        String path = uri.getPath();
        boolean devicePage = (ORIGIN + "/static/legado-device.html").equals(uri.toString());
        if ("https".equals(uri.getScheme()) && "appassets.androidplatform.net".equals(uri.getAuthority())
                && path != null && (devicePage || path.matches("/(|mobile\\.(js|css)|static/(main\\.js|style\\.css|book\\.svg|hills\\.svg))"))) {
            String name = path.equals("/") ? "static/index.html" : path.substring(1);
            String mime = name.endsWith(".js") ? "application/javascript" :
                    name.endsWith(".css") ? "text/css" : name.endsWith(".svg") ? "image/svg+xml" : "text/html";
            try {
                return new WebResourceResponse(mime, "utf-8", 200, "OK",
                        Collections.singletonMap("Content-Security-Policy",
                            devicePage
                            ? "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                + "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
                            : "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                + "img-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'"),
                        getAssets().open(name));
            } catch (IOException ignored) { }
        }
        return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found",
                Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
    }

    static synchronized Python runtime(android.content.Context context) {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(context));
        return Python.getInstance();
    }

    private void handle(WebView sender, String raw, JavaScriptReplyProxy reply) {
        if (raw == null) return;
        try {
            JSONObject msg = new JSONObject(raw);
            String endpoint = msg.getString("endpoint");
            if (endpoint.equals("helper") || endpoint.equals("export")) {
                save(msg, endpoint.equals("helper"));
                return;
            }
            int id = msg.getInt("id");
            if (endpoint.equals("updates")) {
                updates.show();
                reply.postMessage(new JSONObject().put("id", id).put("result", true).toString());
                return;
            }
            if (endpoint.equals("environment")) {
                android.content.pm.PackageInfo provider = WebView.getCurrentWebViewPackage();
                JSONObject info = new JSONObject()
                        .put("apiLevel", Build.VERSION.SDK_INT)
                        .put("webView", provider == null ? "unknown" : provider.versionName)
                        .put("scriptEngine", ScriptSandbox.provider())
                        .put("sandbox", androidx.javascriptengine.JavaScriptSandbox.isSupported());
                try {
                    info.put("app", getPackageManager().getPackageInfo(getPackageName(), 0).versionName);
                } catch (android.content.pm.PackageManager.NameNotFoundException ignored) {
                    info.put("app", "unknown");
                }
                reply.postMessage(new JSONObject().put("id", id).put("result", info).toString());
                return;
            }
            String payload = msg.getString("payload");
            int maxMiB = endpoint.equals("ng-local") ? 12 : endpoint.equals("legado") ? 8 : 1;
            int maxBytes = maxMiB * 1024 * 1024;
            if (payload.getBytes(StandardCharsets.UTF_8).length > maxBytes) {
                reply.postMessage("{\"id\":" + id + ",\"error\":\"HTTP 413\"}");
                return;
            }
            workers.execute(() -> {
                String response;
                try {
                    String result = runtime(getApplicationContext()).getModule("mobile_engine")
                            .callAttr("dispatch", endpoint, payload).toString();
                    response = "{\"id\":" + id + ",\"result\":" + result + "}";
                } catch (Exception ex) {
                    android.util.Log.w("Bookforge", "Engine error: " + ex.getClass().getSimpleName());
                    response = "{\"id\":" + id + ",\"error\":\"规则处理失败\"}";
                }
                String json = response;
                runOnUiThread(() -> {
                    if (sender == web && !isDestroyed() && !isFinishing()) reply.postMessage(json);
                });
            });
        } catch (JSONException ex) {
            notice("请求格式错误");
        }
    }

    void save(JSONObject msg, boolean helper) throws JSONException {
        if (exportText != null) return;
        String name = helper ? "阅读客户端复检.html" : msg.getString("name");
        if (!helper && !name.toLowerCase(Locale.ROOT).endsWith(".json")) return;
        exportText = helper ? "" : msg.getString("payload");
        exportHelper = helper;
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(helper ? "text/html" : "application/json")
                .putExtra(Intent.EXTRA_TITLE, name);
        try {
            startActivityForResult(intent, SAVE);
        } catch (RuntimeException ex) {
            exportText = null;
            notice("无法打开系统保存窗口");
        }
    }

    private static void addUri(ArrayList<Uri> list, Uri uri) {
        if (uri != null && "content".equals(uri.getScheme()) && !list.contains(uri)) list.add(uri);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        boolean ok = result == RESULT_OK && data != null;
        if (request == NativeCheck.IMPORT && nativeCheck != null) {
            if (ok && data.getData() != null) nativeCheck.read(data.getData());
            return;
        }
        if (request == PICK && picker != null) {
            ArrayList<Uri> uris = new ArrayList<>();
            if (ok) {
                addUri(uris, data.getData());
                ClipData clip = data.getClipData();
                if (clip != null) for (int i = 0; i < clip.getItemCount(); i++)
                    addUri(uris, clip.getItemAt(i).getUri());
            }
            picker.onReceiveValue(uris.isEmpty() ? null : uris.toArray(new Uri[0]));
            picker = null;
        } else if (request == SAVE) {
            String contents = exportText;
            boolean helper = exportHelper;
            exportText = null;
            if (!ok || data.getData() == null) return;
            if (contents == null) {
                notice("应用刚刚重新启动，请重新导出");
                return;
            }
            Uri uri = data.getData();
            if (!"content".equals(uri.getScheme())) return;
            workers.execute(() -> {
                try (OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
                    if (out == null) throw new IOException();
                    if (helper) {
                        try (InputStream in = getAssets().open("static/legado-device.html")) {
                            byte[] buffer = new byte[8192];
                            int n;
                            while ((n = in.read(buffer)) >= 0) out.write(buffer, 0, n);
                        }
                    } else out.write(contents.getBytes(StandardCharsets.UTF_8));
                } catch (IOException | RuntimeException ex) {
                    notice("保存失败，请检查文件位置和可用空间");
                    return;
                }
                notice("已保存到所选位置");
            });
        }
    }

    private void notice(String text) {
        runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_SHORT).show());
    }

    @Override public void onBackPressed() {
        if (nativeCheck != null) { moveTaskToBack(true); return; }
        if (web == null) { super.onBackPressed(); return; }
        web.evaluateJavascript("(() => { const d=document.querySelector('dialog[open]');"
                + "if(d){d.close();return true} if(scrollY>20){scrollTo(0,0);return true} return false })()",
                value -> { if (!"true".equals(value)) moveTaskToBack(true); });
    }

    @Override protected void onDestroy() {
        if (picker != null) picker.onReceiveValue(null);
        if (nativeCheck != null) nativeCheck.stop();
        if (web != null) pageReady();
        workers.shutdownNow();
        if (web != null) {
            ((FrameLayout) web.getParent()).removeView(web);
            web.destroy();
        }
        super.onDestroy();
    }
}
