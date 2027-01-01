package io.github.wuwowudao.bookforge;

import android.app.Instrumentation;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.chaquo.python.Python;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.InputStream;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.concurrent.FutureTask;
import java.util.Scanner;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class MobileTest {
    @Test public void onlyNewerOfficialReleaseAssetsCanBeOffered() throws Exception {
        String hex = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
        org.json.JSONObject item = new org.json.JSONObject()
                .put("name", "legado-bookforge-0.10.0.apk").put("size", 42000000)
                .put("browser_download_url", "https://other.example.org/fake.apk")
                .put("digest", "sha256:" + hex);
        org.json.JSONObject release = new org.json.JSONObject()
                .put("draft", false).put("prerelease", false).put("tag_name", "v0.10.0")
                .put("assets", new org.json.JSONArray().put(item));
        AppUpdater.Release next = AppUpdater.parse(release, "0.9.9");
        assertNotNull(next);
        assertEquals(hex, next.digest);
        assertEquals("https://github.com/wuwowudao/legado-bookforge/releases/download/"
                + "v0.10.0/legado-bookforge-0.10.0.apk", next.url);
        assertNull(AppUpdater.parse(release, "0.10.0"));
        assertNull(AppUpdater.parse(release, "1.0.0"));
        assertNull(AppUpdater.parse(release.put("draft", true), "0.9.9"));
        assertNull(AppUpdater.parse(release.put("draft", false).put("prerelease", true), "0.9.9"));
        release.put("prerelease", false);
        item.put("digest", "sha256:bad");
        try {
            AppUpdater.parse(release, "0.9.9");
            fail("malformed digest accepted");
        } catch (java.io.IOException expected) { }
        assertTrue(AppUpdater.trusted(new java.net.URL("https://release-assets.githubusercontent.com/file")));
        assertFalse(AppUpdater.trusted(new java.net.URL("https://github.com.example.org/file")));
        assertFalse(AppUpdater.trusted(new java.net.URL("http://github.com/file")));
        assertFalse(AppUpdater.trusted(new java.net.URL("https://user@github.com/file")));
    }

    @Test public void androidProxySelectorSeesOriginOnly() throws Exception {
        java.net.ProxySelector old = java.net.ProxySelector.getDefault();
        try {
            java.net.ProxySelector.setDefault(new java.net.ProxySelector() {
                @Override public java.util.List<java.net.Proxy> select(java.net.URI uri) {
                    assertEquals("https://books.example.org/", uri.toString());
                    return java.util.Collections.singletonList(new java.net.Proxy(java.net.Proxy.Type.HTTP,
                            java.net.InetSocketAddress.createUnresolved("127.0.0.1", 8123)));
                }
                @Override public void connectFailed(java.net.URI uri, java.net.SocketAddress addr,
                                                     java.io.IOException error) { }
            });
            assertEquals("http://127.0.0.1:8123", PhoneNetwork.proxyFor("https", "books.example.org", -1));
        } finally {
            java.net.ProxySelector.setDefault(old);
        }
    }

    @Test public void packagedEngine() throws Exception {
        Instrumentation inst = InstrumentationRegistry.getInstrumentation();
        ScriptSandbox.init(inst.getTargetContext());
        Python engine = MainActivity.runtime(inst.getTargetContext());
        try (InputStream input = inst.getContext().getAssets().open("replay.py");
             Scanner script = new Scanner(input, "UTF-8").useDelimiter("\\A")) {
            engine.getBuiltins().callAttr("exec", script.next(), engine.getBuiltins().callAttr("dict"));
        }
    }

    @Test public void phoneResolverUsesAndroidDefaultNetwork() throws Exception {
        // The reserved example domain is the only live DNS check. No page is fetched.
        try {
            InetAddress.getAllByName("example.org");
        } catch (java.net.UnknownHostException offline) {
            org.junit.Assume.assumeNoException("No network on this emulator", offline);
        }
        Python py = MainActivity.runtime(InstrumentationRegistry.getInstrumentation().getTargetContext());
        String script = "import fetch, time, sys\n"
                + "assert hasattr(sys,'getandroidapilevel') or sys.platform == 'android'\n"
                + "answers = fetch._phone_addresses('example.org', time.monotonic()+4)\n"
                + "assert fetch._checked_ips(answers), 'No public system DNS answer'";
        py.getBuiltins().callAttr("exec", script, py.getBuiltins().callAttr("dict"));
    }

    private String eval(ActivityScenario<MainActivity> scenario, String code) throws Exception {
        ArrayBlockingQueue<String> values = new ArrayBlockingQueue<>(1);
        scenario.onActivity(activity -> activity.web.evaluateJavascript(code, values::offer));
        return values.poll(6, TimeUnit.SECONDS);
    }

    private void waitFor(ActivityScenario<MainActivity> activity, String code) throws Exception {
        for (int i = 0; i < 100; i++) {
            if ("true".equals(eval(activity, code))) return;
            Thread.sleep(250);
        }
        fail("Timeout: " + code + " " + eval(activity, "document.body.innerText.slice(0,300)"));
    }

    @Test public void stoppedRecheckKeepsDetailsWithoutExportingStalePasses() throws Exception {
        NativeCheck.Row row = new NativeCheck.Row(1, new org.json.JSONObject());
        assertTrue(row.pending());
        row.finish("passed", "正文通过", "");
        assertTrue(row.exportable());
        row.queued = true;
        assertTrue(row.pending());
        assertFalse(row.issue());
        assertFalse(row.exportable());
        assertEquals("上次通过", row.title());
        assertEquals("正文通过", row.detail);
        row.finish("failed", "发现正文 HTTP 404", "搜索");
        assertTrue(row.issue());
        assertFalse(row.pending());
        assertFalse(row.exportable());
        assertEquals("未通过（搜索通过）", row.title());
        row.queued = true;
        assertFalse(row.issue());
        row.finish("passed", "复测通过", "");
        assertTrue(row.exportable());
        assertEquals("通过", row.title());
    }

    @Test public void nativeCheckCanContinueWithoutStartingWebView() throws Exception {
        android.content.Context ctx = InstrumentationRegistry.getInstrumentation().getTargetContext();
        android.content.pm.ShortcutManager manager = ctx.getSystemService(android.content.pm.ShortcutManager.class);
        android.content.Intent intent = null;
        for (android.content.pm.ShortcutInfo shortcut : manager.getManifestShortcuts()) {
            if ("native_check".equals(shortcut.getId())) intent = shortcut.getIntent();
        }
        assertNotNull("原生直检快捷方式未注册", intent);
        assertEquals(new android.content.ComponentName(ctx, MainActivity.class), intent.getComponent());
        assertTrue(intent.getBooleanExtra("nativeCheck", false));
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
        String single = "{\"bookSourceName\":\"示例\",\"bookSourceUrl\":\"https://books.example.org/\"}";
        java.util.List<NativeCheck.Row> entries = NativeCheck.parse("\ufeff{\"sources\":[null," + single + "," + single + "]}");
        assertEquals(2, entries.size());
        assertEquals(2, entries.get(0).index);
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(intent)) {
            activity.onActivity(a -> {
                assertNull(a.web);
                assertNotNull(a.nativeCheck);
                android.widget.CheckBox extra = a.nativeCheck.findViewWithTag("nativeDns");
                assertFalse(extra.isChecked());
                a.nativeCheck.loaded(entries);
                assertFalse(a.nativeCheck.findViewWithTag("nativeExport").isEnabled());
                assertTrue(a.nativeCheck.findViewWithTag("nativeRun").performClick());
            });
            for (int i = 0; i < 100; i++) {
                ArrayBlockingQueue<Boolean> complete = new ArrayBlockingQueue<>(1);
                activity.onActivity(a -> complete.offer(a.nativeCheck.findViewWithTag("nativeRetry").isEnabled()));
                if (complete.take()) break;
                Thread.sleep(100);
            }
            activity.onActivity(a -> {
                assertNull(a.web);
                assertFalse(a.nativeCheck.findViewWithTag("nativeExport").isEnabled());
                assertTrue(a.nativeCheck.findViewWithTag("nativeRetry").isEnabled());
                android.widget.TextView stats = a.nativeCheck.findViewWithTag("nativeSummary");
                assertTrue(stats.getText().toString().startsWith("2 / 2"));
            });
        }
    }

    @Test public void transportFaultsAreSeparateFromScriptErrors() {
        assertTrue(ScriptSandbox.transportLost(new java.util.concurrent.ExecutionException(
                new android.os.DeadObjectException())));
        assertFalse(ScriptSandbox.transportLost(new java.util.concurrent.TimeoutException()));
        assertFalse(ScriptSandbox.transportLost(new java.util.concurrent.ExecutionException(
                new IllegalArgumentException("script"))));
    }

    @Test public void onlyPreflightTimeoutAllowsProviderSwitch() throws Exception {
        ScriptSandbox.awaitReady(java.util.concurrent.CompletableFuture.completedFuture("ready"));
        java.util.concurrent.FutureTask<String> cold =
                new java.util.concurrent.FutureTask<String>(() -> "not run") {
                    @Override public String get(long t, TimeUnit unit)
                            throws java.util.concurrent.TimeoutException {
                        assertEquals(5000L, unit.toMillis(t));
                        throw new java.util.concurrent.TimeoutException();
                    }
                };
        try {
            ScriptSandbox.awaitReady(cold);
            fail("Cold isolate must not receive a user program");
        } catch (IllegalStateException startup) {
            assertTrue(cold.isCancelled());
            assertTrue(ScriptSandbox.transportLost(startup));
            assertFalse(ScriptSandbox.transportLost(startup.getCause()));
        }
    }

    @Test public void fallbackEvaluatesPackagedRuleWorker() throws Exception {
        android.content.Context ctx = InstrumentationRegistry.getInstrumentation().getTargetContext();
        String worker = MainActivity.runtime(ctx).getModule("js_worker").get("RUNTIME").toString();
        org.json.JSONObject job = new org.json.JSONObject()
                .put("script", "java.put('a','已保存'); result.trim()")
                .put("env", new org.json.JSONObject("{\"book\":{},\"chapter\":{}}"))
                .put("base", "https://books.example.org/")
                .put("input", "  春天  ")
                .put("vars", new org.json.JSONObject())
                .put("host", new org.json.JSONObject());
        RuleChannel channel = new RuleChannel();
        try {
            String output = channel.evaluate(ctx, "globalThis.__job=" + job + ";" + worker);
            org.json.JSONArray values = new org.json.JSONArray(output);
            assertEquals("春天", values.getString(0));
            assertEquals("已保存", values.getJSONObject(1).getString("a"));
            job.put("script", "java.ajax('/books')");
            String request = channel.evaluate(ctx, "globalThis.__job=" + job + ";" + worker);
            assertTrue(new org.json.JSONObject(request).has("host"));
            job.put("script", "result.missing.key");
            String error = channel.evaluate(ctx, "globalThis.__job=" + job + ";" + worker);
            assertEquals("type", new org.json.JSONObject(error).getString("scriptError"));
            assertFalse(error.contains("missing"));
        } finally {
            channel.close(ctx);
        }
    }

    @Test public void isolatedRuleServiceKeepsJobsSeparate() throws Exception {
        android.content.Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        RuleChannel channel = new RuleChannel();
        try {
            assertEquals("中文", channel.evaluate(context, "globalThis.secret=123; '中文'"));
            assertEquals("undefined,undefined,undefined,undefined", channel.evaluate(context,
                    "[typeof secret,typeof java,typeof fetch,typeof Bookforge].join(',')"));
            assertEquals("1200000", channel.evaluate(context, "'x'.repeat(1200000).length.toString()"));
            try {
                channel.evaluate(context, "throw new Error('private')");
                fail("A script exception must not produce a successful result");
            } catch (java.io.IOException expected) {
                assertFalse(String.valueOf(expected.getMessage()).contains("private"));
            }
            assertEquals("recovered", channel.evaluate(context, "'recovered'"));
        } finally {
            channel.close(context);
        }
    }

    @Test public void rendererExitOffersOneFreshPage() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            String ready = "typeof catalog === 'object' && catalog.size === 2394";
            waitFor(activity, ready);
            activity.onActivity(a -> {
                android.webkit.WebView old = a.web;
                android.webkit.WebViewClient client = old.getWebViewClient();
                assertTrue(client.onRenderProcessGone(old, null));
                assertNull(a.web);
                assertNull(old.getParent());
                assertTrue(a.getWindow().getDecorView().findViewWithTag("reloadPage").performClick());
                assertNotSame(old, a.web);
                assertNotNull(a.web);
                assertNull(a.getWindow().getDecorView().findViewWithTag("reloadPage"));
                // A late callback from the old page must not remove the replacement.
                assertTrue(client.onRenderProcessGone(old, null));
                assertNotNull(a.web);
            });
            waitFor(activity, ready);
        }
    }

    @Test public void rendererExitEndsOnlyTheCurrentFetch() throws Exception {
        Instrumentation inst = InstrumentationRegistry.getInstrumentation();
        WebEngine.init(inst.getTargetContext());
        WebEngine.Render job = new WebEngine.Render();
        inst.runOnMainSync(() -> {
            job.start("https://books.example.org/", 15000, "", "<p>old</p>");
            assertNotNull(job.view);
            assertTrue(job.onRenderProcessGone(job.view, null));
            job.onPageFinished(job.view, "https://books.example.org/");
            job.release();
        });
        assertTrue(job.done.await(1, TimeUnit.SECONDS));
        assertTrue(job.failure instanceof IllegalStateException);
        assertNull(job.view);
        assertEquals("new", WebEngine.renderResponse("https://books.example.org/", 0,
                "document.body.innerText", "<body>new</body>"));
    }

    @Test public void webViewRendering() throws Exception {
        Instrumentation inst = InstrumentationRegistry.getInstrumentation();
        WebEngine.init(inst.getTargetContext());
        String text = WebEngine.fetch(
                "data:text/html,<div id='x'>你好</div>", 200,
                "document.getElementById('x').textContent");
        assertEquals("你好", text);
    }

    @Test public void renderSubmittedSearch() throws Exception {
        WebEngine.init(InstrumentationRegistry.getInstrumentation().getTargetContext());
        String href = WebEngine.renderResponse("https://books.example.org/query/", 30,
                "document.querySelector('a').href", "<a href='book'>第一本</a>");
        assertEquals("https://books.example.org/query/book", href);
    }

    @Test public void webViewOuterHtml() throws Exception {
        Instrumentation inst = InstrumentationRegistry.getInstrumentation();
        WebEngine.init(inst.getTargetContext());
        String html = WebEngine.fetch(
                "data:text/html,<div id='y'>页面</div>", 200, "");
        assertTrue(html.contains("id=\"y\""));
    }

    @Test public void receiptIncludesOnlySelectedPendingSources() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            waitFor(activity, "typeof catalog === 'object' && catalog.size === 2394");
            eval(activity, "Object.hasOwn=undefined;window.structuredClone=undefined;"
                + "const sample={items:[1]};window.testCopy=cloneData(sample);sample.items[0]=2;"
                + "$('verify').click();"
                + "append(['one','two'].map(name => ({input:{bookSourceName:name,"
                + "bookSourceUrl:'https://'+name+'.example.org/'}})), '导入');"
                + "$('lookup').value='one'; $('native').click()");
            assertEquals("true", eval(activity, "$('includePending').checked && !$('deviceExport').disabled"
                + " && $('deviceExport').textContent.includes('（1）')"));
            eval(activity, "(async () => {"
                + "const results=await Promise.all(rows.map(async r => ({id:await digestSource(r.input),"
                + "status:'PASSED',detail:'fixture',checkedAt:1,key:'test'})));"
                + "const data=JSON.stringify({format:'bookforge-legado-1',results});"
                + "await $('deviceReceipt').onchange({target:{files:[new Blob([data])]}});"
                + "})()");
            assertEquals("1", eval(activity, "testCopy.items[0]"));
            waitFor(activity, "rows[0].status==='passed' && !document.querySelector('dialog').open");
            assertEquals("true", eval(activity, "rows[1].status==='pending' && !rows[1].deviceAt"));
        }
    }

    @Test public void directCheckReplacesPriorResultsWithoutPreflightOrDevice() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            waitFor(activity, "typeof catalog === 'object' && catalog.size === 2394");
            eval(activity, "$('verify').click()");
            assertEquals("true", eval(activity, "(()=>{"
                + "const input={header:'@js:JSON.stringify({Accept: \"text/html\"})',"
                + "ruleSearch:{kind:'$.tag',bookUrl:'{{book.kind}}'},"
                + "ruleBookInfo:{author:'$.writer@put:{bid:bookId}',intro:'unused'},"
                + "ruleToc:{chapterUrl:'@get:{bid}'}};"
                + "const direct=requestFor({input},false,null,true).source;"
                + "const preview=requestFor({input},false,null,false).source;"
                + "return direct.ruleSearch.kind==='$.tag' && direct.header===input.header"
                + " && direct.ruleBookInfo.author===input.ruleBookInfo.author"
                + " && !direct.ruleBookInfo.intro && !preview.header"
                + " && !preview.ruleBookInfo.author;})()"));
            eval(activity, "append(Array.from({length:10},(_,i)=>({input:{bookSourceName:'test'+i,"
                + "bookSourceUrl:'https://test'+i+'.example.org/'}})), '导入');"
                + "rows.forEach(r=>r.status='unsupported'); rows[0].deviceAt=1; rows[0].status='passed';render();"
                + "window.directCalls=[];window.bookforgeRequest=async (ep,v)=>{"
                + "directCalls.push(ep==='check' && v.options.independent && !v.options.publicDns && !v.repair);"
                + "return {status:'failed',error:'test',steps:[],direct:true,completedSteps:0}};"
                + "$('directCheck').click()");
            waitFor(activity, "!busy && directCalls.length===10");
            assertEquals("true", eval(activity, "directCalls.every(Boolean)"
                + " && rows.every(r=>r.direct && !r.deviceAt && r.status==='failed')"));
            eval(activity, "rows[0].branches=[{mode:'搜索',status:'passed'},{mode:'发现',status:'failed'}];"
                + "rows[1].branches=[{mode:'搜索',status:'passed',linkOnly:true},{mode:'发现',status:'failed'}];"
                + "rows[2].status='passed';rows[2].branches=[{mode:'发现',status:'passed',resampled:true}];"
                + "render();document.querySelector('[data-filter=partial]').click()");
            assertEquals("true", eval(activity, "visible().length===1 && visible()[0]===rows[0]"
                + " && $('list').innerText.includes('搜索通过') && $('export').disabled"));
            eval(activity, "document.querySelector('[data-filter=resampled]').click()");
            assertEquals("true", eval(activity, "visible().length===1 && visible()[0]===rows[2]"
                + " && exportable().length===1 && !$('export').disabled"));
        }
    }

    @Test public void retryOnlyIssuesAndExportPrivateDiagnostics() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            waitFor(activity, "typeof catalog === 'object' && catalog.size === 2394");
            eval(activity, "$('verify').click();"
                + "append(['ok','bad','partial'].map(name=>({input:{bookSourceName:'privateName',"
                + "bookSourceUrl:'https://'+name+'.example.org/',bookSourceComment:'privateComment'}})), '导入');"
                + "['passed','failed','unsupported'].forEach((s,i)=>rows[i].status=s);"
                + "window.requests=[];const native=window.bookforgeRequest;"
                + "window.bookforgeRequest=async (ep,v)=>{if(ep==='environment')return native(ep);"
                + "requests.push(ep==='check' && v.options.independent && !v.repair);"
                + "return {status:'failed',error:'HTTP 403 privateError',steps:[{mode:'搜索',stage:'搜索',"
                + "status:'failed',rule:'privateRule',error:'HTTP 403 privateError'}],direct:true,completedSteps:0}};"
                + "window.bookforgeSave=(name,text)=>{window.reportData=text};render();$('retryIssues').click()");
            waitFor(activity, "!busy && requests.length===2");
            assertEquals("true", eval(activity, "requests.every(Boolean) && rows[0].status==='passed' && !rows[0].direct"));
            eval(activity, "filter='passed';rows[1].networkEvents=[{kind:'dns',provider:'privateDNS',"
                + "result:'ok',ms:120,host:'privateHost'}];render();$('diagnostic').click()");
            waitFor(activity, "!!window.reportData");
            assertEquals("true", eval(activity, "(()=>{const report=JSON.parse(reportData);"
                + "return report.导出环境.安卓API>0 && !!report.导出环境.工坊 && report.直检结果.length===2"
                + " && report.直检结果[0].位置===2 && report.直检结果[1].书源指纹.length===64"
                + " && report.直检结果[0].步骤[0].原因==='HTTP 403' && report.任务总数===3 && report.异常数===2"
                + " && report.直检结果[0].网络记录[0].耗时毫秒===120"
                + " && !/private|example[.]org/i.test(reportData)})()"));
            eval(activity, "filter='all';render();document.querySelector('[data-index=\"1\"]').click(); $('recheck').click()");
            waitFor(activity, "!busy && requests.length===3");
            assertEquals("true", eval(activity, "requests.every(Boolean)"));
        }
    }

    @Test public void retryTimeoutOnceAndOfferFailedForNativeCheck() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            waitFor(activity, "typeof catalog === 'object' && catalog.size === 2394");
            eval(activity, "$('verify').click();"
                + "append(['slow','broken','recovered'].map(name=>({input:{bookSourceName:name,"
                + "bookSourceUrl:'https://'+name+'.example.org/'}})), '导入');"
                + "window.attempts={}; window.bookforgeRequest=async (_,v)=>{"
                + "const host=new URL(v.source.bookSourceUrl).hostname.split('.')[0];"
                + "const n=attempts[host]=(attempts[host]||0)+1;"
                + "if(host==='recovered' && n===2) return {status:'passed',steps:[]};"
                + "return {status:'failed',timeout:host!=='broken',error:'test',steps:[]}};"
                + "$('checkStart').click()");
            waitFor(activity, "!busy && rows[2].status==='passed'");
            assertEquals("true", eval(activity, "attempts.slow===2 && attempts.broken===1"
                + " && attempts.recovered===2 && !!rows[2].firstTimeout"));
            eval(activity, "document.querySelector('[data-filter=timeout]').click(); $('native').click()");
            assertEquals("true", eval(activity, "$('includeFailed').checked"
                + " && $('deviceExport').textContent.includes('（1）')"));
        }
    }

    @Test public void webViewTimeoutAllowsNextRender() throws Exception {
        WebEngine.init(InstrumentationRegistry.getInstrumentation().getTargetContext());
        try {
            WebEngine.render("data:text/html,first", 2000, "", null, 30);
            fail("Expected timeout");
        } catch (java.util.concurrent.TimeoutException expected) {
            assertTrue(expected.getMessage().contains("timed out"));
        }
        assertEquals("second", WebEngine.fetch("data:text/html,second", 10, "document.body.innerText"));
        assertEquals("ready", WebEngine.render("data:text/html,poll", 10,
                "window.__n=(window.__n||0)+1; window.__n<3 ? null : 'ready'", null, 8000));
    }

    @Test public void ngBridgeLimitsAreInUtf8Bytes() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            waitFor(activity, "typeof window.bookforgeRequest === 'function'");
            // Invalid input should reach the Python validator below the cap. No HTTP requests.
            eval(activity, "window.checkLimit = n => bookforgeRequest('ng-local',"
                    + "{port:0,seconds:180,sources:['书'.repeat(n*1024*1024)]})"
                    + ".then(r=>r.error,e=>e.message);"
                    + "checkLimit(3).then(v=>window.smallReply=v)");
            waitFor(activity, "window.smallReply?.includes('端口')");
            eval(activity, "checkLimit(4).then(v=>window.largeReply=v)");
            waitFor(activity, "window.largeReply==='HTTP 413'");
        }
    }

    @Test public void samePhoneNgNeedsTwoSnapshotsAndFinalCounts() throws Exception {
        String src = "{\"bookSourceName\":\"demo\",\"bookSourceUrl\":\"https://books.example.org/\",\"searchUrl\":\"/q\"";
        try (ServerSocket server = new ServerSocket(0, 2, InetAddress.getByName("127.0.0.1"));
             ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            server.setSoTimeout(60000);
            FutureTask<Integer> fixture = new FutureTask<>(() -> {
                for (int ms : new int[]{0, 1200}) {
                    try (Socket client = server.accept()) {
                        client.setSoTimeout(5000);
                        BufferedReader in = new BufferedReader(new InputStreamReader(client.getInputStream(), "UTF-8"));
                        assertEquals("GET /getBookSources HTTP/1.1", in.readLine());
                        String line;
                        while ((line = in.readLine()) != null && !line.isEmpty()) { }
                        String json = "{\"isSuccess\":true,\"data\":[" + src + ",\"respondTime\":" + ms + "}]}";
                        byte[] data = json.getBytes("UTF-8");
                        String headers = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                                + data.length + "\r\nConnection: close\r\n\r\n";
                        client.getOutputStream().write(headers.getBytes("US-ASCII"));
                        client.getOutputStream().write(data);
                    }
                }
                return 2;
            });
            new Thread(fixture).start();
            waitFor(activity, "typeof catalog === 'object' && catalog.size === 2394");
            eval(activity, "$('verify').click();append([{input:" + src + "}}],'demo');"
                    + "$('native').click();$('connectNg').click();$('ngPort').value='" + server.getLocalPort()
                    + "';$('ngAction').click()");
            waitFor(activity, "!$('ngCounts').hidden && !$('ngAction').disabled");
            assertEquals("true", eval(activity, "$('ngPassed').value=2;$('ngFailed').value=0;"
                    + "$('ngBlocked').value=0;$('ngAction').click();"
                    + "$('deviceError').textContent.includes('之和') && rows[0].status==='pending'"));
            assertEquals("true", eval(activity, "$('ngPassed').value=1;"
                    + "$('ngPassed').dispatchEvent(new Event('input'));!$('deviceError').textContent"));
            eval(activity, "$('ngAction').click()");
            waitFor(activity, "rows[0].status==='passed' && !!rows[0].deviceAt && !document.querySelector('dialog').open");
            assertEquals(Integer.valueOf(2), fixture.get(5, TimeUnit.SECONDS));
        }
    }

    @Test public void appearanceAndEditorSurviveViewChanges() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            waitFor(activity, "document.getElementById('work')?.getAttribute('aria-pressed')==='true'");
            assertEquals("true", eval(activity, "(() => {"
                    + "const root=document.documentElement, before=root.dataset.theme;"
                    + "const pref=localStorage.getItem('bookforge.appearance');"
                    + "try {"
                    + "$('theme').click();"
                    + "if(root.dataset.theme===before || root.dataset.theme!==localStorage.getItem('bookforge.appearance')) return false;"
                    + "const input=$('urls'), height=input.clientHeight;"
                    + "input.value=Array.from({length:200},(_,i)=>'https://example.org/'+i).join('\\n');"
                    + "input.dispatchEvent(new Event('input'));input.scrollTop=input.scrollHeight;"
                    + "input.dispatchEvent(new Event('scroll'));"
                    + "if(input.scrollTop<=0 || Math.abs(input.scrollTop-$('lines').scrollTop)>1) return false;"
                    + "$('verify').click();$('work').click();"
                    + "return input.clientHeight===height && $('count').textContent==='200'"
                    + " && root.dataset.theme!==before && $('verify').getAttribute('aria-pressed')==='false';"
                    + "} finally {"
                    + "if(pref===null) localStorage.removeItem('bookforge.appearance');"
                    + "else localStorage.setItem('bookforge.appearance',pref);"
                    + "}})()"));
        }
    }

    @Test public void importAndPreflight() throws Exception {
        try (ActivityScenario<MainActivity> activity = ActivityScenario.launch(MainActivity.class)) {
            waitFor(activity, "typeof catalog === 'object' && catalog.size === 2394");
            assertEquals("true", eval(activity, "getComputedStyle(document.querySelector('nav')).position==='fixed'"));
            eval(activity, "$('verify').click();$('paste').click();"
                + "$('jsonText').value=JSON.stringify([{bookSourceName:'春', bookSourceUrl:'https://books.example.org/',"
                + "exploreUrl:'书目::https://books.example.org/',ruleExplore:{bookList:'.books a',name:'text',bookUrl:'href'},"
                + "jsLib:'function title(){return 1}',loginUrl:'/private',"
                + "ruleToc:{chapterList:'.chapters a',chapterName:'text',chapterUrl:'href',nextTocUrl:'a@href'},"
                + "ruleContent:{content:'#content@text',nextContentUrl:'.next@href'}}]);$('parse').click();"
                + "$('onlyDiscovery').click();$('preflight').click()");
            waitFor(activity, "!busy && rows.length===1 && rows[0].preflight && rows[0].status==='pending'");
            assertEquals("true", eval(activity, "(() => {const s=requestFor(rows[0],false,[]).source;"
                + "return !!s.jsLib && !s.loginUrl && s.ruleToc.nextTocUrl==='a@href'"
                + " && s.ruleContent.nextContentUrl==='.next@href'})()"));
            eval(activity, "$('native').click(); $('connectDevice').click()");
            waitFor(activity, "$('deviceFrame')?.contentDocument?.getElementById('host')?.value === 'http://127.0.0.1:1122'");
            waitFor(activity, "document.documentElement.scrollWidth <= innerWidth+1");
        }
    }
}
