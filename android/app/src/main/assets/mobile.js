// Only this packaged origin has a native endpoint. Page content never runs here.
(() => {
  const pending = new Map();
  let sequence = 0;
  if (window.Bookforge) {
    Bookforge.onmessage = ({ data }) => {
      const reply = JSON.parse(data);
      const job = pending.get(reply.id);
      if (!job) return;
      job.finish();
      if (reply.error) job.reject(new Error(reply.error));
      else job.resolve(reply.result);
    };
  }
  window.bookforgeRequest = (endpoint, value = null, signal) =>
    new Promise((resolve, reject) => {
      if (!window.Bookforge) return reject(new Error("请更新 Android 系统 WebView"));
      const id = ++sequence;
      const finish = () => {
        pending.delete(id);
        signal?.removeEventListener("abort", cancel);
        clearTimeout(timer);
      };
      const cancel = () => {
        finish();
        reject(new DOMException("已停止", "AbortError"));
      };
      const timer = setTimeout(() => {
        finish();
        reject(new DOMException("请求超时", "TimeoutError"));
      }, endpoint === "check" ? (value.options.timeout + 10) * 1000 : 65000);
      if (signal?.aborted) return cancel();
      signal?.addEventListener("abort", cancel, { once: true });
      pending.set(id, { finish, resolve, reject });
      try {
        Bookforge.postMessage(JSON.stringify({ id, endpoint, payload: JSON.stringify(value) }));
      } catch (e) {
        finish();
        reject(e);
      }
    });
  window.bookforgeSave = (name, text) => {
    Bookforge.postMessage(JSON.stringify({ endpoint: "export", name, payload: text }));
  };
  document.addEventListener("click", (event) => {
    if (event.target.closest("a.deviceFile")) {
      event.preventDefault();
      Bookforge.postMessage(JSON.stringify({ endpoint: "helper" }));
    }
    if (event.target.closest("nav button")) window.scrollTo(0, 0);
  });
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelector("#records > p").textContent = "最近 20 次制作和检验记录保存在本机，卸载前请导出。";
    document.querySelector("footer").textContent = "书源工坊 · 安卓版　仅用于有权访问的公开网页";
  });
})();
