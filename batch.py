"""Run Bookforge jobs from a manually dispatched GitHub Actions workflow."""

import json
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from engine import make
from verification import verify

ROOT = Path(__file__).resolve().parent
DEMO = "https://www.gushiwen.cn/guwen/"
MAKE, PREFLIGHT, CHECK, REPAIR = "制作书源", "仅预检规则", "联网检验", "修复并复检"
LABELS = {
    "made": "已制作",
    "pending": "待联网",
    "passed": "通过",
    "fixed": "已修复",
    "failed": "未通过",
    "unsupported": "待复核",
    "timeout": "超时待复测",
}
NEXT = {
    MAKE: "drafts.json",
    PREFLIGHT: "pending.json",
    CHECK: "failed.json",
    REPAIR: "failed.json",
}
SCOPE = {
    "阅读默认": {},
    "按已有入口": {},
    "仅搜索": {"discovery": False},
    "仅发现": {"search": False},
}
MAX_BYTES = 32 * 1024 * 1024


class InputError(ValueError):
    """A message safe to print in a workflow log."""


def read_file(base, name):
    base = Path(base)
    if not name or name != Path(name).name or "\\" in name or "\x00" in name:
        raise InputError("请直接填写文件名，不要填写其他目录。")
    path = base / name
    if base.is_symlink() or path.is_symlink() or not path.is_file():
        raise InputError("找不到输入文件，请检查文件名或上次任务的结果。")
    if path.resolve().parent != base.resolve() or path.stat().st_size > MAX_BYTES:
        raise InputError("文件必须位于指定目录中，大小不超过 32 MB。")
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise InputError("无法读取文件，请使用 UTF-8 编码。") from None


def read_json(base, name):
    try:
        return json.loads(read_file(base, name))
    except (json.JSONDecodeError, RecursionError):
        raise InputError("输入文件的 JSON 格式有误。") from None


def load_inputs(task, source, run_id, root=ROOT):
    source = source.strip()
    if run_id:
        if task == MAKE or source or not re.fullmatch(r"[1-9][0-9]{0,19}", run_id):
            raise InputError(
                "只有预检、检验与修复可以填写上次任务的数字 ID，使用时请留空网址和文件名。"
            )
        base = root / "previous"
        meta = read_json(base, "summary.json")
        if (
            not isinstance(meta, dict)
            or str(meta.get("run_id")) != run_id
            or meta.get("task") not in NEXT
        ):
            raise InputError("未找到匹配的书源工坊任务。")
        items = read_json(base, NEXT[meta["task"]])
    elif task == MAKE:
        if source and source.lower().endswith(".txt") and "://" not in source:
            source = read_file(root / "inputs", source.removeprefix("inputs/"))
        else:
            source = source or DEMO
        items = list(dict.fromkeys(re.findall(r"[^\s，]+", source)))
    else:
        if source in ("", "example.json", "example-compat.json"):
            items = read_json(root, source or "example-compat.json")
        elif source.lower().endswith(".json"):
            items = read_json(root / "inputs", source.removeprefix("inputs/"))
        else:
            raise InputError("请填写 inputs 中的 JSON 文件名，留空可用示例。")
        if isinstance(items, dict):
            items = items.get("sources", [items])
    if not isinstance(items, list) or not items:
        raise InputError("没有可处理的条目，请检查上次任务结果或文件内容。")
    return items


def portion(entries, selection):
    if not selection:
        return 1, entries
    m = re.fullmatch(r"([1-9]\d{0,8})-([1-9]\d{0,8})", selection)
    if not m or not int(m[1]) <= int(m[2]) or int(m[1]) > len(entries):
        raise InputError("范围请填写 1-100 这样的起止序号，起点不能超过输入条目数。")
    return int(m[1]), entries[int(m[1]) - 1 : int(m[2])]


def project(source):
    data = source.copy()
    data.pop("safeHeaders", None)
    h = source.get("header")
    if isinstance(h, str):
        try:
            h = json.loads(h)
        except (ValueError, RecursionError):
            h = None
    if isinstance(h, dict):
        data["safeHeaders"] = {
            k: v
            for k, v in h.items()
            if k.lower()
            in {
                "user-agent",
                "accept",
                "accept-language",
                "referer",
                "origin",
                "x-requested-with",
            }
            and isinstance(v, str)
            and not re.search(r"[\r\n]|@js:|<js>", v, re.IGNORECASE)
        }
    return data


def exported(source, result):
    """Only publish a repair after all applicable branches pass."""
    if result["status"] not in ("passed", "fixed"):
        raise ValueError("未通过的书源不可导出")
    item = deepcopy(source)
    if result["status"] == "fixed":
        for section, patch in result["patch"].items():
            item[section] = {**(item.get(section) or {}), **patch}
    item["respondTime"] = result["respondTime"]
    group = item.get("bookSourceGroup")
    if isinstance(group, str):
        stale = {
            "🧪 待验证",
            "⏳ 校验超时",
            "校验超时",
            "搜索链接规则为空",
            "发现规则为空",
        }
        item["bookSourceGroup"] = ",".join(
            g
            for g in re.split("[,，]", group)
            if g.strip() not in stale and "失效" not in g
        )
    comment = item.get("bookSourceComment")
    if isinstance(comment, str):
        item["bookSourceComment"] = "\n\n".join(
            c for c in comment.split("\n\n") if not c.startswith("// Error: ")
        )
    return item


def process(item, task, scope, key, timeout):
    if task == MAKE:
        result = make(item, key)
        draft = result.pop("source", None)
        return result, draft
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("bookSourceUrl"), str)
        or not item["bookSourceUrl"].strip()
    ):
        return {"status": "failed", "error": "缺少有效的 bookSourceUrl"}, None
    options = {"timeout": timeout, **SCOPE[scope]}
    if scope == "阅读默认":
        options["skipEmptySearch"] = False
    if (
        scope == "按已有入口"
        and not str(item.get("searchUrl") or "").strip()
        and str(item.get("exploreUrl") or "").strip()
    ):
        options["search"] = False
    result = verify(
        project(item),
        key,
        repair=task == REPAIR,
        preflight=task == PREFLIGHT,
        explain=True,
        options=options,
    )
    if result["status"] in ("passed", "fixed"):
        return result, exported(item, result)
    return result, item


def write_json(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        errors="backslashreplace",
    )


def run(inputs, run_id, root=ROOT):
    task = inputs.get("task", PREFLIGHT)
    scope = inputs.get("scope", "按已有入口")
    key = (inputs.get("keyword") or "").strip()
    limit = str(inputs.get("timeout", 180))
    if task not in NEXT or scope not in SCOPE or len(key) > 80:
        raise InputError("请核对任务、入口设置和关键词，关键词最多 80 字。")
    if not re.fullmatch(r"[0-9]{1,4}", limit) or not 1 <= int(limit) <= 3600:
        raise InputError("单源超时需为 1 到 3600 秒之间的整数。")
    items = load_inputs(
        task, (inputs.get("source") or ""), (inputs.get("from_run") or "").strip(), root
    )
    start, chosen = portion(items, (inputs.get("selection") or "").strip())

    def work(entry):
        try:
            return process(entry, task, scope, key, int(limit))
        except Exception as exc:  # noqa: BLE001 - isolate one malformed source from the batch
            return {
                "status": "failed",
                "error": "单条处理异常",
                "exception": type(exc).__name__,
            }, entry if isinstance(entry, dict) else None

    retry = str(inputs.get("retry_timeout", "true")).lower()
    if retry not in ("true", "false"):
        raise InputError("超时复测选项无效。")
    results = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for entry in pool.map(work, chosen):
            results.append(entry)
            if len(results) % 25 == 0:
                print(f"进度 {len(results)} / {len(chosen)}", flush=True)

    # Finish all first attempts before retrying. Reuse the original input, never
    # a partially repaired rule, and leave the per-attempt request limits intact.
    indices = [
        i
        for i, (res, _) in enumerate(results)
        if task in (CHECK, REPAIR)
        and retry == "true"
        and res["status"] == "failed"
        and res.get("timeout") is True
    ]
    recovered = 0
    if indices:
        print(f"低并发复测 {len(indices)} 个超时书源", flush=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            for i, (res, source) in zip(
                indices, pool.map(work, (chosen[i] for i in indices))
            ):
                first = results[i][0]
                info = {
                    k: first[k] for k in ("error", "durationMs", "mode") if k in first
                }
                results[i] = ({**res, "firstTimeout": info}, source)
                recovered += res["status"] in ("passed", "fixed")

    outputs, report, counts = {}, [], Counter()
    for i, (result, source) in enumerate(results, start):
        status = result["status"]
        if status == "failed" and result.get("timeout") is True:
            status = "timeout"
        counts[status] += 1
        row = {"序号": i, "状态": LABELS[status], "详情": result}
        if source:
            row.update(
                {
                    "书源名": source.get("bookSourceName"),
                    "网址": source.get("bookSourceUrl"),
                }
            )
            kind = {
                "made": "drafts",
                "fixed": "passed",
                "passed": "passed",
                "failed": "failed",
                "pending": "pending",
                "unsupported": "device",
                "timeout": "timeout",
            }[status]
            outputs.setdefault(kind, []).append(source)
            if kind != "device" and any(
                b["status"] == "unsupported" for b in result.get("branches", [])
            ):
                outputs.setdefault("device", []).append(source)
        report.append(row)
    dest = root / "exports"
    dest.mkdir(exist_ok=False)
    follow = NEXT[task]
    write_json(dest / "report.json", report)
    for name, entries in outputs.items():
        write_json(dest / (name + ".json"), entries)
    stats = {LABELS[k]: v for k, v in counts.items()}
    summary = {
        "run_id": run_id,
        "task": task,
        "scope": scope if task != MAKE else None,
        "total": len(items),
        "start": start,
        "count": len(report),
        "stats": stats,
        "retried": len(indices),
        "recovered": recovered,
        "next_file": follow if (dest / follow).exists() else None,
    }
    write_json(dest / "summary.json", summary)
    return summary


def markdown(summary):
    lines = [
        "## 书源工坊 · " + summary["task"],
        "",
        f"任务 ID `{summary['run_id']}`",
        "",
        f"共 {summary['total']} 条，本次从第 {summary['start']} 条开始处理 {summary['count']} 条。",
        "",
        "| 结果 | 数量 |",
        "| --- | ---: |",
    ]
    lines.extend(f"| {name} | {n} |" for name, n in summary["stats"].items())
    lines.extend(
        [
            "",
            "下载本次运行的 **bookforge-result** 获取逐条报告与分类结果。只有 `passed.json` 包含检验通过或复检成功的书源。",
        ]
    )
    if summary.get("retried"):
        lines.append(
            f"首轮超时后复测 {summary['retried']} 条，其中 {summary['recovered']} 条通过。"
        )
    if LABELS["timeout"] in summary["stats"]:
        lines.append("超时项单列在 `timeout.json`，请换网络复测或用阅读客户端核对。")
    if summary["task"] == PREFLIGHT:
        lines.append("本次仅检查规则，未访问书源站点，也未运行书源脚本。")
    if summary["next_file"]:
        lines.append(
            f"继续处理 `{summary['next_file']}` 时，在下一次运行中填入本次任务 ID，并留空网址和文件名。"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    event = json.loads(
        Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")
    )
    try:
        result = run(event["inputs"], os.environ["GITHUB_RUN_ID"])
    except InputError as exc:
        raise SystemExit(str(exc)) from None
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as output:
        output.write(markdown(result))
    print("已完成", result["count"], "条。", result["stats"])
