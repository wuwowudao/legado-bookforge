package io.github.wuwowudao.bookforge;

import android.content.Context;
import androidx.javascriptengine.IsolateStartupParameters;
import androidx.javascriptengine.JavaScriptIsolate;
import androidx.javascriptengine.JavaScriptSandbox;

import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

/** Rule snippets never run in the UI WebView or receive Android/Python callbacks. */
public final class ScriptSandbox {
    private static volatile Context context;
    private static volatile Boolean systemReady;
    private static RuleChannel fallback;
    private static JavaScriptSandbox engine;

    static void init(Context app) {
        context = app.getApplicationContext();
    }

    public static synchronized String evaluate(String program) throws Exception {
        if (systemReady == null) {
            try {
                // A provider may advertise support and crash on the very first evaluation.
                systemReady = JavaScriptSandbox.isSupported() && "ready".equals(evaluateSystem("'ready'"));
            } catch (InterruptedException e) {
                throw e;
            } catch (Exception | LinkageError e) {
                systemReady = false;
            }
        }
        // Never replay user code on another engine after a script error or timeout.
        if (systemReady) return evaluateSystem(program);
        if (fallback == null) fallback = new RuleChannel();
        try {
            return fallback.evaluate(context, program);
        } catch (Exception e) {
            fallback.close(context);
            fallback = null;
            throw e;
        }
    }

    static String provider() {
        if (systemReady == null) return "pending";
        return systemReady ? "WebView" : "QuickJS";
    }

    private static String evaluateSystem(String program) throws Exception {
        if (engine == null) {
            Future<JavaScriptSandbox> connecting = JavaScriptSandbox.createConnectedInstanceAsync(context);
            try {
                engine = connecting.get(5, TimeUnit.SECONDS);
            } finally {
                if (engine == null) connecting.cancel(true);
            }
        }
        if (!engine.isFeatureSupported(JavaScriptSandbox.JS_FEATURE_ISOLATE_TERMINATION)
                || !engine.isFeatureSupported(JavaScriptSandbox.JS_FEATURE_ISOLATE_MAX_HEAP_SIZE)) {
            engine.close();
            engine = null;
            throw new UnsupportedOperationException();
        }
        IsolateStartupParameters params = new IsolateStartupParameters();
        params.setMaxHeapSizeBytes(48L * 1024 * 1024);
        params.setMaxEvaluationReturnSizeBytes(4 * 1024 * 1024);
        try (JavaScriptIsolate js = engine.createIsolate(params)) {
            return js.evaluateJavaScriptAsync(program).get(1500, TimeUnit.MILLISECONDS);
        } catch (Exception ex) {
            engine.close();
            engine = null;
            throw ex;
        }
    }
}
