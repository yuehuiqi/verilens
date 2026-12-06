#!/usr/bin/env python3
"""将 submission/产品说明计划书.md 转换为精排 A4 PDF（submission/产品说明计划书.pdf）。

零第三方依赖：内置 Markdown -> HTML 排版器，调用本机 Google Chrome Headless 导出高质量矢量 PDF。
用法（填入最终 HTTPS / 仓库 / 视频链接后重导）：
    python3 scripts/export_pdf.py
"""
from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MD_PATH = ROOT / "submission" / "产品说明计划书.md"
PDF_PATH = ROOT / "submission" / "产品说明计划书.pdf"

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
]


def find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if os.path.exists(c):
            return c
        res = subprocess.run(["which", c], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    sys.exit("未找到 Chrome/Chromium，无法导出 PDF")


def inline_md(text: str) -> str:
    # Escape HTML first
    s = html.escape(text)
    # Inline code
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    # Bold
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    # Italic
    s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)
    # Markdown links [text](url)
    def _link(m: re.Match) -> str:
        label, url = m.group(1), m.group(2)
        if url.startswith(("http://", "https://")):
            return f'<a href="{url}">{label}</a>'
        return f"<span>{label}</span>"
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link, s)
    # Bare URLs
    s = re.sub(r'(?<!href=")(https?://[^\s<）)，。；]+)', r'<a href="\1">\1</a>', s)
    return s


def md_to_html(md_text: str) -> str:
    lines = md_text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    first_h1 = True

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Horizontal rule
        if stripped == "---":
            out.append("<hr>")
            i += 1
            continue

        # Headings
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            lvl = len(m.group(1))
            content = inline_md(m.group(2).strip())
            if lvl == 1 and first_h1:
                first_h1 = False
                out.append(f'<div class="doc-kicker">知乎黑客松 S3 · 湾区共创季 · 产品说明计划书</div>')
                out.append(f'<h1 class="doc-title">{content}</h1>')
            else:
                out.append(f"<h{lvl}>{content}</h{lvl}>")
            i += 1
            continue

        # Standalone image ![alt](path)
        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if m_img:
            alt = html.escape(m_img.group(1))
            src = m_img.group(2).strip()
            if src.startswith(("http://", "https://")):
                src_url = src
            else:
                cand = (MD_PATH.parent / src).resolve()
                if not cand.exists():
                    cand = (ROOT / src).resolve()
                src_url = cand.as_uri() if cand.exists() else src
            cls = "fig arch" if "architecture" in src else "fig"
            out.append(f'<figure class="{cls}"><img src="{src_url}" alt="{alt}"><figcaption>{alt}</figcaption></figure>')
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            bq_lines = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(lines[i].strip()[1:].strip())
                i += 1
            joined = "<br>".join(inline_md(x.rstrip(" ")) for x in bq_lines)
            cls = "meta-box" if "参赛赛道" in "".join(bq_lines) else "callout"
            out.append(f'<div class="{cls}">{joined}</div>')
            continue

        # Markdown Table
        if "|" in stripped and i + 1 < n and re.match(r"^\s*\|?[\s:\-|]+\|\s*$", lines[i + 1]):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            is_kpi = len(header) >= 6 and "引用原文可核对率" in header[0]
            cls = "kpi-table" if is_kpi else "data-table"
            ths = "".join(f"<th>{inline_md(c)}</th>" for c in header)
            trs = "".join("<tr>" + "".join(f"<td>{inline_md(c)}</td>" for c in r) + "</tr>" for r in rows)
            out.append(f'<div class="tbl-wrap"><table class="{cls}"><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table></div>')
            continue

        # Unordered list
        if re.match(r"^[-*]\s+", stripped):
            items = []
            while i < n and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]))
                i += 1
            lis = "".join(f"<li>{inline_md(x)}</li>" for x in items)
            out.append(f"<ul>{lis}</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]))
                i += 1
            lis = "".join(f"<li>{inline_md(x)}</li>" for x in items)
            out.append(f"<ol>{lis}</ol>")
            continue

        # Paragraph
        para = [stripped]
        i += 1
        while i < n and lines[i].strip() and not re.match(r"^(#{1,4}\s|>|[-*]\s|\d+\.\s|---|\!\[|\|)", lines[i].strip()):
            para.append(lines[i].strip())
            i += 1
        out.append(f"<p>{inline_md(' '.join(para))}</p>")

    return "\n".join(out)


CSS = """
@page {
  size: A4;
  margin: 16mm 16mm 18mm 16mm;
  @bottom-right {
    content: "真知镜 · 产品说明计划书   第 " counter(page) " / " counter(pages) " 页";
    font-family: -apple-system, "PingFang SC", "Noto Sans CJK SC", sans-serif;
    font-size: 8.5pt;
    color: #7b869a;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  color: #10213f;
  background: #ffffff;
  font-family: -apple-system, "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "Microsoft YaHei", sans-serif;
  font-size: 10pt;
  line-height: 1.68;
}
.top-rule {
  height: 5px;
  background: linear-gradient(90deg, #10213f 0%, #0a62f0 70%, #0b8a62 100%);
  margin-bottom: 14px;
  border-radius: 2px;
}
.doc-kicker {
  font-size: 9pt;
  font-weight: 700;
  color: #0a62f0;
  letter-spacing: 0.08em;
  margin-bottom: 6px;
}
h1.doc-title {
  font-family: "Songti SC", "Noto Serif CJK SC", "STSong", serif;
  font-size: 22pt;
  line-height: 1.3;
  margin: 0 0 12px;
  color: #10213f;
}
h2 {
  font-family: "Songti SC", "Noto Serif CJK SC", "STSong", serif;
  font-size: 13.5pt;
  color: #10213f;
  margin: 18px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1.5px solid #10213f;
  break-after: avoid;
  page-break-after: avoid;
}
h3 {
  font-size: 10.8pt;
  color: #10213f;
  margin: 13px 0 5px;
  break-after: avoid;
  page-break-after: avoid;
}
p { margin: 5px 0 7px; }
ul, ol { margin: 5px 0 8px; padding-left: 1.4em; }
li { margin: 3.5px 0; }
hr { border: 0; border-top: 1px solid #dde2ea; margin: 12px 0; }
a { color: #0a62f0; text-decoration: none; word-break: break-all; }
code {
  font-family: ui-monospace, "SFMono-Regular", Menlo, monospace;
  font-size: 8.8pt;
  background: #f1f4f9;
  color: #10213f;
  padding: 1px 4px;
  border-radius: 3px;
}
.meta-box {
  background: #f6f8fc;
  border: 1px solid #d5e0f2;
  border-left: 4px solid #0a62f0;
  padding: 10px 14px;
  border-radius: 6px;
  font-size: 9.4pt;
  line-height: 1.75;
  margin-bottom: 12px;
}
.callout {
  background: #fffaf0;
  border: 1px solid #eed7a8;
  border-left: 4px solid #b86e00;
  padding: 8px 12px;
  border-radius: 5px;
  font-size: 9.3pt;
  color: #46536b;
  margin: 8px 0;
  break-inside: avoid;
}
.tbl-wrap { margin: 8px 0 11px; break-inside: avoid; page-break-inside: avoid; }
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 8.8pt;
  line-height: 1.5;
}
th, td {
  border: 1px solid #dce2ec;
  padding: 5.5px 8px;
  vertical-align: top;
  text-align: left;
}
th {
  background: #f2f5fa;
  color: #10213f;
  font-weight: 700;
}
.kpi-table th {
  background: #10213f;
  color: #ffffff;
  text-align: center;
  font-size: 8.2pt;
  padding: 6px 5px;
}
.kpi-table td {
  text-align: center;
  background: #fbfcfe;
  font-size: 9.5pt;
  color: #0a62f0;
  padding: 7px 5px;
}
figure.fig {
  margin: 10px 0 12px;
  padding: 8px;
  border: 1px solid #dde2ea;
  border-radius: 8px;
  background: #fbfcfe;
  text-align: center;
  break-inside: avoid;
  page-break-inside: avoid;
}
figure.fig img {
  max-width: 100%;
  max-height: 410px;
  width: auto;
  height: auto;
  display: block;
  margin: 0 auto;
  border-radius: 4px;
  border: 1px solid #e6ebf2;
}
figure.fig.arch img {
  max-height: 460px;
  border: 0;
}
figure.fig figcaption {
  margin-top: 6px;
  font-size: 8.5pt;
  color: #5c687e;
}
"""


def main() -> None:
    chrome = find_chrome()
    md_text = MD_PATH.read_text(encoding="utf-8")
    body = md_to_html(md_text)
    full_html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>真知镜 · 产品说明计划书</title>
<style>{CSS}</style>
</head>
<body>
<div class="top-rule"></div>
{body}
</body>
</html>"""

    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(full_html)
        tmp_html = f.name

    try:
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--allow-file-access-from-files",
            f"--print-to-pdf={PDF_PATH}",
            "--no-pdf-header-footer",
            "file://" + tmp_html,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not PDF_PATH.exists():
            sys.exit(f"PDF 导出失败: {res.stderr}")
        size_kb = PDF_PATH.stat().st_size / 1024
        print(f"已导出: {PDF_PATH} ({size_kb:.1f} KB)")
    finally:
        if os.path.exists(tmp_html):
            os.remove(tmp_html)


if __name__ == "__main__":
    main()
