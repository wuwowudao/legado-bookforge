"""Android adapter for the two JSON5 calls used by the rule parser."""

import json

import json5

Json5Exception = ValueError


def decode(text, maxdepth):
    try:
        obj = json.loads(text)
    except ValueError:
        obj = json5.loads(text)

    def visit(item, depth):
        if not isinstance(item, (dict, list)):
            return
        if depth >= maxdepth:
            raise ValueError("JSON5 嵌套过深")
        for value in item.values() if isinstance(item, dict) else item:
            visit(value, depth + 1)

    visit(obj, 0)
    return obj
