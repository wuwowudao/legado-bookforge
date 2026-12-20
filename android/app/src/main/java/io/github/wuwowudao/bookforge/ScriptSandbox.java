package io.github.wuwowudao.bookforge;

import android.content.Context;
import androidx.javascriptengine.IsolateStartupParameters;
import androidx.javascriptengine.JavaScriptIsolate;
import androidx.javascriptengine.JavaScriptSandbox;

import java.util.concurrent.TimeUnit;

/** Rule snippets never run in the UI WebView or receive Android/Python callbacks. */
public final class ScriptSandbox {
    private static Context context;
    private static JavaScriptSandbox engine;

    static synchronized void init(Context app) {
        context = app.getApplicationContext();
    }

    public static synchronized String evaluate(String program) throws Exception {
        if (!JavaScriptSandbox.isSupported()) throw new IllegalStateException();
        if (engine == null) {
            engine = JavaScriptSandbox.createConnectedInstanceAsync(context)
                    .get(5, TimeUnit.SECONDS);
        }
        if (!engine.isFeatureSupported(JavaScriptSandbox.JS_FEATURE_ISOLATE_TERMINATION)
                || !engine.isFeatureSupported(JavaScriptSandbox.JS_FEATURE_ISOLATE_MAX_HEAP_SIZE)) {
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
