package io.github.wuwowudao.bookforge;

import android.content.Context;
import android.graphics.Bitmap;
import android.os.Handler;
import android.os.Looper;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;
import org.json.JSONTokener;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** 一次性 WebView。加载、脚本回调和释放都在主线程完成。 */
public final class WebEngine {
    private static volatile Context context;
    static volatile boolean nativeOnly;

    static void init(Context app) {
        context = app.getApplicationContext();
        nativeOnly = false;
    }

    public static String fetch(String url, int waitMs, String script) throws Exception {
        return renderResponse(url, waitMs, script, null);
    }

    public static String renderResponse(String url, int waitMs, String script, String html) throws Exception {
        return render(url, waitMs, script, html, 35000);
    }

    static String render(String url, int waitMs, String script, String html, int timeoutMs) throws Exception {
        if (nativeOnly) throw new IllegalStateException("WebView unavailable in native mode");
        if (context == null || Looper.myLooper() == Looper.getMainLooper()) {
            throw new IllegalStateException("请在初始化后通过工作线程渲染");
        }
        Render job = new Render();
        job.deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(Math.max(0, timeoutMs));
        job.main.post(() -> job.start(url, waitMs, script, html));
        try {
            if (!job.done.await(timeoutMs, TimeUnit.MILLISECONDS)) {
                if (job.httpError != 0) throw new IllegalStateException("HTTP " + job.httpError);
                throw new TimeoutException("WebView render timed out");
            }
            if (job.failure != null) throw job.failure;
            return job.value;
        } finally {
            // Also runs on timeout and worker interruption. Never destroy a view
            // inside its own WebViewClient or evaluateJavascript callback.
            job.closed = true;
            job.main.post(job::release);
        }
    }

    static final class Render extends WebViewClient {
        final Handler main = new Handler(Looper.getMainLooper());
        final CountDownLatch done = new CountDownLatch(1);
        volatile boolean closed;
        Exception failure;
        String value = "";
        WebView view;
        String code;
        int delay;
        volatile long deadline;
        volatile int httpError;
        boolean evaluating;
        boolean rendererGone;
        final Runnable extract = this::evaluate;

        void start(String url, int waitMs, String script, String html) {
            if (closed) return;
            try {
                code = script == null || script.trim().isEmpty()
                        ? "document.documentElement.outerHTML" : script;
                delay = Math.max(0, waitMs);
                view = new WebView(context);
                WebSettings settings = view.getSettings();
                settings.setJavaScriptEnabled(true);
                settings.setAllowFileAccess(false);
                settings.setAllowContentAccess(false);
                settings.setDomStorageEnabled(html == null);
                if (html != null) settings.setBlockNetworkLoads(true);
                settings.setBlockNetworkImage(true);
                view.setWebViewClient(this);
                if (html == null) view.loadUrl(url);
                else view.loadDataWithBaseURL(url, html, "text/html", "UTF-8", null);
            } catch (Exception e) {
                finish(e);
            }
        }

        @Override public boolean onRenderProcessGone(WebView target, RenderProcessGoneDetail detail) {
            rendererGone = true;
            finish(new IllegalStateException("WebView 渲染进程已退出"));
            return true;
        }

        @Override public void onPageStarted(WebView target, String url, Bitmap favicon) {
            if (closed) return;
            httpError = 0;
        }

        @Override public void onPageFinished(WebView target, String address) {
            if (closed || evaluating) return;
            main.removeCallbacks(extract);
            main.postDelayed(extract, delay);
        }

        @Override public void onReceivedError(WebView target, WebResourceRequest req, WebResourceError error) {
            if (!req.isForMainFrame()) return;
            finish(error.getErrorCode() == ERROR_TIMEOUT
                    ? new TimeoutException("WebView render timed out")
                    : new IllegalStateException("WebView 页面加载失败"));
        }

        @Override public void onReceivedHttpError(WebView target, WebResourceRequest req, WebResourceResponse res) {
            // Challenge pages (for example Cloudflare's 403 + JS check) still need
            // the WebView to render and reload. Remember the code for failure.
            if (req.isForMainFrame()) httpError = res.getStatusCode();
        }

        void evaluate() {
            if (closed || evaluating) return;
            evaluating = true;
            try {
                view.evaluateJavascript(code, raw -> {
                    if (closed) return;
                    try {
                        Object parsed = raw == null ? null : new JSONTokener(raw).nextValue();
                        if (parsed == null || parsed == JSONObject.NULL) {
                            // Legado runs a script again in the same WebView while it
                            // returns null (waiting for content or a challenge reload).
                            if (deadline - System.nanoTime() > 250_000_000L) {
                                evaluating = false;
                                main.removeCallbacks(extract);
                                main.postDelayed(extract, 150);
                                return;
                            }
                            if (httpError != 0) {
                                finish(new IllegalStateException("HTTP " + httpError));
                            } else {
                                value = "";
                                finish(null);
                            }
                            return;
                        }
                        if (httpError != 0) {
                            finish(new IllegalStateException("HTTP " + httpError));
                            return;
                        }
                        value = String.valueOf(parsed);
                        finish(null);
                    } catch (Exception e) {
                        finish(e);
                    }
                });
            } catch (Exception e) {
                finish(e);
            }
        }

        void finish(Exception e) {
            if (closed) return;
            closed = true;
            failure = e;
            done.countDown();
        }

        void release() {
            main.removeCallbacks(extract);
            if (view != null) {
                if (!rendererGone) view.stopLoading();
                view.destroy();
                view = null;
            }
        }
    }
}
