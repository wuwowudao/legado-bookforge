package io.github.wuwowudao.bookforge;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONTokener;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** 一次性 WebView：渲染页面后回传 DOM 或执行一段脚本的结果，不与 Python 共享对象。 */
public final class WebEngine {
    private static Context context;

    static synchronized void init(Context app) {
        context = app.getApplicationContext();
    }

    public static String fetch(String url, int waitMs, String script) throws Exception {
        if (context == null) {
            throw new IllegalStateException("WebEngine 尚未初始化");
        }
        final CountDownLatch done = new CountDownLatch(1);
        final AtomicReference<String> result = new AtomicReference<>();
        final AtomicReference<Throwable> failure = new AtomicReference<>();
        final Handler main = new Handler(Looper.getMainLooper());
        main.post(() -> {
            final WebView view;
            try {
                view = new WebView(context);
            } catch (Throwable error) {
                failure.set(error);
                done.countDown();
                return;
            }
            try {
                WebSettings settings = view.getSettings();
                settings.setJavaScriptEnabled(true);
                settings.setDomStorageEnabled(true);
                settings.setBlockNetworkImage(true);
                final Runnable[] extract = new Runnable[1];
                view.setWebViewClient(new WebViewClient() {
                    @Override
                    public void onPageFinished(WebView target, String address) {
                        main.postDelayed(extract[0], Math.max(0, waitMs));
                    }
                });
                extract[0] = () -> {
                    String code = script == null || script.trim().isEmpty()
                            ? "document.documentElement.outerHTML"
                            : script;
                    try {
                        view.evaluateJavascript(code, value -> {
                            try {
                                Object parsed = value == null ? null : new JSONTokener(value).nextValue();
                                result.set(parsed == null ? "" : String.valueOf(parsed));
                            } catch (Throwable error) {
                                failure.set(error);
                            }
                            done.countDown();
                            view.post(view::destroy);
                        });
                    } catch (Throwable error) {
                        failure.set(error);
                        done.countDown();
                        view.post(view::destroy);
                    }
                };
                view.loadUrl(url);
            } catch (Throwable error) {
                failure.set(error);
                done.countDown();
                view.post(view::destroy);
            }
        });
        if (!done.await(25, TimeUnit.SECONDS)) {
            main.post(() -> {
                // 超时后不再等待，交给进程回收。
            });
            throw new IllegalStateException("WebView 渲染超时");
        }
        if (failure.get() != null) {
            throw new IllegalStateException(String.valueOf(failure.get()));
        }
        String value = result.get();
        return value == null ? "" : value;
    }
}
