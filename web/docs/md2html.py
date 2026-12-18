"""docs/DB 설계.md → docs/DB 설계.html (통신 명세서와 같은 모양). 이 문서에 쓰인 Markdown만 처리한다.

사용: cd web/docs && python3 md2html.py "DB 설계.md" "DB 설계.html"
"""
import html
import re
import sys

src, dst = sys.argv[1], sys.argv[2]
lines = open(src, encoding="utf-8").read().splitlines()


def inline(text):
    text = html.escape(text.replace("\\*", "*"), quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    return text


def slug(n):
    return f"s{n}"


out, toc, i, h2n = [], [], 0, 0
title = ""
while i < len(lines):
    line = lines[i]
    if line.startswith("```"):
        block = []
        i += 1
        while not lines[i].startswith("```"):
            block.append(lines[i]); i += 1
        out.append("<pre><code>" + html.escape("\n".join(block), quote=False) + "</code></pre>")
        i += 1
        continue
    if line.startswith("|"):
        rows = []
        while i < len(lines) and lines[i].startswith("|"):
            rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")]); i += 1
        head, body = rows[0], rows[2:]
        short = lambda c: ' class="nw"' if len(c) <= 5 else ""   # 비움·상태처럼 짧은 칸은 줄바꿈 안 함
        out.append("<table><thead><tr>" + "".join(f"<th{short(c)}>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>")
        for r in body:
            out.append("<tr>" + "".join(f"<td{short(c)}>{inline(c)}</td>" for c in r) + "</tr>")
        out.append("</tbody></table>")
        continue
    m = re.match(r"^(#{1,4}) (.*)", line)
    if m:
        level, text = len(m.group(1)), m.group(2)
        if level == 1:
            title = text
            out.append(f"<h1>{inline(text)}</h1>")
        elif level == 2:
            h2n += 1
            toc.append((slug(h2n), text))
            out.append(f'<h2 id="{slug(h2n)}">{inline(text)}</h2>')
        else:
            out.append(f"<h{level}>{inline(text)}</h{level}>")
        i += 1
        continue
    if re.match(r"^(\s*)([-*]|\d+\.) ", line):
        ordered = bool(re.match(r"^\s*\d+\. ", line))
        tag = "ol" if ordered else "ul"
        out.append(f"<{tag}>")
        while i < len(lines) and re.match(r"^\s*([-*]|\d+\.) ", lines[i]):
            out.append("<li>" + inline(re.sub(r"^\s*([-*]|\d+\.) ", "", lines[i])) + "</li>"); i += 1
        out.append(f"</{tag}>")
        continue
    if not line.strip():
        i += 1
        continue
    para = []
    while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||```|\s*([-*]|\d+\.) )", lines[i]):
        para.append(lines[i]); i += 1
    text = " ".join(para)
    cls = ' class="meta"' if text.startswith("2026-") else ""
    out.append(f"<p{cls}>{inline(text)}</p>")

# 첫 meta 문단 뒤에 목차
toc_html = '<nav class="toc"><b>목차</b><ul>' + "".join(f'<li><a href="#{a}">{inline(t)}</a></li>' for a, t in toc) + "</ul></nav>"
body = "\n".join(out)
first_h2 = body.index("<h2 ")
body = body[:first_h2] + toc_html + "\n" + body[first_h2:]

page = f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<!-- 이 파일은 "DB 설계.md"에서 만든다. 내용은 .md를 고친 뒤 다시 만든다. -->
<style>
  :root {{ --text: #1d2329; --muted: #5d6874; --line: #d7dde3; --bg: #ffffff; --soft: #f4f6f8; --accent: #2563c9; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--text); font: 15px/1.6 system-ui, "Noto Sans KR", sans-serif; }}
  main {{ max-width: 1120px; margin: 0 auto; padding: 32px 24px 64px; }}
  h1 {{ font-size: 26px; margin: 0 0 4px; }}
  h2 {{ font-size: 20px; margin: 40px 0 12px; padding-top: 12px; border-top: 2px solid var(--line); }}
  h3 {{ font-size: 16px; margin: 24px 0 8px; }}
  p {{ margin: 8px 0; }}
  .meta {{ color: var(--muted); }}
  code {{ font-family: ui-monospace, "DejaVu Sans Mono", monospace; font-size: 13px; background: var(--soft); padding: 1px 5px; border-radius: 4px; }}
  pre {{ background: var(--soft); border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; overflow-x: auto; }}
  pre code {{ background: none; padding: 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 8px 0 16px; font-size: 14px; }}
  th, td {{ border: 1px solid var(--line); padding: 7px 9px; text-align: left; vertical-align: top; }}
  th {{ background: var(--soft); font-weight: 700; }}
  nav.toc {{ background: var(--soft); border: 1px solid var(--line); border-radius: 8px; padding: 10px 18px; margin: 16px 0; }}
  nav.toc ul {{ margin: 4px 0; padding-left: 0; list-style: none; columns: 2; }}
  .nw {{ white-space: nowrap; }}
  a {{ color: var(--accent); }}
  li {{ margin: 3px 0; }}
</style>
</head>
<body>
<main>
{body}
</main>
</body>
</html>
"""
open(dst, "w", encoding="utf-8").write(page)
print("ok", len(toc), "sections")
