"""XPath 1.0 on Android without page-size-specific native XML libraries."""

from copy import copy
from itertools import islice
from xml.etree import ElementTree

import html5lib
from elementpath import (
    ElementNode as XPathElement,
    ElementPathError as XPathError,
    XPath1Parser,
    XPathContext,
    XPathNode,
    build_node_tree,
)

__all__ = [
    "XPathElement",
    "XPathError",
    "compile_xpath",
    "xpath_html",
    "xpath_text",
    "xpath_values",
]


def compile_xpath(expr):
    return XPath1Parser().parse(expr)


def xpath_html(node):
    # A sibling's leading whitespace/text is outside this row. Keep the
    # original tree intact for sibling axes used by other extraction rules.
    element = copy(node.value)
    element.tail = None
    return ElementTree.tostring(element, encoding="unicode", method="html")


def xpath_text(node):
    return node.string_value


def xpath_values(query, root, limit):
    if not isinstance(root, XPathElement):
        # Parse the supplied text as HTML, never as an XML file or a URL.
        doc = html5lib.parse(root, treebuilder="etree", namespaceHTMLElements=False)
        root = build_node_tree(doc)
    # Keep the document and the row distinct for relative, sibling and parent axes.
    context = XPathContext(root.root_node, item=root)
    return [
        item.string_value
        if isinstance(item, XPathNode) and not isinstance(item, XPathElement)
        else item
        for item in islice(query.select(context), limit)
    ]
