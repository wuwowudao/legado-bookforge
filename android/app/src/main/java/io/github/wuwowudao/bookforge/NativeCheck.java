package io.github.wuwowudao.bookforge;

import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.RippleDrawable;
import android.content.res.ColorStateList;
import android.widget.ImageView;
import android.text.SpannableString;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.net.Uri;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.CheckBox;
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
    private final int link, ink, muted, panel;
    private final MainActivity activity;
    private final ExecutorService workers;
    private final ArrayList<Row> rows = new ArrayList<>();
    private final Adapter adapter = new Adapter();
    private final TextView summary, hint;
    private final EditText key;
    private final CheckBox publicDns;
    private final Button load, run, retry, reload, export, probe;
    private final ProgressBar progress;
    private volatile boolean cancelled;
    private boolean busy, reading;
    private int done, passed, failed, incomplete;

    static final class Row {
        final JSONObject source;
        final int index;
        String status = "pending", detail = "尚未检验";
        boolean queued, networkOnly;
        String fault = "";
        String passedModes = "";
        Row(int index, JSONObject source) { this.index = index; this.source = source; }
        boolean pending() { return queued || "pending".equals(status); }
        boolean exportable() { return !queued && "passed".equals(status); }
        boolean issue() { return !queued && ("failed".equals(status) || "unsupported".equals(status)); }
        void finish(String status, String detail, String passedModes) {
            this.status = status;
            networkOnly = false;
            fault = "";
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
            switch (fault) {
                case "network": return prefix + "网络异常";
                case "site": return prefix + "网站访问异常";
                case "auth": return prefix + "需要验证";
                case "engine": return prefix + "工坊兼容性问题";
                case "rule": return prefix + "书源规则失效";
                case "limit": return prefix + "本次请求已达上限";
                case "unknown": return prefix + "暂无法判定";
            }
            if (networkOnly) return prefix + "网络待复测";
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
        ink = activity.getColor(R.color.ink);
        muted = activity.getColor(R.color.muted);
        link = activity.getColor(R.color.link);
        panel = activity.getColor(R.color.panel);
        setBackgroundColor(activity.getColor(R.color.canvas));
        setPadding(dp(16), dp(12), dp(16), dp(8));

        LinearLayout top = bar();
        TextView title = label("原生直检", 25, ink);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        top.addView(title, new LayoutParams(0, -2, 1));
        reload = button(top, "重新加载", false, v -> confirm(reopen));
        reload.setTag("reloadPage");
        TextView subtitle = label("导入书源，分别检验搜索和发现入口。完整界面无法打开时，请更新系统 WebView。", 13, muted);
        subtitle.setPadding(dp(2), dp(5), dp(2), dp(13));
        addView(subtitle);
        key = new EditText(activity);
        key.setSingleLine();
        key.setHint("搜索关键词（可选）");
        key.setTextSize(15);
        key.setBackground(rounded(panel, 15));
        key.setPadding(dp(15), 0, dp(15), 0);
        key.setTextColor(ink);
        key.setHintTextColor(muted);
        key.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_DONE);
        key.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(120)});
        addView(key, new LayoutParams(-1,dp(48)));

        publicDns = new CheckBox(activity);
        publicDns.setTag("nativeDns");
        publicDns.setText("手机重查失败后用备用 DNS\n119.29.29.29（明文） → 223.5.5.5（HTTPS）");
        publicDns.setTextColor(muted);
        publicDns.setTextSize(12);
        publicDns.setChecked(activity.getPreferences(0).getBoolean("phoneDnsPair", false));
        publicDns.setOnCheckedChangeListener((button, checked) ->
                activity.getPreferences(0).edit().putBoolean("phoneDnsPair", checked).apply());
        addView(publicDns);
        LinearLayout networkBar = bar();
        button(networkBar, "检查更新", false, v -> activity.updates.show());
        probe = button(networkBar, "检测当前网络", false, v -> testNetwork());
        probe.setTag("networkProbe");
        LinearLayout primary = bar();
        primary.setPadding(0,dp(7),0,0);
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
        summary = label("", 14, ink);
        summary.setTag("nativeSummary");
        summary.setPadding(0,dp(10),0,dp(6));
        addView(summary);
        progress = new ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal);
        addView(progress, new LayoutParams(-1,dp(6)));
        hint = label("直检使用当前手机网络，解析异常时自动重查。", 13, muted);
        hint.setMaxLines(2);
        hint.setEllipsize(TextUtils.TruncateAt.END);
        hint.setPadding(0,dp(6),0,dp(6));
        addView(hint);
        ListView list = new ListView(activity);
        list.setTag("nativeList");
        list.setBackground(rounded(panel, 18));
        list.setClipToOutline(true);
        list.setDivider(new ColorDrawable(activity.getColor(R.color.divider)));
        list.setDividerHeight(1);
        list.setDrawSelectorOnTop(true);
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, v, position, id) -> details(rows.get(position)));
        addView(list, new LayoutParams(-1,0,1));
        LinearLayout empty = new LinearLayout(activity);
        empty.setGravity(Gravity.CENTER);
        empty.setOrientation(VERTICAL);
        empty.setBackground(rounded(panel, 18));
        ImageView mark = new ImageView(activity);
        mark.setImageResource(R.drawable.book);
        mark.setBackground(rounded(activity.getColor(R.color.brand), 15));
        empty.addView(mark, new LayoutParams(dp(48), dp(48)));
        TextView tip = label("等待添加书源", 15, muted);
        tip.setGravity(Gravity.CENTER);
        tip.setPadding(0,dp(8),0,0);
        empty.addView(tip);
        addView(empty, new LayoutParams(-1,0,1));
        list.setEmptyView(empty);
        LinearLayout bottom = bar();
        bottom.setPadding(0,dp(8),0,0);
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

    private GradientDrawable rounded(int color, int radius) {
        GradientDrawable background = new GradientDrawable();
        background.setColor(color);
        background.setCornerRadius(dp(radius));
        return background;
    }

    private Button button(LinearLayout line, String text, boolean accent, OnClickListener action) {
        Button b = new Button(activity);
        b.setAllCaps(false);
        b.setText(text);
        b.setTextSize(15);
        b.setTextColor(accent ? 0xffffffff : link);
        b.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        b.setStateListAnimator(null);
        b.setOnClickListener(action);
        b.setPadding(dp(5),0,dp(5),0);
        int fill = activity.getColor(accent ? R.color.brand : R.color.tint);
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(0x27619af3),
                rounded(fill,24),null));
        LayoutParams lp = new LayoutParams(0,dp(46),1);
        lp.setMargins(line.getChildCount() > 0 ? dp(10) : 0,dp(5),0,dp(5));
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
        boolean recoverDns = publicDns.isChecked();
        // Keep the previous evidence visible until a new result replaces it.
        for (Row r : selected) r.queued = true;
        refresh();
        workers.execute(() -> {
            for (Row r : selected) {
                if (cancelled || Thread.currentThread().isInterrupted()) break;
                post(() -> hint.setText("正在检验 #" + r.index + "  " + r.name()));
                try {
                    String text = MainActivity.runtime(activity.getApplicationContext()).getModule("native_check")
                            .callAttr("direct", r.source.toString(), word, recoverDns).toString();
                    JSONObject result = new JSONObject(text);
                    String status = result.getString("status");
                    String detail = describe(result);
                    String modes = result.optString("passedModes");
                    boolean network = result.optBoolean("networkOnly");
                    String fault = result.optString("fault");
                    post(() -> apply(r, status, detail, modes, network, fault));
                } catch (JSONException | RuntimeException e) {
                    post(() -> apply(r, "unsupported", "本机引擎未能完成此项，请检查规则或文件大小。", "", false, "engine"));
                }
            }
            post(() -> {
                busy = false;
                hint.setText(cancelled ? "已停止，未检验的条目保留在列表中。" : "检验结束。点击单条可查看每一步的结果。");
                refresh();
            });
        });
    }

    private static String networkText(JSONArray events) throws JSONException {
        StringBuilder out = new StringBuilder();
        if (events == null) return "";
        for (int i=0; i<events.length(); i++) {
            JSONObject e = events.getJSONObject(i);
            String name = e.optString("provider", e.optString("family"));
            if ("system".equals(name)) name = "系统解析";
            if ("phone".equals(name)) name = "手机重查";
            if ("request".equals(e.optString("kind")) && e.has("provider"))
                name += " · " + e.optString("family") + " · 第" + e.optInt("attempt") + "次";
            String state;
            switch (e.optString("result")) {
                case "ok": state = "dns".equals(e.optString("kind")) ? "解析成功" : "已收到响应"; break;
                case "off": state = "未开启"; break;
                case "proxy": state = "使用代理，未查询"; break;
                case "redirect": state = "重定向"; break;
                case "http": state = "HTTP " + e.optInt("code"); break;
                case "connect_failed": state = "连接失败"; break;
                case "tls": state = "证书或握手异常"; break;
                case "timeout": case "read_timeout": state = "超时"; break;
                case "no_answer": case "nonpublic": state = "没有可用公网地址"; break;
                default: state = "未成功";
            }
            out.append(e.optString("stage")).append(" ").append(name).append("  ")
               .append(state).append("  ").append(e.optInt("ms")).append(" ms\n");
        }
        return out.toString();
    }

    private void testNetwork() {
        if (busy || reading) return;
        boolean backup = publicDns.isChecked();
        probe.setEnabled(false);
        workers.execute(() -> {
            String message;
            try {
                String payload = new JSONObject().put("publicDns", backup).toString();
                String json = MainActivity.runtime(activity.getApplicationContext())
                        .getModule("mobile_engine").callAttr("dispatch", "network", payload).toString();
                JSONObject report = new JSONObject(json);
                String route = report.optString("route");
                message = ("proxy".equals(route) ? "当前网络使用系统 HTTP 代理。\n" :
                        "unavailable".equals(route) ? "系统代理不可用，请检查代理类型和端口。\n" : "")
                        + "仅查询 example.org 的 DNS，不代表特定网站可访问。\n\n"
                        + networkText(report.getJSONArray("events"));
            } catch (RuntimeException | JSONException ex) { message = "网络检测未能完成"; }
            String detail = message;
            post(() -> {
                probe.setEnabled(!busy && !reading);
                if (!activity.isFinishing() && !activity.isDestroyed())
                    new AlertDialog.Builder(activity).setTitle("网络检测").setMessage(detail)
                        .setPositiveButton("关闭", null).show();
            });
        });
    }

    private static String describe(JSONObject result) throws JSONException {
        StringBuilder text = new StringBuilder();
        JSONArray recovery = result.optJSONArray("dnsRecovery");
        if (recovery != null) {
            for (int i=0; i<recovery.length(); i++) text.append(recovery.getString(i)).append("\n");
        }
        JSONArray steps = result.getJSONArray("steps");
        for (int i=0; i<steps.length(); i++) {
            JSONObject s = steps.getJSONObject(i);
            String stage = s.optString("stage"), mode = s.optString("mode");
            if (!mode.isEmpty() && !mode.equals(stage)) text.append(mode).append(" · ");
            text.append(stage).append("　").append(s.optString("error",s.optString("note","通过"))).append("\n");
        }
        if (text.length() == 0) text.append(result.optString("error", "没有可用步骤")).append("\n");
        text.append("\n备用 DNS　").append(result.optBoolean("dnsUsed") ? "已查询" :
                result.optBoolean("dnsEnabled") ? "已开启，未触发" : "关闭").append("\n");
        JSONArray engines = result.optJSONArray("engines");
        if (engines != null && engines.length() > 0) text.append("脚本引擎　").append(engines.join("、")).append("\n");
        return text.append(networkText(result.optJSONArray("networkEvents"))).toString().trim();
    }

    private void apply(Row row, String status, String detail, String passedModes, boolean network, String fault) {
        row.finish(status, detail, passedModes);
        row.networkOnly = network;
        row.fault = fault;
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
        int network = 0;
        done = passed = failed = incomplete = 0;
        for (Row row : rows) {
            if (row.pending()) continue;
            if ("network".equals(row.fault)) network++;
            if ("passed".equals(row.status)) passed++;
            else if ("failed".equals(row.status)) failed++;
            else if ("unsupported".equals(row.status)) incomplete++;
        }
        done = passed + failed + incomplete;
        summary.setText(done + " / " + rows.size() + "　通过 " + passed + "　待处理 " + (failed + incomplete - network)
                + (network == 0 ? "" : "　网络异常 " + network));
        progress.setMax(Math.max(1,rows.size()));
        progress.setProgress(done);
        boolean idle = !reading && !busy;
        enable(load,idle);
        enable(reload,idle);
        enable(retry,idle && failed + incomplete > 0);
        enable(export,idle && passed > 0);
        enable(run,!reading && !rows.isEmpty() && !(busy && cancelled));
        key.setEnabled(idle);
        publicDns.setEnabled(idle);
        enable(probe,idle);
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
            TextView v = recycled == null ? label("",15,ink) : (TextView) recycled;
            v.setPadding(dp(14),dp(12),dp(14),dp(12));
            v.setMaxLines(3);
            v.setEllipsize(TextUtils.TruncateAt.END);
            int color = r.pending() ? muted : "passed".equals(r.status)
                    ? activity.getColor(R.color.positive) : "failed".equals(r.status)
                    ? activity.getColor(R.color.negative) : link;
            String status = r.title();
            SpannableString text = new SpannableString(status + "  ·  #" + r.index + "\n" + r.name());
            text.setSpan(new ForegroundColorSpan(color),0,status.length(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            v.setText(text);
            return v;
        }
    }
}
