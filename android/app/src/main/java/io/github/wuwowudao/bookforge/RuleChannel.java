package io.github.wuwowudao.bookforge;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.os.IBinder;
import android.os.ParcelFileDescriptor;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructTimeval;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** App side of the fallback sandbox. ScriptSandbox serializes access. */
final class RuleChannel implements ServiceConnection {
    static final int INPUT_LIMIT = 16 * 1024 * 1024;
    static final int OUTPUT_LIMIT = 4 * 1024 * 1024;
    private final CountDownLatch ready = new CountDownLatch(1);
    private volatile IRuleService worker;
    private boolean bound;

    @Override public void onServiceConnected(ComponentName name, IBinder binder) {
        worker = IRuleService.Stub.asInterface(binder);
        ready.countDown();
    }

    @Override public void onServiceDisconnected(ComponentName name) {
        worker = null;
        ready.countDown();
    }

    @Override public void onBindingDied(ComponentName name) {
        onServiceDisconnected(name);
    }

    @Override public void onNullBinding(ComponentName name) {
        onServiceDisconnected(name);
    }

    boolean disconnected() {
        return bound && ready.getCount() == 0 && worker == null;
    }

    void close(Context context) {
        if (bound) context.unbindService(this);
        bound = false;
    }

    String evaluate(Context context, String program) throws Exception {
        if (!bound) {
            Intent intent = new Intent(context, RuleService.class);
            bound = context.bindService(intent, this, Context.BIND_AUTO_CREATE);
            if (!bound) throw new IOException("无法启动隔离进程");
        }
        // A cold isolated process may take several seconds to attach while
        // Android finishes booting. The execution and socket limits below
        // are independent of this one-time startup deadline.
        if (!ready.await(12, TimeUnit.SECONDS)) throw new TimeoutException();
        IRuleService service = worker;
        if (service == null) throw new IOException("隔离进程已退出");
        // Keep large inputs out of Binder's shared transaction buffer.
        ParcelFileDescriptor[] ends = ParcelFileDescriptor.createSocketPair();
        try (ParcelFileDescriptor socket = ends[0]) {
            try (ParcelFileDescriptor remote = ends[1]) {
                service.evaluate(remote);
            }
            StructTimeval limit = StructTimeval.fromMillis(5000);
            Os.setsockoptTimeval(socket.getFileDescriptor(), OsConstants.SOL_SOCKET, OsConstants.SO_SNDTIMEO, limit);
            Os.setsockoptTimeval(socket.getFileDescriptor(), OsConstants.SOL_SOCKET, OsConstants.SO_RCVTIMEO, limit);
            write(socket, program, INPUT_LIMIT);
            return read(socket, OUTPUT_LIMIT);
        }
    }

    static String read(ParcelFileDescriptor socket, int limit) throws IOException {
        DataInputStream in = new DataInputStream(new FileInputStream(socket.getFileDescriptor()));
        int size = in.readInt();
        if (size < 0 || size > limit) throw new IOException("脚本数据超过上限");
        byte[] bytes = new byte[size];
        in.readFully(bytes);
        return new String(bytes, StandardCharsets.UTF_8);
    }

    static void write(ParcelFileDescriptor socket, String value, int limit) throws IOException {
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        if (bytes.length > limit) throw new IOException("脚本数据超过上限");
        DataOutputStream out = new DataOutputStream(new FileOutputStream(socket.getFileDescriptor()));
        out.writeInt(bytes.length);
        out.write(bytes);
        out.flush();
    }
}
