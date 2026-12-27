package io.github.wuwowudao.bookforge;

import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.ProgressBar;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.json.JSONTokener;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;

/** A local check remains available even when loading the WebView provider crashes the app. */
final class NativeCheck extends LinearLayout {
    static final int IMPORT = 13;
    private static final int TEAL = 0xff0b665b, INK = 0xff193b38, GRAY = 0xff526966;
    private final MainActivity activity;
    private final ExecutorService workers;
    private final ArrayList<Row> rows = new ArrayList<>();
    private final Adapter adapter = new Adapter();
    private final TextView summary, hint;
    private final EditText key;
    private final Button load, run, retry, reload, export;
    private final ProgressBar progress;
    private volatile boolean cancelled;
    private boolean busy, reading;
    private int done, passed, failed, incomplete;

    static final class Row {
        final JSONObject source;
        final int index;
        String status = "pending", detail = "尚未检验";
        boolean queued;
        String passedModes = "";
        Row(int index, JSONObject source) { this.index = index; this.source = source; }
        boolean pending() { return queued || "pending".equals(status); }
        boolean exportable() { return !queued && "passed".equals(status); }
        boolean issue() { return !queued && ("failed".equals(status) || "unsupported".equals(status)); }
        void finish(String status, String detail, String passedModes) {
            this.status = status;
            this.detail = detail;
            this.passedModes = passedModes;
            queued = false;
        }
        String name() {
            return source.optString("bookSourceName", "").trim().isEmpty()
                    ? "未命名书源" : source.optString("bookSourceName");
        }
        String label() {
            String prefix = queued ? "上次" : "";
            switch (status) {
                case "passed": return prefix + "通过";
                case "failed": return prefix + "未通过";
                case "unsupported": return prefix + "未完成";
                default: return "待检验";
            }
        }
        String title() {
            return label() + (passedModes.isEmpty() ? "" : "（" + passedModes + "通过）");
        }
    }

    NativeCheck(MainActivity activity, ExecutorService workers, Runnable reopen) {
        super(activity);
        this.activity = activity;
        this.workers = workers;
        setOrientation(VERTICAL);
        setBackgroundColor(0xfff5f8f6);
        setPadding(dp(16), dp(12), dp(16), dp(8));

        LinearLayout top = bar();
        TextView title = label("原生直检", 22, INK);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        top.addView(title, new LayoutParams(0, -2, 1));
        reload = button(top, "重新加载", false, v -> confirm(reopen));
        reload.setTag("reloadPage");
        addView(label("这里可直接检验书源。若完整界面打不开，请更新系统 WebView 后重新加载。", 14, GRAY));
        key = new EditText(activity);
        key.setSingleLine();
        key.setHint("搜索关键词（可选）");
        key.setTextSize(15);
        key.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(120)});
        addView(key, new LayoutParams(-1,dp(48)));

        LinearLayout primary = bar();
        load = button(primary, "导入 JSON", false, v -> confirm(this::pick));
        run = button(primary, "开始直检", true, v -> {
            if (busy) stop();
            else if (done > 0 && done < rows.size()) {
                ArrayList<Row> remaining = new ArrayList<>();
                for (Row row : rows) if (row.pending()) remaining.add(row);
                start(remaining);
            } else start(new ArrayList<>(rows));
        });
        run.setTag("nativeRun");
        summary = label("", 15, INK);
        summary.setTag("nativeSummary");
        summary.setPadding(0,dp(10),0,dp(6));
        addView(summary);
        progress = new ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal);
        addView(progress, new LayoutParams(-1,dp(6)));
        hint = label("导入后点击开始，按原顺序逐条检验。", 13, GRAY);
        hint.setMaxLines(2);
        hint.setEllipsize(TextUtils.TruncateAt.END);
        hint.setPadding(0,dp(6),0,dp(6));
        addView(hint);
        ListView list = new ListView(activity);
        list.setTag("nativeList");
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, v, position, id) -> details(rows.get(position)));
        addView(list, new LayoutParams(-1,0,1));
        LinearLayout bottom = bar();
        retry = button(bottom, "仅复测异常", false, v -> {
            ArrayList<Row> issues = new ArrayList<>();
            for (Row row : rows) if (row.issue()) issues.add(row);
            start(issues);
        });
        retry.setTag("nativeRetry");
        export = button(bottom, "导出通过项", false, v -> save());
        export.setTag("nativeExport");
        refresh();
    }

    private int dp(int n) { return Math.round(getResources().getDisplayMetrics().density * n); }

    private TextView label(String text, int size, int color) {
        TextView v = new TextView(activity);
        v.setText(text);
        v.setTextSize(size);
        v.setTextColor(color);
        return v;
    }

    private LinearLayout bar() {
        LinearLayout line = new LinearLayout(activity);
        line.setGravity(Gravity.CENTER_VERTICAL);
        addView(line, new LayoutParams(-1, -2));
        return line;
    }

    private Button button(LinearLayout line, String text, boolean accent, OnClickListener action) {
        Button b = new Button(activity);
        b.setAllCaps(false);
        b.setText(text);
        b.setTextSize(15);
        b.setTextColor(accent ? 0xffffffff : TEAL);
        b.setOnClickListener(action);
        b.setPadding(dp(5),0,dp(5),0);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(accent ? TEAL : 0xffe0eee9);
        bg.setCornerRadius(dp(10));
        b.setBackground(bg);
        LayoutParams lp = new LayoutParams(0,dp(48),1);
        lp.setMargins(dp(3),dp(5),dp(3),dp(5));
        line.addView(b,lp);
        return b;
    }

    private void confirm(Runnable action) {
        if (rows.isEmpty()) { action.run(); return; }
        new AlertDialog.Builder(activity).setMessage("继续后将离开本批检验，未保存的结果会丢失。")
                .setNegativeButton("取消", null).setPositiveButton("继续", (d,w) -> action.run()).show();
    }

    private void pick() {
        try {
            activity.startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), IMPORT);
        } catch (RuntimeException e) { hint.setText("无法打开系统文件选择器"); }
    }

    void read(Uri uri) {
        if (busy || reading || !"content".equals(uri.getScheme())) return;
        reading = true;
        refresh();
        hint.setText("正在读取书源文件…");
        workers.execute(() -> {
            try (InputStream in = activity.getContentResolver().openInputStream(uri);
                 ByteArrayOutputStream buf = new ByteArrayOutputStream()) {
                if (in == null) throw new IOException();
                byte[] bytes = new byte[16384];
                int n;
                while ((n = in.read(bytes)) >= 0) {
                    if (buf.size() + n > 12 * 1024 * 1024) throw new IOException();
                    buf.write(bytes, 0, n);
                }
                List<Row> parsed = parse(buf.toString("UTF-8"));
                post(() -> loaded(parsed));
            } catch (IOException | JSONException | RuntimeException | StackOverflowError ex) {
                post(() -> {
                    reading = false;
                    refresh();
                    hint.setText("导入失败。请使用 12 MiB 以内且不超过 1 万条的 UTF-8 书源 JSON。原列表已保留。");
                });
            }
        });
    }

    static List<Row> parse(String raw) throws JSONException {
        JSONTokener parser = new JSONTokener(raw.trim());
        Object obj = parser.nextValue();
        if (parser.nextClean() != 0) throw new JSONException("invalid JSON");
        if (obj instanceof JSONObject && ((JSONObject) obj).has("sources"))
            obj = ((JSONObject) obj).getJSONArray("sources");
        JSONArray list = obj instanceof JSONArray ? (JSONArray) obj : new JSONArray().put(obj);
        if (list.length() > 10000) throw new JSONException("too many entries");
        List<Row> result = new ArrayList<>();
        for (int i = 0; i < list.length(); i++) {
            JSONObject item = list.optJSONObject(i);
            if (item != null && item.opt("bookSourceUrl") instanceof String
                    && !item.optString("bookSourceUrl").trim().isEmpty())
                result.add(new Row(i+1,item));
        }
        if (result.isEmpty()) throw new JSONException("no sources");
        return result;
    }

    void loaded(List<Row> parsed) {
        reading = false;
        rows.clear();
        rows.addAll(parsed);
        hint.setText("已导入 " + rows.size() + " 条。点击列表可查看详情或单条直检。");
        refresh();
    }

    private void details(Row row) {
        AlertDialog.Builder dialog = new AlertDialog.Builder(activity)
                .setTitle("#" + row.index + "  " + row.name()).setMessage(row.title()
                        + (row.queued && !"pending".equals(row.status)
                            ? " · 待复测，旧结果不计入本轮或导出" : "") + "\n\n" + row.detail)
                .setNegativeButton("关闭", null);
        if (!busy && !reading) dialog.setPositiveButton("单条直检", (d,w) ->
                start(java.util.Collections.singletonList(row)));
        dialog.show();
    }

    private void start(List<Row> selected) {
        if (busy || reading || selected.isEmpty()) return;
        cancelled = false;
        busy = true;
        String word = key.getText().toString().trim();
        // Keep the previous evidence visible until a new result replaces it.
        for (Row r : selected) r.queued = true;
        refresh();
        workers.execute(() -> {
            for (Row r : selected) {
                if (cancelled || Thread.currentThread().isInterrupted()) break;
                post(() -> hint.setText("正在检验 #" + r.index + "  " + r.name()));
                try {
                    String text = MainActivity.runtime(activity.getApplicationContext()).getModule("native_check")
                            .callAttr("direct", r.source.toString(), word).toString();
                    JSONObject result = new JSONObject(text);
                    String status = result.getString("status");
                    String detail = describe(result);
                    String modes = result.optString("passedModes");
                    post(() -> apply(r, status, detail, modes));
                } catch (JSONException | RuntimeException e) {
                    post(() -> apply(r, "unsupported", "本机引擎未能完成此项，请检查规则或文件大小。", ""));
                }
            }
            post(() -> {
                busy = false;
                hint.setText(cancelled ? "已停止，未检验的条目保留在列表中。" : "检验结束。点击单条可查看每一步的结果。");
                refresh();
            });
        });
    }

    private static String describe(JSONObject result) throws JSONException {
        StringBuilder text = new StringBuilder();
        JSONArray steps = result.getJSONArray("steps");
        for (int i=0; i<steps.length(); i++) {
            JSONObject s = steps.getJSONObject(i);
            String stage = s.optString("stage"), mode = s.optString("mode");
            if (!mode.isEmpty() && !mode.equals(stage)) text.append(mode).append(" · ");
            text.append(stage).append("　").append(s.optString("error",s.optString("note","通过"))).append("\n");
        }
        return text.length() == 0 ? result.optString("error", "没有可用步骤") : text.toString().trim();
    }

    private void apply(Row row, String status, String detail, String passedModes) {
        row.finish(status, detail, passedModes);
        refresh();
    }

    void stop() {
        cancelled = true;
        if (busy) { hint.setText("当前书源结束后停止"); run.setEnabled(false); }
    }

    private void save() {
        JSONArray data = new JSONArray();
        for (Row row : rows) if (row.exportable()) data.put(row.source);
        if (data.length() == 0) return;
        try {
            activity.save(new JSONObject().put("name","直检通过-" + data.length() + ".json")
                    .put("payload",data.toString()),false);
        } catch (JSONException ex) { hint.setText("无法生成导出文件"); }
    }

    private void enable(Button b, boolean active) {
        b.setEnabled(active);
        b.setAlpha(active ? 1f : 0.5f);
    }

    private void refresh() {
        done = passed = failed = incomplete = 0;
        for (Row row : rows) {
            if (row.pending()) continue;
            if ("passed".equals(row.status)) passed++;
            else if ("failed".equals(row.status)) failed++;
            else if ("unsupported".equals(row.status)) incomplete++;
        }
        done = passed + failed + incomplete;
        summary.setText(done + " / " + rows.size() + "　通过 " + passed + "　未通过 " + failed + "　未完成 " + incomplete);
        progress.setMax(Math.max(1,rows.size()));
        progress.setProgress(done);
        boolean idle = !reading && !busy;
        enable(load,idle);
        enable(reload,idle);
        enable(retry,idle && failed + incomplete > 0);
        enable(export,idle && passed > 0);
        enable(run,!reading && !rows.isEmpty() && !(busy && cancelled));
        key.setEnabled(idle);
        run.setText(busy ? "停止" : done == 0 ? "开始直检" :
                done < rows.size() ? "继续直检" : "重新直检");
        adapter.notifyDataSetChanged();
    }

    private final class Adapter extends BaseAdapter {
        @Override public int getCount() { return rows.size(); }
        @Override public Row getItem(int position) { return rows.get(position); }
        @Override public long getItemId(int position) { return rows.get(position).index; }
        @Override public View getView(int pos, View recycled, ViewGroup parent) {
            Row r = getItem(pos);
            TextView v = recycled == null ? label("",15,INK) : (TextView) recycled;
            v.setPadding(dp(6),dp(14),dp(6),dp(14));
            v.setTextColor(r.pending() ? GRAY : "passed".equals(r.status) ? TEAL : "failed".equals(r.status) ? 0xff923b22 : INK);
            v.setMaxLines(2);
            v.setEllipsize(TextUtils.TruncateAt.END);
            v.setText("#" + r.index + "　" + r.title() + "　" + r.name());
            return v;
        }
    }
}
