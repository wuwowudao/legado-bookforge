package io.github.wuwowudao.bookforge;

import android.content.Context;
import android.os.RemoteException;
import androidx.javascriptengine.IsolateStartupParameters;
import androidx.javascriptengine.JavaScriptIsolate;
import androidx.javascriptengine.JavaScriptSandbox;

import java.util.concurrent.ExecutionException;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Rule snippets never run in the UI WebView or receive Android/Python callbacks. */
public final class ScriptSandbox {
    private static final ThreadLocal<String> last = new ThreadLocal<>();
    public static String lastProvider() { return last.get(); }
    private static volatile Context context;
    static volatile boolean nativeOnly;
    // Older AndroidX providers transport strings over the shared Binder buffer.
    // Larger jobs go directly to the isolated socket-based QuickJS service.
    static final int SYSTEM_PROGRAM_LIMIT = 192 * 1024;
    private static volatile Boolean systemReady;
    private static RuleChannel fallback;
    private static JavaScriptSandbox engine;

    static void init(Context app) {
        context = app.getApplicationContext();
        nativeOnly = false;
    }

    public static synchronized String evaluate(String program) throws Exception {
        last.set("未执行");
        boolean small = program.length() <= SYSTEM_PROGRAM_LIMIT;
        if (program.length() > RuleChannel.INPUT_LIMIT)
            throw new IllegalArgumentException("脚本输入过长");
        if (!nativeOnly && small && systemReady == null) {
            try {
                systemReady = JavaScriptSandbox.isSupported();
            } catch (Exception | LinkageError e) {
                systemReady = false;
            }
        }
        if (!nativeOnly && small && Boolean.TRUE.equals(systemReady)) {
            try {
                last.set("WebView");
                return evaluateSystem(program);
            } catch (InterruptedException e) {
                throw e;
            } catch (Exception | LinkageError ex) {
                // Do not repeat a timed-out or invalid script. Only retry a lost
                // transport. Neither process can perform host I/O on its own.
                systemReady = false;
                if (!transportLost(ex)) throw ex;
            }
        }
        if (fallback != null && fallback.disconnected()) {
            fallback.close(context);
            fallback = null;
        }
        if (fallback == null) fallback = new RuleChannel();
        try {
            last.set("QuickJS");
            return fallback.evaluate(context, program);
        } catch (Exception e) {
            fallback.close(context);
            fallback = null;
            throw e;
        }
    }

    static boolean transportLost(Throwable error) {
        if (error instanceof ExecutionException && error.getCause() != null)
            error = error.getCause();
        return error instanceof RemoteException || error instanceof IllegalStateException
                || error instanceof UnsupportedOperationException || error instanceof LinkageError
                || "androidx.javascriptengine.SandboxDeadException".equals(error.getClass().getName());
    }

    static String provider() {
        if (nativeOnly) return "QuickJS";
        if (systemReady == null) return "pending";
        return systemReady ? "WebView" : "QuickJS";
    }

    // A new isolate can still be starting after createIsolate returns. A
    // failed constant probe is safe to route to the fallback because the
    // user's program has not been submitted to the system provider yet.
    static void awaitReady(Future<String> probe) throws InterruptedException {
        try {
            if (!"ready".equals(probe.get(5, TimeUnit.SECONDS)))
                throw new IllegalStateException("系统脚本环境未就绪");
        } catch (TimeoutException | ExecutionException ex) {
            probe.cancel(true);
            throw new IllegalStateException("系统脚本环境启动失败", ex);
        }
    }

    private static String evaluateSystem(String program) throws Exception {
        if (engine == null) {
            Future<JavaScriptSandbox> connecting = JavaScriptSandbox.createConnectedInstanceAsync(context);
            try {
                engine = connecting.get(5, TimeUnit.SECONDS);
            } catch (TimeoutException | ExecutionException ex) {
                throw new IllegalStateException("系统脚本服务连接失败", ex);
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
            awaitReady(js.evaluateJavaScriptAsync("'ready'"));
            return js.evaluateJavaScriptAsync(program).get(1500, TimeUnit.MILLISECONDS);
        } catch (Exception ex) {
            engine.close();
            engine = null;
            throw ex;
        }
    }
}
