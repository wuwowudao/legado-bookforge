package io.github.wuwowudao.bookforge;

import android.net.DnsResolver;
import android.os.Build;
import android.os.CancellationSignal;

import java.net.InetAddress;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Resolve on the app's default network. Do not bind to, or request, another network. */
public final class PhoneNetwork {
    private PhoneNetwork() {}

    public static String[] lookup(String host, int timeoutMs) {
        if (timeoutMs <= 0) return new String[0];
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            return Fresh.query(host, timeoutMs);
        }
        return Legacy.query(host, timeoutMs);
    }

    // Isolate references to the API 29 resolver from older Android class loaders.
    @android.annotation.TargetApi(29)
    private static final class Fresh {
        static String[] query(String host, int timeoutMs) {
            CompletableFuture<List<InetAddress>> result = new CompletableFuture<>();
            CancellationSignal cancel = new CancellationSignal();
            try {
                // null is the caller's current default network, including the active VPN.
                DnsResolver.getInstance().query(null, host,
                        DnsResolver.FLAG_NO_CACHE_LOOKUP | DnsResolver.FLAG_NO_CACHE_STORE,
                        Runnable::run, cancel, new DnsResolver.Callback<List<InetAddress>>() {
                            @Override public void onAnswer(List<InetAddress> addresses, int rcode) {
                                result.complete(rcode == 0 ? addresses : java.util.Collections.emptyList());
                            }
                            @Override public void onError(DnsResolver.DnsException error) {
                                result.completeExceptionally(error);
                            }
                        });
                return result.get(timeoutMs, TimeUnit.MILLISECONDS).stream()
                        .map(InetAddress::getHostAddress).toArray(String[]::new);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            } catch (ExecutionException | TimeoutException | RuntimeException ignored) {
                // A missing answer is a network outcome, never proof of a broken rule.
            } finally {
                if (!result.isDone()) cancel.cancel();
            }
            return new String[0];
        }
    }

    private static final class Legacy {
        // Android 8/9 have no public cache-control flags. Bound blocking system calls
        // and reject excess work instead of queuing lookups past their deadlines.
        private static final java.util.concurrent.ExecutorService workers =
            new java.util.concurrent.ThreadPoolExecutor(0, 4, 15, TimeUnit.SECONDS,
                    new java.util.concurrent.SynchronousQueue<>());
        static String[] query(String host, int timeoutMs) {
            java.util.concurrent.Future<InetAddress[]> pending = null;
            try {
                pending = workers.submit(() -> InetAddress.getAllByName(host));
                return java.util.Arrays.stream(pending.get(timeoutMs, TimeUnit.MILLISECONDS))
                        .map(InetAddress::getHostAddress).toArray(String[]::new);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            } catch (ExecutionException | TimeoutException | RuntimeException ignored) {
            } finally {
                if (pending != null) pending.cancel(true);
            }
            return new String[0];
        }
    }
}
