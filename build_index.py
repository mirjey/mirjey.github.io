#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
构建脚本：在仓库根目录执行 `python3 build_index.py`

它会扫描 posts/ 文件夹并生成三类文件：
1. posts.json  —— 目录树（前端据此生成 Docute 侧边栏）
2. search.json —— 搜索索引（标题 + 路由 + 纯文本全文，供侧边栏搜索）
3. 每个文件夹的 README.md —— Docute 按路径读取 README.md 作为文件夹页面：
   - 文件夹里有 INDEX.MD 时，README.md 的内容就是 INDEX.MD 的内容
   - 没有 INDEX.MD 时，README.md 自动生成一页文件树
   仓库根目录的 README.md 同步为 posts/ 的页面内容（即站点首页）。

文章标题取正文第一个 `# ` 一级标题，没有则用文件名（文件夹则用 INDEX.MD 的标题或文件夹名）。
只使用 Python 标准库。
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
POSTS_DIR = os.path.join(ROOT, "posts")
GEN_NOTE = "<!-- 此文件由 build_index.py 自动生成，请勿手动编辑 -->\n\n"
MAX_TEXT = 20000

search_index = []


def first_heading(text):
    for line in text.splitlines():
        m = re.match(r"^#\s+(.+?)\s*$", line)
        if m:
            return m.group(1).strip()
    return None


def strip_md(text):
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[.*?\]\(.*?\)", " ", text)
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)
    text = re.sub(r"[#>*`_~]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parent_route(rel):
    if rel == "posts":
        return "/"
    parent = rel.rsplit("/", 1)[0]
    if parent == "posts":
        return "/"
    return "/" + parent + "/"


def tree_markdown(node):
    lines = ["# " + node["title"], ""]
    lines.append("本目录暂无 INDEX.MD，以下为自动生成的文件树。")
    lines.append("")
    for child in node["children"]:
        if child["type"] == "folder":
            lines.append(
                '- <img class="tree-icon" src="/icons/folder.svg" alt=""> [%s](%s)'
                % (child["title"], child["route"])
            )
        else:
            lines.append(
                '- <img class="tree-icon" src="/icons/article.svg" alt=""> [%s](%s)'
                % (child["title"], child["route"])
            )
    if node["path"] != "posts":
        lines.append("")
        lines.append(
            '- <img class="tree-icon" src="/icons/folder-open.svg" alt=""> [返回上级目录](%s)'
            % parent_route(node["path"])
        )
    return "\n".join(lines) + "\n"


def scan(dirpath, rel):
    entries = sorted(os.listdir(dirpath))
    is_root = rel == "posts"
    node = {
        "type": "folder",
        "name": os.path.basename(dirpath),
        "path": rel,
        "route": "/" if is_root else "/" + rel + "/",
        "hasIndex": False,
        "title": None,
        "children": [],
    }

    index_text = None
    if "INDEX.MD" in entries:
        with open(os.path.join(dirpath, "INDEX.MD"), encoding="utf-8") as fh:
            index_text = fh.read()
        node["hasIndex"] = True
    node["title"] = (
        (first_heading(index_text) if index_text else None)
        or ("全部文章" if is_root else node["name"])
    )

    # 先递归子文件夹
    for name in entries:
        full = os.path.join(dirpath, name)
        if os.path.isdir(full) and not name.startswith("."):
            node["children"].append(scan(full, rel + "/" + name))
    # 再收文章
    for name in entries:
        full = os.path.join(dirpath, name)
        if (
            os.path.isfile(full)
            and name.lower().endswith(".md")
            and name not in ("INDEX.MD", "README.md")
            and not name.startswith(".")
        ):
            with open(full, encoding="utf-8") as fh:
                text = fh.read()
            base = re.sub(r"\.md$", "", name, flags=re.I)
            title = first_heading(text) or base
            route = "/" + rel + "/" + base
            node["children"].append(
                {
                    "type": "article",
                    "name": base,
                    "path": rel + "/" + name,
                    "route": route,
                    "title": title,
                }
            )
            search_index.append(
                {"title": title, "route": route, "text": strip_md(text)[:MAX_TEXT]}
            )

    # 文件夹页面自身的搜索条目（INDEX 内容或文件树条目标题）
    if index_text is not None:
        page_text = strip_md(index_text)
    else:
        page_text = " ".join(c["title"] for c in node["children"])
    search_index.append(
        {"title": node["title"], "route": node["route"], "text": page_text[:MAX_TEXT]}
    )

    # 生成本文件夹的 README.md
    if index_text is not None:
        readme = GEN_NOTE + index_text
    else:
        readme = GEN_NOTE + tree_markdown(node)
    with open(os.path.join(dirpath, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(readme)
    node["_readme"] = readme
    return node


def main():
    if not os.path.isdir(POSTS_DIR):
        print("找不到 posts/ 文件夹", file=sys.stderr)
        sys.exit(1)
    tree = scan(POSTS_DIR, "posts")
    # 仓库根 README.md = posts 的页面（站点首页）
    with open(os.path.join(ROOT, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(tree.pop("_readme"))
    else_tree = tree

    def strip_private(node):
        node.pop("_readme", None)
        for c in node.get("children", []):
            strip_private(c)

    strip_private(else_tree)
    with open(os.path.join(ROOT, "posts.json"), "w", encoding="utf-8") as fh:
        json.dump({"tree": else_tree}, fh, ensure_ascii=False, indent=2)
    search_index.sort(key=lambda x: x["route"])
    with open(os.path.join(ROOT, "search.json"), "w", encoding="utf-8") as fh:
        json.dump(search_index, fh, ensure_ascii=False, indent=2)
    print(
        "构建完成：%d 条搜索索引（含文章与目录页），已生成 posts.json / search.json 及各文件夹 README.md"
        % len(search_index)
    )


if __name__ == "__main__":
    main()
