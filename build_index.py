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
import datetime
import json
import os
import re
import subprocess
import sys
from xml.sax.saxutils import escape as xml_escape
from urllib.parse import quote


def md_link(title, route):
    """生成 Markdown 行内链接：地址先做 URL 编码再用普通 (url) 写法。

    原因：Docute 内置的是 marked 0.7，它解析不了地址含空格的 [text](<url>) 写法
    （哪怕用 <> 包裹），会把整段语法原样显示出来；编过码的地址不含空格，
    marked 0.7 能正常渲染成链接，浏览器/路由也会自动解码回原文。
    """
    return "[%s](%s)" % (title, quote(route, safe="/"))

ROOT = os.path.dirname(os.path.abspath(__file__))
POSTS_DIR = os.path.join(ROOT, "posts")
GEN_NOTE = "<!-- 此文件由 build_index.py 自动生成，请勿手动编辑 -->\n\n"
MAX_TEXT = 20000


USE_GIT_TIME = os.environ.get("BUILD_INDEX_GIT_TIME") == "1"
_git_time_cache = {}


def file_time(full, relpath):
    """文章时间：本地默认用文件修改时间；GitHub Actions 里设 BUILD_INDEX_GIT_TIME=1，
    改用该文件最后一次 git 提交时间（checkout 后文件时间全是拉取时刻，不能用）。"""
    if USE_GIT_TIME:
        if relpath not in _git_time_cache:
            try:
                out = subprocess.run(
                    ["git", "log", "-1", "--format=%ct", "--", relpath],
                    cwd=ROOT, capture_output=True, text=True, timeout=30,
                ).stdout.strip()
                _git_time_cache[relpath] = float(out) if out else None
            except Exception:
                _git_time_cache[relpath] = None
        if _git_time_cache[relpath]:
            return _git_time_cache[relpath]
    return os.path.getmtime(full)


search_index = []
all_articles = []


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
    # 文件夹页只列子文件夹；文章由前端在页面内分页显示（每页 20 篇）
    for child in node["children"]:
        if child["type"] == "folder":
            lines.append(
                '- <img class="tree-icon" src="/icons/folder.svg" alt=""> %s'
                % md_link(child["title"], child["route"])
            )
    if node["path"] != "posts":
        lines.append("")
        lines.append(
            '- <img class="tree-icon" src="/icons/folder-open.svg" alt=""> %s'
            % md_link("返回上级目录", parent_route(node["path"]))
        )
    return "\n".join(lines) + "\n"


def latest_block(root_node):
    """生成首页“最新文章”列表：全站文章按文件修改时间倒序，取前 10 篇。"""
    if not all_articles:
        return "- 暂无文章，敬请期待。"
    titles = {c["name"]: c["title"] for c in root_node["children"] if c["type"] == "folder"}
    items = sorted(all_articles, key=lambda a: a["mtime"], reverse=True)[:10]
    lines = []
    for a in items:
        date = datetime.datetime.fromtimestamp(a["mtime"]).strftime("%Y-%m-%d")
        lines.append(
            '- <img class="tree-icon" src="/icons/article.svg" alt=""> %s · %s · %s'
            % (md_link(a["title"], a["route"]), titles.get(a["section_key"], "首页"), date)
        )
    return "\n".join(lines)


def scan(dirpath, rel, section=None):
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
    # 显示名去掉排序用的数字前缀（如 00-公告规矩 显示为 公告规矩）
    display_name = re.sub(r"^\d+-", "", node["name"])
    node["title"] = (
        (first_heading(index_text) if index_text else None)
        or ("全部文章" if is_root else display_name)
    )

    # 先递归子文件夹
    for name in entries:
        full = os.path.join(dirpath, name)
        if os.path.isdir(full) and not name.startswith("."):
            node["children"].append(scan(full, rel + "/" + name, node["title"] if is_root else section))
    # 再收文章（按文件修改时间倒序，最新在最前）
    articles = []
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
            mtime = file_time(full, rel + "/" + name)
            articles.append(
                (
                    mtime,
                    {
                        "type": "article",
                        "name": base,
                        "path": rel + "/" + name,
                        "route": route,
                        "title": title,
                        "date": datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d"),
                    },
                )
            )
            all_articles.append(
                {
                    "title": title,
                    "route": route,
                    "mtime": mtime,
                    "section_key": rel.split("/")[1] if rel != "posts" else None,
                    "summary": strip_md(text).removeprefix(title).strip()[:200],
                }
            )
            search_index.append(
                {"title": title, "route": route, "text": strip_md(text)[:MAX_TEXT]}
            )

    articles.sort(key=lambda a: a[0], reverse=True)
    node["children"].extend(a[1] for a in articles)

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
        # 首页占位符：填入按文件修改时间排序的最新 10 篇文章
        if is_root and "<!-- 最新文章 -->" in readme:
            readme = readme.replace("<!-- 最新文章 -->", latest_block(node))
    else:
        readme = GEN_NOTE + tree_markdown(node)
    with open(os.path.join(dirpath, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(readme)
    node["_readme"] = readme
    return node


SITE_URL = "https://mirjey.github.io"
FEED_TITLE = "商先生的调教小屋"
FEED_SUBTITLE = "一座只接待成年人的私密资源站：理论教程、调教任务、AI提示词、合集与网盘资源，都堆在这里。"


def write_feed():
    """生成 Atom 订阅源 feed.xml：全站文章按文件修改时间倒序，取前 20 篇。"""
    items = sorted(all_articles, key=lambda a: a["mtime"], reverse=True)[:20]
    def ts(mtime):
        return datetime.datetime.fromtimestamp(mtime, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated = ts(items[0]["mtime"]) if items else ts(0)
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<feed xmlns="http://www.w3.org/2005/Atom">',
        "  <title>%s</title>" % xml_escape(FEED_TITLE),
        "  <subtitle>%s</subtitle>" % xml_escape(FEED_SUBTITLE),
        '  <link href="%s/feed.xml" rel="self"/>' % SITE_URL,
        '  <link href="%s/"/>' % SITE_URL,
        "  <id>%s/</id>" % SITE_URL,
        "  <updated>%s</updated>" % updated,
    ]
    for a in items:
        url = SITE_URL + "/#" + quote(a["route"], safe="/")
        lines += [
            "  <entry>",
            "    <title>%s</title>" % xml_escape(a["title"]),
            '    <link href="%s"/>' % xml_escape(url, {'"': "&quot;"}),
            "    <id>%s</id>" % xml_escape(url),
            "    <updated>%s</updated>" % ts(a["mtime"]),
            "    <summary>%s</summary>" % xml_escape(a["summary"]),
            "  </entry>",
        ]
    lines.append("</feed>")
    with open(os.path.join(ROOT, "feed.xml"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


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
    write_feed()
    with open(os.path.join(ROOT, "search.json"), "w", encoding="utf-8") as fh:
        json.dump(search_index, fh, ensure_ascii=False, indent=2)
    print(
        "构建完成：%d 条搜索索引（含文章与目录页），已生成 posts.json / search.json 及各文件夹 README.md"
        % len(search_index)
    )


if __name__ == "__main__":
    main()
