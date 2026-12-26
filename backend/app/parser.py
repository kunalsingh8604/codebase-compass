from tree_sitter import Language, Parser
import tree_sitter_python as tspython
import tree_sitter_javascript as tsjs
import tree_sitter_typescript as tsts

LANGS = {
    ".py": Language(tspython.language()),
    ".js": Language(tsjs.language()),
    ".jsx": Language(tsjs.language()),
    ".ts": Language(tsts.language_typescript()),
    ".tsx": Language(tsts.language_tsx()),
}

NODE_TYPES = {
    "function_definition", "class_definition",          # Python
    "function_declaration", "class_declaration",        # JS/TS
    "method_definition", "lexical_declaration",         # JS/TS
}

def parse_chunks(path: str, code: str):
    ext = "." + path.rsplit(".", 1)[-1]
    lang = LANGS.get(ext)
    if not lang:
        return []
    tree = Parser(lang).parse(code.encode("utf-8"))
    chunks = []

    def add(node, target, prefix=""):
        name_node = target.child_by_field_name("name")
        name = name_node.text.decode() if name_node else "(anonymous)"
        chunks.append({
            "path": path,
            "name": prefix + name,
            "type": target.type,
            "start_line": node.start_point[0] + 1,
            "end_line": node.end_point[0] + 1,
            "text": node.text.decode("utf-8", errors="ignore"),
        })
        return prefix + name

    for node in tree.root_node.children:
        target = node
        if node.type in ("decorated_definition", "export_statement") and node.named_children:
            target = node.named_children[-1]
        if target.type not in NODE_TYPES:
            continue
        cname = add(node, target)
        if target.type in ("class_definition", "class_declaration"):
            body = target.child_by_field_name("body")
            for child in (body.named_children if body else []):
                t = child
                if child.type == "decorated_definition" and child.named_children:
                    t = child.named_children[-1]
                if t.type in ("function_definition", "method_definition"):
                    add(child, t, prefix=cname + ".")
    return chunks