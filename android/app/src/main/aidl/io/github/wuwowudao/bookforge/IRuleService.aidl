package io.github.wuwowudao.bookforge;

import android.os.ParcelFileDescriptor;

// Only one bounded UTF-8 program and reply per socket, never app callbacks.
oneway interface IRuleService {
    void evaluate(in ParcelFileDescriptor channel);
}
