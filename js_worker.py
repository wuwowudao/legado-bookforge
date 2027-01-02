"""One calculation per process, no host callbacks or module loader."""

import json
import sys

try:
    import quickjs
except ImportError:  # Android runs this worker in an isolated V8 or QuickJS process.
    quickjs = None


RUNTIME = r"""
    (() => {
      const job = __job;
      delete globalThis.__job;
      const {input, script, env, vars, base} = job;
      const host = job.host || {};
      const toJSON = JSON.stringify;
      if (host.clock) {
        const Clock = Date;
        const Now = function (...args) {
          if (!new.target) return new Clock(host.clock).toString();
          return args.length ? new Clock(...args) : new Clock(host.clock);
        };
        Now.prototype=Clock.prototype;
        Object.setPrototypeOf(Now,Clock);
        Now.now=()=>host.clock;
        globalThis.Date=Now;
        let seed=host.seed;
        Math.random=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
      }
      const get = k => Object.prototype.hasOwnProperty.call(vars,k) ? vars[k] :
        (k === "key" || k === "page") ? String(env[k] ?? "") : "";
      const put = (k,v) => (vars[k] = String(v));
      const noop = () => undefined;
      const ruleContent = {webJs: env.contentWebJs || "", getWebJs: () => env.contentWebJs || ""};
      const source = {ruleContent, getContentRule: () => ruleContent, get: k => get("source:" + k), put: (k,v) => put("source:" + k,v),
          // The direct checker has no account store. Public rules can read
          // an empty, transient map without receiving credentials or cookies.
          getLoginInfoMap: () => new HashMap(),
          getLoginHeader: () => null, getLoginHeaderMap: () => null,
          refreshExplore: () => call("refreshExplore", ""),
          header: env.safeHeaders, putVariable: v => put("_source", v),
          bookSourceName: env.bookSourceName ?? "", bookSourceType: env.bookSourceType, key: base, bookSourceUrl: base, getKey: () => base,
          getVariable: () => get('_source'), setVariable: v => put('_source', v)};

      // 宿主调用：命中缓存就返回，未命中抛出一次性请求，由外层补齐后重跑。
      let pending;
      const call = (kind, payload) => {
        const key = kind + "\u0000" + payload;
        if (Object.prototype.hasOwnProperty.call(host, key)) {
          if (kind === "ajax" && host[key]?.unavailable) throw Error("Text unavailable");
          return host[key];
        }
        // After the catalog sample budget, keep cached pages readable.
        // New probes are local failures the rule may explicitly handle.
        if (kind === "ajax" && host.ajaxExhausted) throw Error("Catalog sample limit");
        // User try/catch must not swallow the request to the host.
        pending ??= {kind, payload};
        throw new Error("Host request pending");
      };

      const utf8 = s => {
        const out = [];
        for (const ch of String(s)) {
          let c = ch.codePointAt(0);
          if (c < 0x80) out.push(c);
          else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
          else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
          else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
        }
        return out;
      };
      const B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
      const b64encode = text => {
        const bytes = utf8(text);
        let out = "";
        for (let i = 0; i < bytes.length; i += 3) {
          const a = bytes[i], b = bytes[i+1], c = bytes[i+2];
          out += B64[a >> 2] + B64[((a & 3) << 4) | ((b ?? 0) >> 4)];
          out += b === undefined ? "=" : B64[((b & 15) << 2) | ((c ?? 0) >> 6)];
          out += c === undefined ? "=" : B64[c & 63];
        }
        return out;
      };
      const b64decode = text => {
        const clean = String(text).replace(/[^A-Za-z0-9+/]/g, "");
        const bytes = [];
        for (let i = 0; i < clean.length; i += 4) {
          const n = (B64.indexOf(clean[i]) << 18) | (B64.indexOf(clean[i+1]) << 12) |
                    ((B64.indexOf(clean[i+2]) & 63) << 6) | (B64.indexOf(clean[i+3]) & 63);
          bytes.push((n >> 16) & 255, (n >> 8) & 255, n & 255);
        }
        bytes.length = Math.floor(clean.length * 3 / 4);
        let out = "";
        for (let i = 0; i < bytes.length;) {
          const b = bytes[i];
          if (b < 0x80) { out += String.fromCharCode(b); i += 1; }
          else if (b < 0xe0) { out += String.fromCharCode(((b & 31) << 6) | (bytes[i+1] & 63)); i += 2; }
          else if (b < 0xf0) { out += String.fromCharCode(((b & 15) << 12) | ((bytes[i+1] & 63) << 6) | (bytes[i+2] & 63)); i += 3; }
          else {
            const c = (((b & 7) << 18) | ((bytes[i+1] & 63) << 12) | ((bytes[i+2] & 63) << 6) | (bytes[i+3] & 63)) - 0x10000;
            out += String.fromCharCode(0xd800 + (c >> 10), 0xdc00 + (c & 1023));
            i += 4;
          }
        }
        return out;
      };
      const md5 = text => {
        const bytes = utf8(text), s = [7,12,17,22,5,9,14,20,4,11,16,23,6,10,15,21];
        const K = [], M = [];
        for (let i = 0; i < 64; i++) K.push(Math.floor(Math.abs(Math.sin(i + 1)) * 4294967296) | 0);
        let a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
        const data = bytes.slice();
        const bitLen = bytes.length * 8;
        data.push(0x80);
        while (data.length % 64 !== 56) data.push(0);
        for (let i = 0; i < 8; i++) data.push((bitLen / Math.pow(2, 8 * i)) & 255);
        const rotl = (x, c) => ((x << c) | (x >>> (32 - c)));
        for (let off = 0; off < data.length; off += 64) {
          M.length = 0;
          for (let i = 0; i < 16; i++) {
            M.push(data[off+i*4] | (data[off+i*4+1] << 8) | (data[off+i*4+2] << 16) | (data[off+i*4+3] << 24));
          }
          let A = a0, B = b0, C = c0, D = d0;
          for (let i = 0; i < 64; i++) {
            let F, g;
            if (i < 16) { F = (B & C) | (~B & D); g = i; }
            else if (i < 32) { F = (D & B) | (~D & C); g = (5*i + 1) % 16; }
            else if (i < 48) { F = B ^ C ^ D; g = (3*i + 5) % 16; }
            else { F = C ^ (B | ~D); g = (7*i) % 16; }
            F = (F + A + K[i] + M[g]) | 0;
            A = D; D = C; C = B;
            B = (B + rotl(F, s[(i >> 4) * 4 + (i % 4)])) | 0;
          }
          a0 = (a0 + A) | 0; b0 = (b0 + B) | 0; c0 = (c0 + C) | 0; d0 = (d0 + D) | 0;
        }
        const hex = n => { let out = ""; for (let i = 0; i < 4; i++) out += ((n >> (i*8)) & 255).toString(16).padStart(2, "0"); return out; };
        return hex(a0) + hex(b0) + hex(c0) + hex(d0);
      };
      const pad = n => String(n).padStart(2, "0");
      const timeFormat = t => {
        const d = new Date(Number(t) || Date.now());
        return d.getFullYear() + "/" + pad(d.getMonth() + 1) + "/" + pad(d.getDate()) + " " +
               pad(d.getHours()) + ":" + pad(d.getMinutes());
      };

      // org.jsoup：选择交给宿主（bs4），这里只做一层薄壳。
      const elementInfo = new WeakMap();
      const classNames = attrs => {
        const names = String(attrs.class || "").split(/\s+/).filter(Boolean);
        const unique = asList(Array.from(new Set(names)));
        Object.defineProperty(unique, "contains", {value: k=>unique.includes(k)});
        return unique;
      };
      const ancestor = (row, i) => {
        const p = row.parentTable[row.trail[i]];
        if (!p) {
          if (row.truncatedTrail) throw new RangeError();
          return null;
        }
        return {
          attr: k=>String(p.attrs[k] ?? ""), classNames: ()=>classNames(p.attrs),
          parent: ()=>ancestor(row,i+1),
          selectFirst: css=>{
            if (!Object.hasOwn(p.lookups,css)) throw new TypeError();
            return p.lookups[css] ? el(p.lookups[css]) : null;
          },
        };
      };
      const el = data => {
        const element = {
          toJSON: () => data.outerHtml, text: () => data.text, ownText: () => data.own.trim(), toString: () => data.outerHtml,
          attr: k => String(data.attrs[k] ?? ""),
          attributes: () => Object.entries(data.attrs).map(([k,v]) => ({
            getKey:()=>k, getValue:()=>v, toString:()=>k+'="'+v+'"',
          })),
          classNames: () => classNames(data.attrs),
          parent: () => data.trail ? ancestor(data,0) : ({attr: k=>String(data.parentAttrs[k] ?? "")}),
          parents: () => ({contains: node => (data.ancestors || []).includes(elementInfo.get(node)?.order)}),
          html: () => data.html, outerHtml: () => data.outerHtml,
          select: sel => {
            const css = String(sel);
            const rows = data.lookups && Object.hasOwn(data.lookups,css) ? data.lookups[css] :
              css === "a" && data.links != null ? data.links :
              JSON.parse(call("select", toJSON({html: data.outerHtml, css})));
            return collection(rows, () => {
              data.html = call("remove", toJSON({html: data.html, css}));
            });
          },
          selectFirst: sel => element.select(sel).first(),
          tagName: () => data.tag, id: () => data.id || "", className: () => data.cls || "",
        };
        elementInfo.set(element, data);
        return element;
      };
      const collection = (rows, remove) => {
        if (rows[0]?.parentTable) {
          for (const row of rows) row.parentTable = rows[0].parentTable;
        }
        const list = rows.map(el);
        // A numbered catalog often selects one top-level row at a time.
        // Avoid serializing the whole catalog for every lookup. A nested
        // match or truncated HTML must still go through the CSS engine.
        let flatIds;
        const methods = {
          size: () => list.length,
          isEmpty: () => list.length === 0,
          get: i => list[i] ?? null,
          first: () => list[0] ?? null, last: () => list.at(-1) ?? null,
          text: () => list.map(x => x.text()).join(" ").replace(/\s+/g, " ").trim(),
          html: () => list.map(x => x.html()).join(""),
          outerHtml: () => list.map(x => x.outerHtml()).join(""),
          attr: k => (list.length ? list[0].attr(k) : ""),
          eachText: () => list.map(x => x.text()),
          toArray: () => list,
          toJSON: () => list.map(x => x.outerHtml()),
          toString: () => list.map(x => x.outerHtml()).join(""),
          select: sel => {
            const byId = /^\[data-id=([0-9]{1,30})\]$/.exec(String(sel));
            if (byId && flatIds === undefined) {
              flatIds = rows.every(r => typeof r.html === "string" &&
                r.html.length < 20000 && !/data-id/i.test(r.html));
            }
            let selected;
            if (byId && flatIds)
              selected = collection(rows.filter(r=>r.attrs["data-id"] === byId[1]).slice(0,40));
            else if (sel === "a" && rows.every(r=>r.links))
              selected = collection(rows.flatMap(r=>r.links));
            else
              selected = Jsoup.parse(methods.outerHtml()).select(sel);
            Object.defineProperty(selected, "remove", {
              value: () => list.forEach(x => x.select(sel).remove()),
            });
            return selected;
          },
          remove: index => Number.isInteger(index) ? list.splice(index, 1)[0] : remove?.(),
        };
        for (const [key, value] of Object.entries(methods))
          Object.defineProperty(list, key, {value, configurable: true});
        return list;
      };
      const localSelect = (node, css) => {
        if (elementInfo.has(node)) {
          const v=elementInfo.get(node);
          if (v.tag===css) return collection([v]);
          if ((css==="a" || css===v.tag+">a") && v.links) return collection(v.links);
        }
        return collection(JSON.parse(call("select",toJSON({html:String(node), css:String(css)}))));
      };
      const Jsoup = {parse: html => ({
        selectFirst(sel) { return this.select(sel).first(); },
        select: sel => {
          const list = localSelect(html,sel);
          const drop = list.remove;
          Object.defineProperty(list, "remove", {configurable:true, value: index => {
            if (Number.isInteger(index)) return drop(index);
            html = call("remove", toJSON({html:String(html),css:String(sel)}));
          }});
          return list;
        },
        text: () => String(html).replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim(),
        body: () => ({text: () => String(html).replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim()}),
        html: () => String(html), outerHtml: () => String(html),
      })};

      const getPayload = (url, headers) => toJSON([String(url || ""),
        headers && typeof headers === "object" && !Array.isArray(headers) ? headers : null]);
      const request = (url, headers) => call("ajax", getPayload(url, headers));
      const toNumChapter = title => {
        const match = /第([零〇一二两三四五六七八九十百千万0-9]{1,16})章/.exec(title);
        if (!match) return title;
        const units = {十: 10, 百: 100, 千: 1000, 万: 10000};
        let total = 0, section = 0, number = 0;
        for (const ch of match[1].replace(/两/g, "二").replace(/〇/g, "零")) {
          const unit = units[ch];
          if (unit === 10000) {
            total += (section + number || 1) * unit;
            section = number = 0;
          } else if (unit) {
            section += (number || 1) * unit;
            number = 0;
          } else {
            const digit = "零一二三四五六七八九".indexOf(ch);
            number = 10 * number + (digit < 0 ? Number(ch) : digit);
          }
        }
        return "第" + (total + section + number) + "章";
      };
      const asList = list => Object.defineProperties(list.slice(), {
        toArray: {value: function () { return this; }},
        get: {value: function (i) { return this[i]; }},
        size: {value: function () { return this.length; }},
        isEmpty: {value: function () { return this.length === 0; }},
      });
      let queryPage = null, queryRow = null;
      const query = (method, selector, page = queryPage) =>
        call("query", toJSON([method, String(selector), page]));
      const connect = (url, headers) => asResponse(call("connect", getPayload(url, headers)));
      const asResponse = response => {
        const urlValue = () => response.url;
        return {
          raw() { return this; },
          request() { return this; },
          body: () => response.body, toString: () => response.body,
          code: () => 200, url: urlValue,
          header: name => response.redirected && /^location$/i.test(name) ? response.url : null,
          headers: name => response.redirected && /^location$/i.test(name) ? [response.url] : [],
        };
      };
      // An inert argument list is allowed. Page text is never used as code.
      const invalidData = () => call("invalidData", "");
      // Only project the fields consumed by the direct checker. Keep page
      // text as data, and pass numeric identifiers to declared URL builders.
      const __bfNovelTools = (text, detail, webpage, defaults, chapterPage, chapterData) => {
        const unpack = raw => {
          const response = typeof raw === "string" ? JSON.parse(raw) : raw;
          if (response?.code !== 200 || response.data == null) return invalidData();
          return response;
        };
        return {
          settings: defaults(), environment: {},
          getNovels() {
            const {count, data} = unpack(text);
            if (!Array.isArray(data) || !Number.isInteger(count) || count < data.length)
              return invalidData();
            return data;
          },
          handNovels(rows) {
            return rows.map(row => {
              if (typeof row?.name !== "string" || !/^[0-9]{1,18}$/.test(String(row.id))
                  || !(typeof row.id === "string" || Number.isSafeInteger(row.id)))
                return invalidData();
              const url = row.latest_chapters === undefined ? detail : webpage;
              return {...row, title:row.name.trim(), detailedUrl:url(row.id)};
            });
          },
          formatNovels: rows => rows,
          getNovelRes(raw, type) {
            // The declared public page and API must identify the same
            // chapter. Use the normal GET bridge with its host checks.
            if (type === "content" && typeof raw === "string" && /^\s*</.test(raw)) {
              const url = env.baseUrl;
              const m = /^https:\/\/[a-zA-Z0-9.-]+\/zh\/novel\/(\d{1,18})\/chapter\/(\d{1,18})$/.exec(url);
              if (!m || chapterPage(m[1],m[2]) !== url) return invalidData();
              const api = chapterData(m[1],m[2]);
              if (typeof api !== "string" || !/^https:\/\/[a-zA-Z0-9.-]+\/api\/zh\/novel\/\d+\/chapter\/\d+$/.test(api)
                  || !api.endsWith("/novel/" + m[1] + "/chapter/" + m[2])
                  || api !== detail(m[1]) + "/chapter/" + m[2]) return invalidData();
              raw = request(api);
            }
            const {data} = unpack(raw);
            if (type === "catalog" ? Array.isArray(data) :
                (type === "detail" || type === "content") && typeof data === "object" && !Array.isArray(data))
              return data;
            return invalidData();
          },
        };
      };
      const __bfSearchContent = text => {
        const match = /^\s*search\s*\(([\s\S]*)\)\s*;?\s*$/.exec(String(text));
        if (!match) return invalidData();
        let arg;
        try { arg = JSON.parse(match[1]); } catch (_) { return invalidData(); }
        if (!arg || !Object.hasOwn(arg, "content")) return invalidData();
        return arg.content;
      };
      const __bfAppendCategory = (first, second, index, item) => {
        const list = index === 1 || index === "1" ? first :
                     index === 2 || index === "2" ? second : null;
        if (!Array.isArray(list)) return invalidData();
        return list.push(item);
      };
      const __bfData = (literal, handlers) => {
        const m = /^\s*([A-Za-z]+)\(([\s\S]*)\)\s*;?\s*$/.exec(String(literal));
        if (!m || !Object.hasOwn(handlers,m[1]) || !["d","x","decryptFunc"].includes(m[1]))
          return invalidData();
        let args;
        try { args = JSON.parse("[" + m[2] + "]"); }
        catch (_) { return invalidData(); }
        const f = handlers[m[1]];
        if (typeof f !== "function" || args.length !== f.length || !args.length ||
            args.length > 4 || !args.every(x => typeof x === "string")) return invalidData();
        return f(...args);
      };
      const __bfOrder = (text, n) => {
        const m = /\boriginalOrder\s*=\s*([^;]*);/.exec(String(text));
        if (!m || m[1].length > 30000 || !/^\[[0-9,\s]*\]\s*$/.test(m[1])) return invalidData();
        let a;
        try { a=JSON.parse(m[1]); } catch (_) { return invalidData(); }
        if (a.length > 3000 || (n !== undefined && n !== a.length) ||
            new Set(a).size !== a.length ||
            !a.every(i=>Number.isInteger(i) && i>=0 && i<a.length)) return invalidData();
        return a;
      };
      const __bfFields = text => {
        const re = /var\s+(\w{1,40})\s*=\s*"(\w{1,512})";/gy;
        let m, end=0;
        while ((m=re.exec(text))) {
          if (Object.hasOwn(globalThis,m[1]) || ["__proto__","prototype","constructor"].includes(m[1]))
            return invalidData();
          globalThis[m[1]]=m[2]; end=re.lastIndex;
        }
        if (!end || end !== text.length) return invalidData();
      };
      const bytes64 = s => {
        const base64=String(s);
        // Keep the bridge payload data-only. Decode lazily for Java byte[]
        // indexing, including signed bytes and Array.from on a returned value.
        let data;
        const length = Math.floor(base64.replace(/[=\s]/g,"").length*3/4);
        return new Proxy({base64}, {get(target, prop) {
          if (prop === "length") return length;
          if (prop === "toString") return () => b64decode(base64);
          if (typeof prop === "string" && /^(0|[1-9]\d{0,6})$/.test(prop)) {
            if (+prop >= length) return undefined;
            data ??= Int8Array.from(byteString(base64));
            return data[prop];
          }
          return Reflect.get(target, prop);
        }});
      };
      const strBytes = s => bytes64(b64encode(String(s)));
      const codec = (action,text,key,spec,iv="") =>
        call("codec",toJSON([action,text,key,spec,iv]));
      const decodeText = (text,key,spec,iv)=>codec("decode",text,key,spec,iv);
      const symmetric = (spec,key,iv) => ({
        decryptStr: text=>decodeText(text,key,spec,iv),
        // Mirror Java byte[] for Array.from, using the existing provider.
        encrypt: text=>Int8Array.from(byteString(codec("encode",text,key,spec,iv))),
        encryptBase64: text=>codec("encode",text,key,spec,iv),
        encryptHex: text=>codec("hex",text,key,spec,iv),
      });
      const CryptoJS = {
        MD5: text=>md5(String(text)),
        enc:{Utf8:{parse:strBytes}, Base64:{parse:bytes64}},
        mode:{CBC:"CBC"}, pad:{Pkcs7:"PKCS7Padding",ZeroPadding:"ZeroPadding"},
        AES:{decrypt:(text,key,opts={})=>{
          const value = decodeText(text.ciphertext ?? text,key,
            "AES/"+(opts.mode ?? "CBC")+"/"+(opts.padding ?? "PKCS7Padding"),opts.iv);
          return {toString:()=>value};
        }},
      };
      const byteString = (text) => {
        const data = String(text).replace(/\s/g,"").replace(/=+$/,"");
        if (!/^[A-Za-z\d+/]*$/.test(data) || data.length%4===1 || data.length > 1500000)
          return invalidData();
        const out=[];
        let n=0, bits=0;
        for(const c of data) {
          n=(n<<6)|B64.indexOf(c); bits+=6;
          if(bits>=8) out.push((n>>(bits-=8))&255);
        }
        return out;
      };
      const byteValue = bytes => {
        let b64="";
        for(let i=0;i<bytes.length;i+=3){
          const n=(bytes[i]<<16)|((bytes[i+1]||0)<<8)|(bytes[i+2]||0);
          b64+=B64[(n>>18)&63]+B64[(n>>12)&63]+
            (i+1<bytes.length?B64[(n>>6)&63]:"=")+(i+2<bytes.length?B64[n&63]:"=");
        }
        return bytes64(b64);
      };
      // These are plain JavaScript value adapters. They have no class loader,
      // reflection, native callbacks, network access or persistent state.
      function JString(value) {
        const s = value?.base64 !== undefined ? b64decode(value.base64) : String(value);
        return new.target ? new String(s) : s;
      }
      function ByteSpec(bytes) {
        if (!Array.isArray(bytes) && !(bytes instanceof Int8Array)) return bytes;
        if (bytes.length > 1100000) throw new RangeError();
        for (const n of bytes) {
          if (!Number.isInteger(n) || n < -128 || n > 255) throw new TypeError();
        }
        return byteValue(Array.from(bytes, n=>n&255));
      }
      function HashMap() {
        const obj=Object.create(null);
        Object.defineProperties(obj,{put:{value:(k,v)=>obj[k]=v},get:{value:k=>obj[k]}});
        return obj;
      }
      const __bfLegacy={
        HashMap, ArrayList, JString, SecretKeySpec:ByteSpec, IvParameterSpec:ByteSpec,
        Base64:{
          getDecoder:()=>({decode:s=>bytes64(JString(s))}),
          decode:s=>bytes64(JString(s)), encodeToString:s=>s.base64, NO_WRAP:2,
        },
        Integer:{parseInt(value, radix=10) {
          const text = String(value);
          if (!Number.isInteger(radix) || radix < 2 || radix > 36 ||
              !/^[+-]?[0-9A-Za-z]{1,64}$/.test(text)) throw new TypeError();
          const digits = text.replace(/^[+-]/,"");
          for (const ch of digits) {
            if (Number.isNaN(Number.parseInt(ch, radix))) throw new TypeError();
          }
          const n = Number.parseInt(text, radix);
          if (n < -2147483648 || n > 2147483647) throw new RangeError();
          return n || 0;
        }},
        Arrays:{copyOfRange:(s,a,b)=>{
          if (!Array.isArray(s)) return byteValue(byteString(s.base64).slice(a,b));
          if (!Number.isInteger(a) || !Number.isInteger(b) || a < 0 ||
              b < a || b > s.length || b-a > 1100000) throw new RangeError();
          return ByteSpec(s.slice(a,b));
        }},
        Cipher:{ENCRYPT_MODE:1,DECRYPT_MODE:2,getInstance(spec){
          let direction,key,iv;
          return {
            init:(mode,k,v)=>{direction=mode;key=k;iv=v;},
            doFinal:value=>{
              if(direction===2) return decodeText(value,key,spec,iv);
              if(direction===1) return bytes64(codec("encode",value,key,spec,iv));
              return invalidData();
            }
          };
        }},
      };
      Object.defineProperty(String.prototype,"getBytes",{value:function(){return strBytes(this);}});
      const java = {
        hexDecodeToByteArray:s=>{
          if(!/^(?:[0-9a-f]{2})*$/i.test(s)) return invalidData();
          return byteValue((String(s).match(/../g)||[]).map(x=>parseInt(x,16)));
        },
        strToBytes: strBytes,
        base64DecodeToByteArray: bytes64,
        HMacHex: (text,spec,key)=>codec("hmac",text,key,spec),
        HMacBase64: (text,spec,key)=>codec("hmac64",text,key,spec),
        createSymmetricCrypto: symmetric,
        aesBase64DecodeToString: decodeText,
        desBase64DecodeToString: decodeText,
        desEncodeToBase64String: (text,key,spec,iv)=>codec("encode",text,key,spec,iv),
        toNumChapter,
        setContent: html => {
          queryPage = String(html);
          // Reuse the host's parsed row for simple lookups. Long chapter lists
          // otherwise require several worker round trips per link.
          queryRow = queryPage.length < 24000 ? elementInfo.get(html) : null;
        },
        getStringList: (k, page) => asList(query("getStringList", k, page)),
        getString: (k, page) => {
          if (queryRow && page === undefined) {
            if (k === "text" && queryRow.label != null) return queryRow.label;
            if ((k === "href" || k === "src") && (queryRow.attrs[k] ?? "").length < 500)
              return (queryRow.attrs[k] ?? "").trim();
          }
          return query("getString", k, page);
        },
        startBrowser: () => call("interactive", ""),
        open: () => call("interactive",""),
        refreshExplore: () => call("refreshExplore", ""),
        showBrowser: () => call("interactive",""),
        openUrl: () => call("interactive",""),
        searchBook: () => call("interactive",""),
        androidId: () => "",
        getCookie: () => "",
        digestHex: (s, algorithm) => call("digest", toJSON([String(s), String(algorithm)])),
        startBrowserAwait: () => call("interactive", ""),
        webView: (html, url, script) => {
          if (html || (script && script !== env.contentWebJs)) throw Error("Unsupported WebView arguments");
          if (script) return call("webView", toJSON([String(url), script]));
          return call("webView", String(url));
        },
        hexDecodeToString: s => {
          if (!/^(?:[0-9a-f]{2})*$/i.test(s)) throw Error("invalid hex");
          return decodeURIComponent(String(s).replace(/../g, "%$&"));
        },
        getElement: k => collection(query("getElement", k)),
        log: noop, toast: noop, longToast: noop, reUiView: noop,
        encodeURI: (s, charset = "UTF-8") => call("encode", toJSON([String(s), charset])),
        encodeURIComponent,
        put,
        get: (key, ...args) => args.length ? connect(key, args[0]) : /^https?:\/\//i.test(key) ? request(key) : get(key),
        ajax: request, ajaxAll: urls => Array.from(urls, connect), connect,
        post: (url, body, ...args) => {
          const value = call("post", toJSON([String(url || ""), String(body ?? ""), !!args.length, args[0]]));
          return args.length ? asResponse(value) : value;
        },
        getElements: (html, css) => {
          if (css !== undefined)
            return collection(JSON.parse(call("select", toJSON({html: String(html), css: String(css)}))));
          // A class existence check on every row need not launch another
          // worker. Resolve the full list only if the script reads its items.
          if (queryRow?.classes && /^class\.[a-zA-Z_][\w-]*$/.test(html)) {
            if (!queryRow.classes.includes(html.slice(6))) return asList([]);
            const page = queryPage;
            const rows = [];
            let loaded = false;
            const load = () => {
              if (!loaded) {
                const list = asList(query("getElements", html, page).map(el));
                Object.defineProperties(rows, Object.getOwnPropertyDescriptors(list));
                loaded = true;
              }
              return rows;
            };
            return new Proxy(rows, {
              get(_, key) {
                if (!loaded && key === "isEmpty") return () => false;
                return load()[key];
              },
              ownKeys: () => Reflect.ownKeys(load()),
              getOwnPropertyDescriptor: (_, k) => Object.getOwnPropertyDescriptor(load(), k),
              set: (_, k, v) => Reflect.set(load(), k, v),
              deleteProperty: (_, k) => Reflect.deleteProperty(load(), k),
            });
          }
          const method = (script.includes(".attributes(") || /\.select\(\s*["']a["']\s*\)/.test(script)) ? "elementsWithLinks" : "getElements";
          return asList(query(method, html).map(el));
        },
        t2s: text => call("t2s", String(text ?? "")),
        s2t: text => call("s2t", String(text ?? "")),
        md5Encode: s => md5(String(s)), md5Encode16: s => md5(String(s)).slice(8, 24),
        base64Encode: s => b64encode(String(s)),
        base64Decode: s => b64decode(String(s)),
        strToBase64: s => b64encode(String(s)),
        base64DecodeToString: s => b64decode(String(s)),
        base64DecodeBase64: s => b64decode(String(s)),
        timeFormat: t => timeFormat(t), timeFormatUTC: t => timeFormat(t),
        randomUUID: () => "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, c => {
          const r = Math.random() * 16 | 0;
          return (c === "x" ? r : ((r & 3) | 8)).toString(16);
        }),
      };
      const cookie = {
        getKey: () => "", getCookie: () => "", setCookie: noop, removeCookie: noop,
        setCookieWithExpires: noop, getHeader: () => "",
      };

      function ArrayList() {
        const values = asList([]);
        Object.defineProperty(values, "add", {value(v) { this.push(v); return true; }});
        return values;
      }
      Object.assign(globalThis, env, {
        __bfNovelTools,
        __bfData, __bfSearchContent, __bfAppendCategory, __bfOrder, __bfFields, CryptoJS, __bfLegacy,
        __bfLength: value => typeof value === "string" || value instanceof String
          ? value.length : value.length(),
        __bfUnavailable: () => call("unavailable", ""),
        __bfRejectHeaderWrite: () => call("headerWrite", ""),
        __bfLiteral: text=>call("literal", String(text)),
        result: host.row ? el(host.row) : input, source, src: env.src || input, java, cookie,
        // The file cache lives only in the bounded variables for this entry.
        // No file paths or persistent storage are exposed to scripts.
        cache: {get, put,
          getFromMemory: key => Object.hasOwn(vars, "memory:" + key) ? get("memory:" + key) : null,
          putMemory: (key, value) => { put("memory:" + key, value); },
          deleteMemory: key => { delete vars["memory:" + key]; },
          getFile: key => Object.hasOwn(vars, "file:" + key) ? get("file:" + key) : null,
          putFile: (key, value) => put("file:" + key, value),
        },
        org: {jsoup: {Jsoup: Jsoup}}, org_jsoup: {Jsoup: Jsoup},
        Packages: {jsoup: {Jsoup: Jsoup}, org: {jsoup: {Jsoup: Jsoup}}, java: {util: {ArrayList}}},
        console: {log: noop, warn: noop, error: noop, info: noop},
      });
      // Discovery filters are local to this check. Keep methods out of
      // enumeration and never persist a source's choices to disk.
      let info;
      if (host.infoMap) {
        info = Object.assign(Object.create(null), host.infoMap);
        Object.defineProperties(info, {
          get: {value: key => key === undefined ? info : info[key]},
          put: {value(key, value) {
            const previous = info[key];
            info[key] = value;
            return previous;
          }},
          remove: {value(key) {
            const previous = info[key];
            delete info[key];
            return previous;
          }},
          containsKey: {value: key => Object.prototype.propertyIsEnumerable.call(info, key)},
          clear: {value: () => { for (const key of Object.keys(info)) delete info[key]; }},
          save: {value: noop}, saveNow: {value: noop},
        });
        globalThis.infoMap = info;
      }
      if (Array.isArray(input)) globalThis.result = host.rows ? collection(host.rows) : asList(input);
      env.chapter.isVip = ()=>Boolean(env.chapter.vip);
      env.book.getVariable = k=>get("book:"+k);
      env.book.putVariable = (k,v)=>put("book:"+k,v);
      // WebView isolates and QuickJS do not supply browser Base64 globals.
      globalThis.atob ??= text => {
        const bytes = byteString(text);
        let result = "";
        for (let i = 0; i < bytes.length; i += 4096)
          result += String.fromCharCode(...bytes.slice(i,i+4096));
        return result;
      };
      globalThis.btoa ??= text => {
        const s = String(text);
        if (/[^\x00-\xff]/.test(s)) throw new TypeError();
        return byteValue(Array.from(s, c=>c.charCodeAt(0))).base64;
      };
      const parse = JSON.parse;
      let jsonError;
      JSON.parse = (text, reviver) => {
        try {
          return parse(typeof text === "string" ? text.replace(/^\uFEFF/, "") : text, reviver);
        } catch (e) {
          jsonError = e;
          throw e;
        }
      };
      let value;
      try {
        value = (0,eval)(script);
      } catch (error) {
        // Never send exception messages, script source or page contents across
        // the bridge. A pending host operation takes precedence over errors.
        if (!pending) return toJSON({scriptError:
          jsonError && error === jsonError ? "json" :
          error instanceof ReferenceError ? "reference" :
          error instanceof TypeError ? "type" :
          error instanceof SyntaxError ? "syntax" :
          error instanceof RangeError ? "range" : "rule"});
      }
      if (pending) return toJSON({host: pending});
      try {
        const reply = [value ?? "", vars];
        if (info) reply.push(info);
        const out = toJSON(reply);
        return out.length > 1100000 ? toJSON({scriptError:"size"}) : out;
      } catch (_) {
        return toJSON({scriptError:"result"});
      }
    })()
    """


def run():
    if quickjs is None:
        raise RuntimeError("quickjs 不可用")
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (192 * 1024**2,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    ctx = quickjs.Context()
    ctx.set_memory_limit(96 * 1024**2)
    ctx.set_max_stack_size(512 * 1024)
    ctx.set_time_limit(1.0)
    data = json.load(sys.stdin)
    ctx.set("__job", ctx.parse_json(json.dumps(data, ensure_ascii=True)))
    return ctx.eval(RUNTIME)


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(run().encode("utf-8"))
    except Exception:
        sys.exit(2)
