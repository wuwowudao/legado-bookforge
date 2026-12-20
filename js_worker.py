"""One calculation per process, no host callbacks or module loader."""

import json
import sys


RUNTIME = """
    (() => {
      const job = __job;
      delete globalThis.__job;
      const {input, script, env, vars, base} = job;
      const toJSON = JSON.stringify;
      const source = { key:base, bookSourceUrl:base, getKey:()=>base, getVariable:()=>get('_source'), setVariable:v=>put('_source',v) };
      const get = k => vars[k] ?? '';
      const put = (k,v) => (vars[k] = String(v));
      const noop = () => undefined;
      Object.assign(globalThis, env, {result:input, source, src:env.src || input,
          java:{getString:k=>env.extracted?.[k]??"",log:noop,toast:noop,longToast:noop,encodeURI:encodeURIComponent,get,put},
          console:{log:noop}, cache:{get,put}});
      if (Array.isArray(input)) Object.defineProperty(input,'toArray',{value:()=>input});
      const value = (0,eval)(script);
      const out = toJSON([value ?? "",vars]);
      if (out.length>1100000) throw Error('size');
      return out;
    })()
    """


def run():
    import quickjs

    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (192 * 1024**2,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    ctx = quickjs.Context()
    ctx.set_memory_limit(48 * 1024**2)
    ctx.set_max_stack_size(512 * 1024)
    ctx.set_time_limit(0.15)
    data = json.load(sys.stdin)
    ctx.set("__job", ctx.parse_json(json.dumps(data, ensure_ascii=True)))
    return ctx.eval(RUNTIME)


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(run().encode("utf-8"))
    except (quickjs.JSException, ValueError, RuntimeError, MemoryError, TypeError):
        sys.exit(2)
