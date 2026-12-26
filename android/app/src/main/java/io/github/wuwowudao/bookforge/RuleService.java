package io.github.wuwowudao.bookforge;

import android.app.Service;
import android.content.Intent;
import android.os.IBinder;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;

import com.dokar.quickjs.QuickJs;
import kotlin.coroutines.EmptyCoroutineContext;
import kotlinx.coroutines.BuildersKt;
import kotlinx.coroutines.Dispatchers;

import java.util.concurrent.TimeUnit;

/** Runs under an isolated UID. No app storage, network, modules or Java bindings. */
public final class RuleService extends Service {
    private final IRuleService.Stub binder = new IRuleService.Stub() {
        @Override public void evaluate(ParcelFileDescriptor channel) {
            try (ParcelFileDescriptor socket = channel) {
                String program = RuleChannel.read(socket, RuleChannel.INPUT_LIMIT);
                try (QuickJs runtime = QuickJs.Companion.create(Dispatchers.getDefault())) {
                    runtime.setMemoryLimit(48L * 1024 * 1024);
                    runtime.setMaxStackSize(512L * 1024);
                    long end = SystemClock.elapsedRealtimeNanos() + TimeUnit.MILLISECONDS.toNanos(1500);
                    runtime.setEvaluationTimeoutMillis(1500);
                    // JVM entry used by Kotlin's inline evaluate<T>. Keep the runtime
                    // version pinned and exercise the actual JS worker in MobileTest.
                    Object result = BuildersKt.runBlocking(EmptyCoroutineContext.INSTANCE,
                            (scope, continuation) -> runtime.evaluateInternal(
                                    program, "rule.js", false, continuation));
                    if (result instanceof String && SystemClock.elapsedRealtimeNanos() < end) {
                        RuleChannel.write(socket, (String) result, RuleChannel.OUTPUT_LIMIT);
                    }
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (Exception | LinkageError ignored) {
                // EOF signals failure. Never send script text or a native trace back.
            }
        }
    };

    @Override public IBinder onBind(Intent intent) {
        return binder;
    }
}
