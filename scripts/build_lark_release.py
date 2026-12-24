#!/usr/bin/env python3
"""
Stripe Playbook · Lark（飞书）云盘脱敏单一入口打包脚本

功能：
1. 严格脱敏：自动清除任何 GitHub / 个人账号 / 本机路径信息，并进行硬性安全断言校验（若检出敏感词直接中止）。
2. 固定文件名输出至 dist/（已被 .gitignore 忽略，绝不推入 GitHub）：
   - dist/Stripe-Playbook-完整手册-飞书导入版.docx  （推荐：在飞书云盘直接“导入为飞书文档”，自动生成左侧大纲目录与全部高清配图）
   - dist/Stripe-Playbook-交互阅读版.html          （全离线单文件 Apple 极简阅读版，支持侧边栏切换、全文检索与大图缩放）
3. 每次更新完本地 Markdown 后运行一次本脚本，在飞书云盘中对同名文件点击“上传新版本”即可保持对外链接永久不变。
"""

import base64
import difflib
import hashlib
import html
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

# 按阅读顺序组织的全部文档（与单一入口导航完全一致）
MANIFEST = [
    ("全景导航", "全景导航首页", "README.md"),
    ("第零站 · 15 分钟建立业务全局观", "序章：新手全景实操指南（15 图带跑）", "01-主干专栏/00-序章-新手全景实操指南.md"),
    ("第一站 · 钱怎么进来", "第 0 章：身份边界与 PayFac 模式", "01-主干专栏/00-身份边界与PayFac模式.md"),
    ("第一站 · 钱怎么进来", "第 1 章：交易入口与完整交互", "01-主干专栏/01-交易入口与完整交互.md"),
    ("第一站 · 钱怎么进来", "第 2 章：资金搬家与清结算链路", "01-主干专栏/02-资金搬家与清结算链路.md"),
    ("第二站 · 账怎么平、钱怎么少", "第 3 章：账本模型与财务对账", "01-主干专栏/03-账本模型与财务对账.md"),
    ("第二站 · 账怎么平、钱怎么少", "第 4 章：拒付机制与 2026 VAMP 规则", "01-主干专栏/04-拒付机制与2026-VAMP规则.md"),
    ("第二站 · 账怎么平、钱怎么少", "第 5 章：费率拆解与真实经济账", "01-主干专栏/05-费率拆解与真实经济账.md"),
    ("第二站 · 账怎么平、钱怎么少", "第 6 章：收单风控与阈值博弈", "01-主干专栏/06-收单风控与阈值博弈.md"),
    ("第三站 · 线上怎么不翻车", "第 7 章：幂等、Webhook 与版本演进", "01-主干专栏/07-工程深水区-幂等与Webhook与版本演进.md"),
    ("第三站 · 线上怎么不翻车", "第 8 章：多边平台分账——Connect 资金流", "01-主干专栏/08-多边平台分账-Connect资金流.md"),
    ("第三站 · 线上怎么不翻车", "第 9 章：跨境本地支付与选型边界", "01-主干专栏/09-跨境本地支付与选型边界.md"),
    ("第四站 · 商户实战与基准", "第 10 章：商户实战指南（收款/出款/三方对账）", "01-主干专栏/10-商户实战指南-从零跑通Stripe核心业务.md"),
    ("第四站 · 商户实战与基准", "动态规则与参数基准表（2026）", "02-动态规则与参数基准表.md"),
    ("第四站 · 商户实战与基准", "迭代日志与巡检日历", "00-导航看板与迭代日志.md"),
    ("沙盒实测证据库", "EXP-01：失败重试多 Charge 与 3DS", "04-沙盒实测与病例库/EXP-01-失败重试多Charge与3DS实测.md"),
    ("沙盒实测证据库", "EXP-02：手动预授权与部分请款", "04-沙盒实测与病例库/EXP-02-手动预授权与部分请款实测.md"),
    ("沙盒实测证据库", "EXP-03：退款不退手续费与 CSV 对账", "04-沙盒实测与病例库/EXP-03-退款不退手续费与CSV对账实测.md"),
    ("沙盒实测证据库", "EXP-04：拒付触发与余额瞬间扣款", "04-沙盒实测与病例库/EXP-04-拒付触发与余额瞬间扣款实测.md"),
    ("沙盒实测证据库", "EXP-05：幂等性重放与篡改拦截", "04-沙盒实测与病例库/EXP-05-幂等性重放与篡改参数拦截实测.md"),
    ("沙盒实测证据库", "EXP-06：部分退款手续费与有效费率", "04-沙盒实测与病例库/EXP-06-部分退款手续费与有效费率实测.md"),
    ("沙盒实测证据库", "EXP-07：Radar 风控分层与就地拦截", "04-沙盒实测与病例库/EXP-07-Radar风控分层与就地拦截实测.md"),
    ("沙盒实测证据库", "EXP-08：EUR/GBP 多币种换汇与跨境费", "04-沙盒实测与病例库/EXP-08-EUR与GBP多币种换汇与跨境费实测.md"),
]

# 严禁出现在飞书交付物中的隐私词（硬校验）
FORBIDDEN_RE = re.compile(
    r"github\.com|github\.io|github|longyunbegin|longyun|/Applications/|/Users/",
    re.IGNORECASE,
)


def sanitize_text(text: str) -> str:
    """清除所有 GitHub、个人账号与本机路径痕迹。"""
    replacements = [
        (r"https?://[^\s\)\"']*github[^\s\)\"']*", ""),
        (r"Docsify\s*\+\s*GitHub\s*Pages\s*单一网页入口", "单一入口在线手册"),
        (r"GitHub\s*Pages", "在线手册"),
        (r"GitHub", "代码仓库"),
        (r"longyunBegin/stripe-playbook", "stripe-playbook"),
        (r"longyunBegin", ""),
        (r"/Applications/longyun/stripe", "本地手册目录"),
        (r"longyun", ""),
    ]
    for pat, repl in replacements:
        text = re.sub(pat, repl, text, flags=re.IGNORECASE)
    return text


def assert_clean(content: str, label: str) -> None:
    m = FORBIDDEN_RE.search(content)
    if m:
        start = max(0, m.start() - 40)
        end = min(len(content), m.end() + 40)
        snippet = content[start:end].replace("\n", " ")
        raise RuntimeError(f"[隐私校验失败] {label} 中检出敏感词 '{m.group(0)}'，上下文: {snippet}")


def resolve_img(md_rel_path: str, img_rel_path: str) -> Path:
    base_dir = (ROOT / md_rel_path).parent
    p = (base_dir / img_rel_path).resolve()
    if p.exists():
        return p
    # 兜底尝试项目根 assets
    fallback = (ROOT / img_rel_path.lstrip("./")).resolve()
    if fallback.exists():
        return fallback
    raise FileNotFoundError(f"图片不存在: {img_rel_path} (referenced in {md_rel_path})")


def img_to_data_uri(img_path: Path) -> str:
    ext = img_path.suffix.lower().lstrip(".")
    mime = "image/png" if ext == "png" else ("image/jpeg" if ext in ("jpg", "jpeg") else "image/webp")
    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


# ==========================================================================
# 1. Markdown -> Clean HTML Renderer (Zero External Dependencies)
# ==========================================================================
def render_inline_html(text: str, page_map: dict, cur_rel: str) -> str:
    # Protect inline code first
    code_slots = []

    def stash_code(m):
        code_slots.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00CODE{len(code_slots)-1}\x00"

    text = re.sub(r"`([^`]+)`", stash_code, text)
    text = html.escape(text)

    # Bold & italic
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", text)

    # Links [label](target)
    def repl_link(m):
        label, target = m.group(1), m.group(2)
        if target.startswith("http"):
            return f'<a href="{target}" target="_blank" rel="noopener">{label}</a>'
        clean_t = target.split("#")[0]
        resolved = os.path.normpath(os.path.join(os.path.dirname(cur_rel), clean_t)).replace("\\", "/")
        if resolved in page_map:
            pid = page_map[resolved]
            return f'<a href="#{pid}" onclick="showPage(\'{pid}\');return false;">{label}</a>'
        return label

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)

    for idx, code_html in enumerate(code_slots):
        text = text.replace(f"\x00CODE{idx}\x00", code_html)
    return text


def md_to_html(md_text: str, md_rel: str, page_map: dict, img_cache: dict) -> str:
    lines = md_text.splitlines()
    out = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            code_str = "\n".join(code_lines)
            if lang == "mermaid":
                out.append(
                    f'<div class="flow-box"><div class="flow-label">机制流程图（文本结构）</div>'
                    f'<pre><code>{html.escape(code_str)}</code></pre></div>'
                )
            else:
                out.append(f"<pre><code>{html.escape(code_str)}</code></pre>")
            continue

        # Horizontal rule
        if re.match(r"^[-*_]{3,}$", stripped):
            out.append("<hr />")
            i += 1
            continue

        # Image on its own line
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if img_m:
            alt, src = img_m.group(1), img_m.group(2)
            img_path = resolve_img(md_rel, src)
            if str(img_path) not in img_cache:
                img_cache[str(img_path)] = img_to_data_uri(img_path)
            uri = img_cache[str(img_path)]
            cap = f"<figcaption>{html.escape(alt)}</figcaption>" if alt else ""
            out.append(f'<figure><img src="{uri}" alt="{html.escape(alt)}" loading="lazy" />{cap}</figure>')
            i += 1
            continue

        # Headings
        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{render_inline_html(hm.group(2), page_map, md_rel)}</h{lvl}>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_lines = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            q_html = "<br />".join(render_inline_html(ql, page_map, md_rel) for ql in q_lines if ql)
            out.append(f"<blockquote><p>{q_html}</p></blockquote>")
            continue

        # Table
        if "|" in stripped and i + 1 < n and re.match(r"^\|?[\s:-]+\|[\s|:-]+$", lines[i + 1].strip()):
            def split_row(r):
                r = r.strip().strip("|")
                return [c.strip() for c in r.split("|")]

            headers = split_row(lines[i])
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(split_row(lines[i]))
                i += 1
            th_html = "".join(f"<th>{render_inline_html(h, page_map, md_rel)}</th>" for h in headers)
            tr_html = "".join(
                "<tr>" + "".join(f"<td>{render_inline_html(c, page_map, md_rel)}</td>" for c in row) + "</tr>"
                for row in rows
            )
            out.append(f"<table><thead><tr>{th_html}</tr></thead><tbody>{tr_html}</tbody></table>")
            continue

        # Lists (ul / ol)
        if re.match(r"^(\s*[-*+]|\s*\d+\.)\s+", line):
            is_ol = bool(re.match(r"^\s*\d+\.\s+", line))
            tag = "ol" if is_ol else "ul"
            items = []
            while i < n and re.match(r"^(\s*[-*+]|\s*\d+\.)\s+", lines[i]):
                item_text = re.sub(r"^(\s*[-*+]|\s*\d+\.)\s+", "", lines[i])
                item_text = re.sub(r"^\[x\]\s+", "☑ ", item_text, flags=re.I)
                item_text = re.sub(r"^\[\s\]\s+", "☐ ", item_text)
                items.append(f"<li>{render_inline_html(item_text, page_map, md_rel)}</li>")
                i += 1
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue

        # Paragraph
        p_lines = []
        while i < n and lines[i].strip() and not re.match(r"^(#{1,4}\s|>|```|[-*_]{3,}$|!\[)", lines[i].strip()):
            if "|" in lines[i] and i + 1 < n and re.match(r"^\|?[\s:-]+\|[\s|:-]+$", lines[i + 1].strip()):
                break
            if re.match(r"^(\s*[-*+]|\s*\d+\.)\s+", lines[i]):
                break
            p_lines.append(lines[i].strip())
            i += 1
        out.append(f"<p>{render_inline_html(' '.join(p_lines), page_map, md_rel)}</p>")

    return "\n".join(out)


def build_offline_html(pages_data: list) -> Path:
    nav_html_parts = []
    cur_group = None
    for p in pages_data:
        if p["group"] != cur_group:
            cur_group = p["group"]
            nav_html_parts.append(f'<div class="nav-group">{html.escape(cur_group)}</div>')
        nav_html_parts.append(
            f'<a class="nav-item" id="nav-{p["id"]}" href="#{p["id"]}" '
            f'onclick="showPage(\'{p["id"]}\');return false;">{html.escape(p["title"])}</a>'
        )

    sections_html = []
    for idx, p in enumerate(pages_data):
        prev_btn = (
            f'<a class="pager-card" href="#{pages_data[idx-1]["id"]}" onclick="showPage(\'{pages_data[idx-1]["id"]}\');return false;">'
            f'<span class="pager-label">上一篇</span><span class="pager-title">{html.escape(pages_data[idx-1]["title"])}</span></a>'
            if idx > 0
            else "<div></div>"
        )
        next_btn = (
            f'<a class="pager-card pager-next" href="#{pages_data[idx+1]["id"]}" onclick="showPage(\'{pages_data[idx+1]["id"]}\');return false;">'
            f'<span class="pager-label">下一篇</span><span class="pager-title">{html.escape(pages_data[idx+1]["title"])}</span></a>'
            if idx < len(pages_data) - 1
            else ""
        )
        sections_html.append(
            f'<article class="doc-page" id="page-{p["id"]}" data-title="{html.escape(p["title"])}">'
            f'{p["html"]}'
            f'<nav class="playbook-pager">{prev_btn}{next_btn}</nav>'
            f"</article>"
        )

    search_index = [
        {"id": p["id"], "title": p["title"], "group": p["group"], "text": p["plain"][:3000]}
        for p in pages_data
    ]

    full_html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Stripe Playbook · 第一性原理全景手册</title>
<style>
:root {{
  --ink: #1d1d1f; --ink-2: #424245; --muted: #6e6e73; --ter: #86868b;
  --bg: #ffffff; --rail: #fbfbfd; --surface: #f5f5f7; --surface-h: #eceef2;
  --line: rgba(0,0,0,0.08); --line-s: rgba(0,0,0,0.14);
  --blue: #0071e3; --blue-h: #0077ed; --blue-soft: rgba(0,113,227,0.08);
}}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; -webkit-font-smoothing: antialiased; }}
body {{
  margin: 0; background: var(--bg); color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 16.5px; line-height: 1.76; letter-spacing: -0.008em;
}}
.topbar {{
  position: fixed; top: 0; left: 0; right: 0; height: 52px; z-index: 100;
  display: flex; align-items: center; justify-content: space-between; padding: 0 24px;
  background: rgba(255,255,255,0.8); backdrop-filter: saturate(180%) blur(20px);
  -webkit-backdrop-filter: saturate(180%) blur(20px); border-bottom: 1px solid var(--line);
}}
.brand {{ display: inline-flex; align-items: center; gap: 10px; }}
.brand-name {{ font-size: 15.5px; font-weight: 650; color: var(--ink); text-decoration: none; letter-spacing: -0.02em; }}
.brand-tag {{ font-size: 11.5px; font-weight: 500; color: var(--muted); background: var(--surface); padding: 2px 9px; border-radius: 999px; }}
.top-links {{ display: flex; gap: 4px; }}
.top-links a {{ font-size: 13px; color: var(--ink-2); text-decoration: none; padding: 6px 12px; border-radius: 999px; }}
.top-links a:hover {{ background: var(--surface); color: var(--ink); }}
.sidebar {{
  position: fixed; top: 52px; left: 0; bottom: 0; width: 276px; overflow-y: auto;
  background: var(--rail); border-right: 1px solid var(--line); padding: 14px 12px 40px;
}}
.search-box {{ padding: 0 4px 12px; }}
.search-box input {{
  width: 100%; height: 34px; padding: 0 12px; border-radius: 10px; border: 1px solid transparent;
  background: var(--surface); font-size: 13px; color: var(--ink); outline: none;
}}
.search-box input:focus {{ background: #fff; border-color: var(--blue); box-shadow: 0 0 0 3px rgba(0,113,227,0.22); }}
#search-results {{ display: none; margin: 4px 4px 12px; background: #fff; border: 1px solid var(--line); border-radius: 12px; box-shadow: 0 10px 28px rgba(0,0,0,0.08); overflow: hidden; }}
#search-results a {{ display: block; padding: 9px 12px; text-decoration: none; border-bottom: 1px solid var(--line); }}
#search-results a:last-child {{ border-bottom: none; }}
#search-results .sr-t {{ font-size: 13px; font-weight: 600; color: var(--ink); }}
#search-results .sr-g {{ font-size: 11.5px; color: var(--muted); }}
.nav-group {{ margin: 20px 0 6px; padding: 0 10px; font-size: 11px; font-weight: 600; color: var(--ter); letter-spacing: 0.02em; }}
.nav-item {{
  display: block; padding: 6.5px 10px; margin: 1px 0; border-radius: 8px;
  font-size: 13.5px; line-height: 1.42; color: var(--ink-2); text-decoration: none;
}}
.nav-item:hover {{ background: rgba(0,0,0,0.04); color: var(--ink); }}
.nav-item.active {{ background: var(--blue-soft); color: var(--blue); font-weight: 550; }}
.main {{ margin-left: 276px; padding-top: 52px; }}
.doc-page {{ display: none; max-width: 856px; margin: 0 auto; padding: 52px 48px 100px; }}
.doc-page.active {{ display: block; }}
h1 {{ font-size: 36px; font-weight: 700; letter-spacing: -0.03em; line-height: 1.18; margin: 0 0 22px; }}
h2 {{ font-size: 24px; font-weight: 650; letter-spacing: -0.022em; line-height: 1.28; margin: 56px 0 16px; }}
h3 {{ font-size: 18.5px; font-weight: 600; margin: 32px 0 12px; }}
h4 {{ font-size: 16px; font-weight: 600; color: var(--ink-2); margin: 24px 0 8px; }}
p {{ margin: 0 0 16px; }}
a {{ color: var(--blue); text-decoration: none; }}
a:hover {{ text-decoration: underline; text-underline-offset: 3px; }}
blockquote {{ margin: 24px 0 28px; padding: 18px 22px; background: var(--surface); border-radius: 14px; color: var(--ink-2); font-size: 15px; }}
blockquote p {{ margin: 0; }}
hr {{ border: none; border-top: 1px solid var(--line); margin: 44px 0; }}
ul, ol {{ margin: 0 0 20px; padding-left: 22px; }}
li {{ margin: 7px 0; }}
table {{ width: 100%; border-collapse: collapse; margin: 26px 0 34px; font-size: 14.5px; font-variant-numeric: tabular-nums; border-top: 1px solid var(--line-s); border-bottom: 1px solid var(--line-s); }}
thead th {{ text-align: left; padding: 12px 14px; font-size: 12.5px; font-weight: 600; color: var(--muted); border-bottom: 1px solid var(--line-s); }}
tbody td {{ padding: 13px 14px; border-bottom: 1px solid var(--line); vertical-align: top; }}
tbody tr:hover {{ background: var(--rail); }}
tbody tr:last-child td {{ border-bottom: none; }}
code {{ font-family: "SF Mono", ui-monospace, Menlo, Consolas, monospace; font-size: 13.5px; background: var(--surface); padding: 2px 6px; border-radius: 6px; }}
pre {{ background: var(--surface); border-radius: 14px; padding: 18px 20px; overflow-x: auto; margin: 22px 0; border: 1px solid rgba(0,0,0,0.04); }}
pre code {{ background: transparent; padding: 0; font-size: 13.5px; line-height: 1.6; }}
.flow-box {{ margin: 24px 0; }}
.flow-label {{ font-size: 12px; font-weight: 600; color: var(--muted); margin-bottom: 6px; }}
figure {{ margin: 30px 0; text-align: center; }}
figure img {{ max-width: 100%; height: auto; border-radius: 16px; border: 1px solid var(--line); box-shadow: 0 14px 40px -14px rgba(0,0,0,0.12); cursor: zoom-in; }}
figcaption {{ margin-top: 10px; font-size: 13px; color: var(--muted); }}
.playbook-pager {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 64px; padding-top: 28px; border-top: 1px solid var(--line); }}
.pager-card {{ display: flex; flex-direction: column; gap: 4px; padding: 16px 20px; border-radius: 14px; background: var(--surface); text-decoration: none !important; }}
.pager-card:hover {{ background: var(--surface-h); }}
.pager-next {{ text-align: right; align-items: flex-end; }}
.pager-label {{ font-size: 12px; color: var(--muted); }}
.pager-title {{ font-size: 14.5px; font-weight: 600; color: var(--ink); }}
#lightbox {{ position: fixed; inset: 0; background: rgba(29,29,31,0.84); backdrop-filter: blur(18px); display: none; align-items: center; justify-content: center; z-index: 9999; padding: 28px; cursor: zoom-out; }}
#lightbox.open {{ display: flex; }}
#lightbox img {{ max-width: 94vw; max-height: 90vh; border-radius: 14px; background: #fff; }}
@media (max-width: 820px) {{
  .sidebar {{ position: static; width: 100%; height: auto; border-right: none; border-bottom: 1px solid var(--line); }}
  .main {{ margin-left: 0; }}
  .doc-page {{ padding: 28px 20px 64px; }}
  .top-links {{ display: none; }}
}}
@media print {{
  .topbar, .sidebar, .playbook-pager, #lightbox {{ display: none !important; }}
  .main {{ margin-left: 0; padding-top: 0; }}
  .doc-page {{ display: block !important; max-width: 100%; padding: 0; page-break-after: always; }}
}}
</style>
</head>
<body>
<header class="topbar">
  <div class="brand">
    <a class="brand-name" href="#p0" onclick="showPage('p0');return false;">Stripe Playbook</a>
    <span class="brand-tag">First Principles</span>
  </div>
  <nav class="top-links">
    <a href="#p0" onclick="showPage('p0');return false;">全景导航</a>
    <a href="#p1" onclick="showPage('p1');return false;">新手序章</a>
    <a href="#p12" onclick="showPage('p12');return false;">商户实战</a>
    <a href="#p13" onclick="showPage('p13');return false;">2026 基准表</a>
  </nav>
</header>
<aside class="sidebar">
  <div class="search-box"><input id="q" type="search" placeholder="搜索章节、术语或实测卡" /></div>
  <div id="search-results"></div>
  <nav>{"".join(nav_html_parts)}</nav>
</aside>
<main class="main">{"".join(sections_html)}</main>
<div id="lightbox"><img alt="" /></div>
<script>
const INDEX = {json.dumps(search_index, ensure_ascii=False)};
function showPage(id) {{
  document.querySelectorAll('.doc-page').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
  const pg = document.getElementById('page-' + id) || document.getElementById('page-p0');
  const nv = document.getElementById('nav-' + id) || document.getElementById('nav-p0');
  if (pg) pg.classList.add('active');
  if (nv) nv.classList.add('active');
  if (location.hash !== '#' + id) history.replaceState(null, '', '#' + id);
  window.scrollTo(0, 0);
}}
const q = document.getElementById('q');
const sr = document.getElementById('search-results');
q.addEventListener('input', () => {{
  const val = q.value.trim().toLowerCase();
  if (!val) {{ sr.style.display = 'none'; sr.innerHTML = ''; return; }}
  const hits = INDEX.filter(x => x.title.toLowerCase().includes(val) || x.text.toLowerCase().includes(val)).slice(0, 8);
  if (!hits.length) {{ sr.innerHTML = '<div style="padding:10px 12px;font-size:12.5px;color:#6e6e73;">无匹配结果</div>'; sr.style.display = 'block'; return; }}
  sr.innerHTML = hits.map(h => `<a href="#${{h.id}}" onclick="showPage('${{h.id}}');q.value='';sr.style.display='none';return false;"><div class="sr-t">${{h.title}}</div><div class="sr-g">${{h.group}}</div></a>`).join('');
  sr.style.display = 'block';
}});
const lb = document.getElementById('lightbox');
const lbImg = lb.querySelector('img');
document.querySelectorAll('figure img').forEach(img => {{
  img.addEventListener('click', () => {{ lbImg.src = img.src; lb.classList.add('open'); }});
}});
lb.addEventListener('click', () => lb.classList.remove('open'));
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') lb.classList.remove('open'); }});
const initId = (location.hash || '#p0').replace('#', '');
showPage(initId);
</script>
</body>
</html>
"""
    assert_clean(full_html, "交互阅读版 HTML")
    out_path = DIST / "Stripe-Playbook-交互阅读版.html"
    out_path.write_text(full_html, encoding="utf-8")
    return out_path


# ==========================================================================
# 2. Markdown -> Apple-Style Clean DOCX for Lark（无黑竖线、浅灰底纹、按章拆包）
# ==========================================================================
def _configure_docx_doc():
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.85)
        sec.right_margin = Inches(0.85)

    normal = doc.styles["Normal"]
    normal.font.name = "PingFang SC"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(0x1D, 0x1D, 0x1F)
    normal.paragraph_format.line_spacing = 1.55
    normal.paragraph_format.space_after = Pt(7)

    for lvl, (sz, before, after) in {
        "Heading 1": (20, 14, 10),
        "Heading 2": (15, 18, 7),
        "Heading 3": (12.5, 13, 5),
        "Heading 4": (11, 10, 4),
    }.items():
        st = doc.styles[lvl]
        st.font.name = "PingFang SC"
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = RGBColor(0x1D, 0x1D, 0x1F)
        st.paragraph_format.space_before = Pt(before)
        st.paragraph_format.space_after = Pt(after)
    return doc


def _append_md_to_docx(doc, pdata: dict):
    from docx.shared import Inches, Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def add_formatted_runs(p, text: str):
        text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", text)
        tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
        for tok in tokens:
            if not tok:
                continue
            if tok.startswith("**") and tok.endswith("**"):
                r = p.add_run(tok[2:-2])
                r.bold = True
                r.font.color.rgb = RGBColor(0x1D, 0x1D, 0x1F)
            elif tok.startswith("`") and tok.endswith("`"):
                r = p.add_run(tok[1:-1])
                r.font.name = "Menlo"
                r.font.size = Pt(9.5)
                r.font.color.rgb = RGBColor(0x00, 0x71, 0xE3)
            else:
                p.add_run(tok)

    def shade_para(p, hex_color: str, left_bar: str = None):
        pPr = p._p.get_or_add_pPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), hex_color)
        pPr.append(shd)
        if left_bar:
            pBdr = OxmlElement("w:pBdr")
            left = OxmlElement("w:left")
            left.set(qn("w:val"), "single")
            left.set(qn("w:sz"), "12")
            left.set(qn("w:space"), "8")
            left.set(qn("w:color"), left_bar)
            pBdr.append(left)
            pPr.append(pBdr)

    def style_apple_table(tbl):
        tblPr = tbl._tbl.tblPr
        borders = OxmlElement("w:tblBorders")
        spec = {
            "top": ("single", "6", "D2D2D7"),
            "bottom": ("single", "6", "D2D2D7"),
            "insideH": ("single", "4", "E5E5EA"),
            "left": ("none", "0", "auto"),
            "right": ("none", "0", "auto"),
            "insideV": ("none", "0", "auto"),
        }
        for side, (val, sz, color) in spec.items():
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:val"), val)
            if val != "none":
                el.set(qn("w:sz"), sz)
                el.set(qn("w:color"), color)
            borders.append(el)
        tblPr.append(borders)

    def style_cell(cell, fill_hex: str = None):
        tcPr = cell._tc.get_or_add_tcPr()
        if fill_hex:
            shd = OxmlElement("w:shd")
            shd.set(qn("w:fill"), fill_hex)
            tcPr.append(shd)
        tcMar = OxmlElement("w:tcMar")
        for side, val in (("top", "110"), ("bottom", "110"), ("left", "140"), ("right", "140")):
            m = OxmlElement(f"w:{side}")
            m.set(qn("w:w"), val)
            m.set(qn("w:type"), "dxa")
            tcMar.append(m)
        tcPr.append(tcMar)

    lines = pdata["md"].splitlines()
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()
        if not s or re.match(r"^[-*_]{3,}$", s):
            i += 1
            continue

        if s.startswith("```"):
            lang = s[3:].strip()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            if lang == "mermaid":
                lbl = doc.add_paragraph()
                lbl.paragraph_format.space_before = Pt(8)
                lbl.paragraph_format.space_after = Pt(2)
                lr = lbl.add_run("【Mermaid 流程图 · 可在飞书内直接转为原生流程图块】")
                lr.font.size = Pt(9)
                lr.font.bold = True
                lr.font.color.rgb = RGBColor(0x6E, 0x6E, 0x73)
            cp = doc.add_paragraph()
            cp.paragraph_format.left_indent = Inches(0.18)
            cp.paragraph_format.right_indent = Inches(0.18)
            cp.paragraph_format.space_before = Pt(4)
            cp.paragraph_format.space_after = Pt(10)
            cp.paragraph_format.line_spacing = 1.35
            shade_para(cp, "F5F5F7")
            r = cp.add_run("\n".join(code_lines))
            r.font.name = "Menlo"
            r.font.size = Pt(8.8)
            r.font.color.rgb = RGBColor(0x1D, 0x1D, 0x1F)
            continue

        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", s)
        if img_m:
            alt, src_img = img_m.group(1), img_m.group(2)
            img_path = resolve_img(pdata["rel"], src_img)
            img_p = doc.add_paragraph()
            img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            img_p.paragraph_format.space_before = Pt(10)
            img_p.paragraph_format.space_after = Pt(4)
            img_p.add_run().add_picture(str(img_path), width=Inches(6.0))
            if alt:
                cap = doc.add_paragraph(alt)
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cap.paragraph_format.space_after = Pt(12)
                cap.runs[0].font.size = Pt(9)
                cap.runs[0].font.color.rgb = RGBColor(0x6E, 0x6E, 0x73)
            i += 1
            continue

        hm = re.match(r"^(#{1,4})\s+(.+)$", s)
        if hm:
            lvl = min(len(hm.group(1)), 4)
            title_clean = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", hm.group(2)).replace("`", "")
            doc.add_heading(title_clean, level=lvl)
            i += 1
            continue

        if s.startswith(">"):
            qlines = []
            while i < n and lines[i].strip().startswith(">"):
                qlines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            qp = doc.add_paragraph()
            qp.paragraph_format.left_indent = Inches(0.16)
            qp.paragraph_format.right_indent = Inches(0.16)
            qp.paragraph_format.space_before = Pt(8)
            qp.paragraph_format.space_after = Pt(10)
            shade_para(qp, "F5F5F7", left_bar="0071E3")
            add_formatted_runs(qp, "\n".join(q for q in qlines if q))
            for run in qp.runs:
                run.font.size = Pt(9.8)
                run.font.color.rgb = RGBColor(0x42, 0x42, 0x45)
            continue

        if "|" in s and i + 1 < n and re.match(r"^\|?[\s:-]+\|[\s|:-]+$", lines[i + 1].strip()):
            def split_row(r):
                return [c.strip() for c in r.strip().strip("|").split("|")]

            headers = split_row(lines[i])
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(split_row(lines[i]))
                i += 1
            tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
            style_apple_table(tbl)
            for c_idx, htext in enumerate(headers):
                cell = tbl.rows[0].cells[c_idx]
                style_cell(cell, fill_hex="F5F5F7")
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                r = p.add_run(re.sub(r"[*`]", "", htext))
                r.bold = True
                r.font.size = Pt(9.5)
                r.font.color.rgb = RGBColor(0x6E, 0x6E, 0x73)
            for r_idx, row in enumerate(rows, 1):
                for c_idx in range(min(len(row), len(headers))):
                    cell = tbl.rows[r_idx].cells[c_idx]
                    style_cell(cell)
                    p = cell.paragraphs[0]
                    p.paragraph_format.space_after = Pt(0)
                    p.paragraph_format.line_spacing = 1.4
                    add_formatted_runs(p, row[c_idx])
                    for run in p.runs:
                        run.font.size = Pt(9.5)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(4)
            continue

        if re.match(r"^(\s*[-*+]|\s*\d+\.)\s+", line):
            item_text = re.sub(r"^(\s*[-*+]|\s*\d+\.)\s+", "", line)
            item_text = re.sub(r"^\[x\]\s+", "☑ ", item_text, flags=re.I)
            item_text = re.sub(r"^\[\s\]\s+", "☐ ", item_text)
            lp = doc.add_paragraph(style="List Bullet")
            lp.paragraph_format.space_after = Pt(4)
            add_formatted_runs(lp, item_text)
            i += 1
            continue

        p = doc.add_paragraph()
        add_formatted_runs(p, s)
        i += 1


def build_lark_docx(pages_data: list) -> Path:
    from docx.shared import RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = _configure_docx_doc()
    cover = doc.add_heading("Stripe Playbook · 第一性原理全景手册", level=0)
    cover.alignment = WD_ALIGN_PARAGRAPH.LEFT
    sub = doc.add_paragraph("本手册涵盖新手 15 图全链路实操、底层清结算/账本/风控/工程机制、2026 动态规则基准表与 8 项沙盒实测记录。")
    sub.runs[0].font.color.rgb = RGBColor(0x6E, 0x6E, 0x73)

    for idx, pdata in enumerate(pages_data):
        if idx > 0:
            doc.add_page_break()
        _append_md_to_docx(doc, pdata)

    out_path = DIST / "Stripe-Playbook-完整手册-飞书导入版.docx"
    doc.save(str(out_path))
    return out_path


def build_lark_chapters_docx(pages_data: list) -> Path:
    """方案 A：按章拆分输出精排 .docx（无黑竖线表 + 浅灰引用/代码底纹），供飞书『批量导入』直接建知识库目录树。"""
    ch_dir = DIST / "lark_chapters"
    if ch_dir.exists():
        shutil.rmtree(ch_dir)
    ch_dir.mkdir(parents=True, exist_ok=True)

    for idx, pdata in enumerate(pages_data):
        doc = _configure_docx_doc()
        _append_md_to_docx(doc, pdata)
        safe_title = re.sub(r'[\\/:*?"<>|\s]+', "-", pdata["title"]).strip("-")
        fname = f"{idx:02d}-{safe_title}.docx"
        doc.save(str(ch_dir / fname))

    polish_prompt = (
        "# 批量导入飞书后，发给 Dola Work 的精准排版指令（直接复制）\n\n"
        "请帮我按苹果极简知识库风格，对刚导入的 Stripe Playbook 云文档做原生精排（不要改动任何业务数据与结论，也不要引入任何外部链接）：\n"
        "1. 把所有带浅灰底纹的导读/要点提示段落，转为飞书原生「高亮块（Callout）」，使用简洁中性灰或浅蓝配色；\n"
        "2. 把所有带【Mermaid 流程图】标记的代码块，转为飞书原生 Mermaid 流程图块；其余代码段转为飞书原生代码块；\n"
        "3. 检查表格列宽，开启首行表头样式并确保文字不挤压换行；\n"
        "4. 在《00-全景导航首页》中，把各章文字链接替换成刚导入的对应飞书子文档链接，作为全团队唯一对外入口。\n"
    )
    assert_clean(polish_prompt, "lark_chapters/DOLA_POLISH_PROMPT.txt")
    (ch_dir / "DOLA_POLISH_PROMPT.txt").write_text(polish_prompt, encoding="utf-8")
    return ch_dir


# ==========================================================================
# 3. Dola Work 专属纯净同步舱（dist/lark_clean/ + 自动比对 UPDATE_LOG.md）
# ==========================================================================
def build_lark_clean_dir(pages_data: list) -> Path:
    clean_root = DIST / "lark_clean"
    state_path = DIST / ".lark_sync_state.json"
    snap_dir = DIST / ".lark_prev_snapshot"
    log_path = clean_root / "UPDATE_LOG.md"

    prev_state = {}
    if state_path.exists():
        try:
            prev_state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            prev_state = {}

    prev_hashes = prev_state.get("hashes", {})
    prev_rev = int(prev_state.get("revision", 0))
    prev_log_entries = prev_state.get("entries", [])

    if clean_root.exists():
        shutil.rmtree(clean_root)
    clean_root.mkdir(parents=True, exist_ok=True)

    new_hashes = {}
    added = []
    updated = []
    diff_blocks = []
    copied_imgs = set()

    for pdata in pages_data:
        rel = pdata["rel"]
        content = pdata["md"]
        assert_clean(content, f"lark_clean/{rel}")

        dest = clean_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")

        h = hashlib.sha256(content.encode("utf-8")).hexdigest()
        new_hashes[rel] = h
        if rel not in prev_hashes:
            added.append((rel, pdata["title"]))
            diff_blocks.append(f"### [新增] {pdata['title']} (`{rel}`)\n\n整篇为新增内容，请按映射表写入或挂载到对应飞书目录。\n")
        elif prev_hashes[rel] != h:
            updated.append((rel, pdata["title"]))
            old_snap = snap_dir / rel
            if old_snap.exists():
                old_lines = old_snap.read_text(encoding="utf-8").splitlines()
                new_lines = content.splitlines()
                udiff = list(difflib.unified_diff(old_lines, new_lines, fromfile="上一版", tofile="本次更新", n=2, lineterm=""))
                diff_preview = "\n".join(udiff[:200])
                diff_blocks.append(f"### [修改] {pdata['title']} (`{rel}`)\n\n```diff\n{diff_preview}\n```\n")
            else:
                diff_blocks.append(f"### [修改] {pdata['title']} (`{rel}`)\n\n内容已更新，请以本次 `lark_clean/{rel}` 为准增量同步。\n")

        for m in re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", content):
            img_src = resolve_img(rel, m.group(1))
            img_rel_from_root = img_src.relative_to(ROOT)
            img_dest = clean_root / img_rel_from_root
            if str(img_dest) not in copied_imgs:
                img_dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(img_src, img_dest)
                copied_imgs.add(str(img_dest))

    # 同步并追踪《可视化实测简报.html》的增量变动（纳入哈希比对、UPDATE_LOG 与 LATEST_DIFF）
    brief_src = ROOT / "04-沙盒实测与病例库/可视化实测简报.html"
    brief_tracked = False
    if brief_src.exists():
        brief_rel = "可视化实测简报.html"
        brief_clean = sanitize_text(brief_src.read_text(encoding="utf-8"))
        assert_clean(brief_clean, f"lark_clean/{brief_rel}")
        (DIST / brief_rel).write_text(brief_clean, encoding="utf-8")
        (clean_root / brief_rel).write_text(brief_clean, encoding="utf-8")
        bh = hashlib.sha256(brief_clean.encode("utf-8")).hexdigest()
        new_hashes[brief_rel] = bh
        brief_tracked = True
        if brief_rel not in prev_hashes:
            added.append((brief_rel, "可视化实测简报（HTML 汇报版）"))
            diff_blocks.append(
                f"### [新增] 可视化实测简报（HTML 汇报版） (`{brief_rel}`)\n\n"
                "本地文件位于 `dist/lark_clean/可视化实测简报.html`（纯内联 SVG、零外链），请同步上传至飞书「学习成果」目录（或转为 PDF 上传以便在线预览）。\n"
            )
        elif prev_hashes[brief_rel] != bh:
            updated.append((brief_rel, "可视化实测简报（HTML 汇报版）"))
            diff_blocks.append(
                f"### [修改] 可视化实测简报（HTML 汇报版） (`{brief_rel}`)\n\n"
                "内容已更新，请用 `dist/lark_clean/可视化实测简报.html` 覆盖上传新版本（保持原飞书文件链接不变）。\n"
            )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    if added or updated or prev_rev == 0:
        rev = prev_rev + 1
        if prev_rev == 0:
            summary = f"完成全量知识手册基线整理（共 {len(pages_data)} 篇文档、{len(copied_imgs)} 张实测与架构图）。"
        else:
            parts = []
            if added:
                parts.append("新增：" + "、".join(t for _, t in added))
            if updated:
                parts.append("更新：" + "、".join(t for _, t in updated))
            summary = "；".join(parts) + "。"
        prev_log_entries.insert(0, {"rev": f"r{rev}", "time": now_str, "summary": summary})
        prev_rev = rev

    # 1. UPDATE_LOG.md
    log_lines = [
        "# Stripe Playbook · 迭代变更日志",
        "",
        "> 本日志随每次手册发布自动生成，用于向团队与 Dola Work 同步最新迭代轨迹。",
        "",
        f"- **当前版本**：`r{prev_rev}`",
        f"- **最近更新**：`{prev_log_entries[0]['time'] if prev_log_entries else now_str}`",
        f"- **收录规模**：共 {len(pages_data)} 篇文档，{len(copied_imgs)} 张实测与机制配图",
        "",
        "## 历史迭代记录",
        "",
    ]
    for e in prev_log_entries:
        log_lines.append(f"- **{e['time']}（{e['rev']}）**：{e['summary']}")
    log_text = "\n".join(log_lines) + "\n"
    assert_clean(log_text, "lark_clean/UPDATE_LOG.md")
    log_path.write_text(log_text, encoding="utf-8")

    # 2. LATEST_DIFF.md（精准段落级增量清单，供 Dola Work 手术刀式更新飞书文档）
    if diff_blocks:
        diff_text = (
            f"# 本次增量变动明细（版本 r{prev_rev} · {now_str}）\n\n"
            "> 仅列出相对上一版发生新增或修改的章节，未列出的章节无需触碰。\n\n"
            + "\n".join(diff_blocks)
        )
    else:
        diff_text = f"# 本次增量变动明细（版本 r{prev_rev} · {now_str}）\n\n本次打包较上一版无正文变动，无需更新飞书文档。\n"
    assert_clean(diff_text, "lark_clean/LATEST_DIFF.md")
    (clean_root / "LATEST_DIFF.md").write_text(diff_text, encoding="utf-8")

    # 3. DOLA_MAP_TEMPLATE.md（本地脱敏路径 ↔ 飞书改名后文档映射表模板）
    map_lines = [
        "# 本地章节 ↔ 飞书云文档映射表（Dola Work 首次扫描填写）",
        "",
        "> 说明：飞书云盘内的目录层级与文档名称已按工作习惯自定义调整，后续所有增量更新均严格按本表匹配目标云文档，严禁修改飞书目录结构、重命名文档或新建副本。",
        "",
        "| 编号 | 本地脱敏相对路径 | 主题内容 | 飞书现有文档标题（Dola 填写） | 飞书文档链接（Dola 填写） |",
        "|---|---|---|---|---|",
    ]
    for idx, pdata in enumerate(pages_data):
        map_lines.append(f"| {idx:02d} | `{pdata['rel']}` | {pdata['title']} | （待匹配） | （待填入） |")
    if brief_tracked:
        map_lines.append(f"| {len(pages_data):02d} | `可视化实测简报.html` | 可视化实测简报（HTML 汇报版） | （待匹配） | （待填入） |")
    map_text = "\n".join(map_lines) + "\n"
    assert_clean(map_text, "lark_clean/DOLA_MAP_TEMPLATE.md")
    (clean_root / "DOLA_MAP_TEMPLATE.md").write_text(map_text, encoding="utf-8")

    # 4. DOLA_PROMPT.txt（首次建映射 + 日常增量更新两段即拷即用指令）
    dola_prompt = (
        "============================================================\n"
        "【步骤一 · 首次初始化（现在发给 Dola Work，只发这一次）】\n"
        "============================================================\n"
        "请开启本地电脑模式并结合我的飞书云盘「学习成果」目录，完成以下一次性初始化：\n"
        "1. 读取本地目录 `dist/lark_clean/DOLA_MAP_TEMPLATE.md` 中的 23 篇章节清单；\n"
        "2. 扫描我飞书云盘「学习成果」目录及子目录下已导入并重命名后的云文档，按内容语义把每一篇本地章节与我飞书里对应的云文档一一匹配；\n"
        "3. 输出一份完整的《Stripe Playbook 映射表》（本地相对路径 ↔ 飞书现有文档名与链接）保存在本项目上下文中（或存为我飞书里的私密文档）。\n"
        "【硬性约束】\n"
        "- 后续所有同步都严格按映射表定位目标文档，绝不修改我调整好的飞书目录结构与文档名称，绝不新建重复副本；\n"
        "- 全程只保留业务版本号（如 r1/r2）、更新日期与实测内容，严禁写入任何外部代码仓库链接或本地文件路径。\n\n"
        "============================================================\n"
        "【步骤二 · 以后每次本地迭代后的固定增量更新口令】\n"
        "============================================================\n"
        "读取本地目录 `dist/lark_clean/UPDATE_LOG.md` 和 `dist/lark_clean/LATEST_DIFF.md`：\n"
        "1. 根据我们的《Stripe Playbook 映射表》，只定位本次发生新增或修改的那几篇飞书云文档（未变动的文档完全不要碰）；\n"
        "2. 参照 `LATEST_DIFF.md` 中的具体增删改内容，对对应飞书云文档做局部增量更新，完整保留我原有的飞书目录、文档名与原生精排格式（高亮块/代码块/流程图）；\n"
        "3. 把本次迭代的变更要点整理成 3 条简明工作周报发给我。\n"
    )
    assert_clean(dola_prompt, "lark_clean/DOLA_PROMPT.txt")
    (clean_root / "DOLA_PROMPT.txt").write_text(dola_prompt, encoding="utf-8")

    # 保存本次脱敏快照供下次生成精准 diff
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    for pdata in pages_data:
        sp = snap_dir / pdata["rel"]
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(pdata["md"], encoding="utf-8")

    state_path.write_text(
        json.dumps({"revision": prev_rev, "hashes": new_hashes, "entries": prev_log_entries[:50]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return clean_root


def main():
    DIST.mkdir(parents=True, exist_ok=True)
    page_map = {rel: f"p{idx}" for idx, (_, _, rel) in enumerate(MANIFEST)}
    img_cache = {}
    pages_data = []

    for idx, (group, title, rel) in enumerate(MANIFEST):
        raw_md = (ROOT / rel).read_text(encoding="utf-8")
        clean_md = sanitize_text(raw_md)
        assert_clean(clean_md, rel)
        plain = re.sub(r"[#>*`\[\]()|_-]+", " ", clean_md)
        pages_data.append(
            {
                "id": f"p{idx}",
                "group": group,
                "title": title,
                "rel": rel,
                "md": clean_md,
                "plain": re.sub(r"\s+", " ", plain),
                "html": md_to_html(clean_md, rel, page_map, img_cache),
            }
        )

    # 1. 先执行纯标准库产出（零第三方依赖，本机任意 python3 均可直接跑通）
    clean_dir = build_lark_clean_dir(pages_data)
    html_out = build_offline_html(pages_data)

    # 2. 按需生成 .docx（若本机未装 python-docx 则自动跳过，不影响 Dola Work 增量同步）
    docx_out = None
    ch_dir = None
    try:
        docx_out = build_lark_docx(pages_data)
        ch_dir = build_lark_chapters_docx(pages_data)
    except ModuleNotFoundError:
        pass

    print("OK! 飞书与 Dola Work 脱敏打包完成（隐私零泄露校验通过）：")
    print(f"  1. {clean_dir}/  (Dola Work 增量同步舱：含 UPDATE_LOG.md / LATEST_DIFF.md / 映射模板)")
    print(f"  2. {html_out}  ({html_out.stat().st_size / 1024 / 1024:.2f} MB)")
    print(f"  3. {DIST / '可视化实测简报.html'}  (纯内联 SVG 汇报简报，零外链)")
    if docx_out and ch_dir:
        print(f"  4. {ch_dir}/  ({len(pages_data)} 篇按章精排 .docx，供飞书『批量导入』)")
        print(f"  5. {docx_out}  ({docx_out.stat().st_size / 1024 / 1024:.2f} MB)")
    else:
        print("  [提示] 本机系统 Python 未安装 python-docx，已跳过 .docx 重新生成（不影响 Dola Work 增量同步；如需生成 .docx 可执行: pip3 install python-docx）")


if __name__ == "__main__":
    main()
