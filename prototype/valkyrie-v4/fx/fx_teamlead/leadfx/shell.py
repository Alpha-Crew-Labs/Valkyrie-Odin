"""문서 껍데기 — 팀장님 원본 HTML(template/)의 CSS · 로고를 그대로 쓰고, 글꼴(Paperlogy)은 쓰인 글자만 골라 넣는다.
두 화면(적정환율 · 방향 시그널)을 한 파일의 1페이지 · 2페이지로 묶는다 (document).

원본처럼 woff 를 base64 로 박는다. fonts/ 의 전체 글꼴(ttf)이 있으면 그 페이지에 쓰인 글자만 잘라(subset) 넣고,
없으면 원본 HTML 에 박혀 있던 글꼴을 그대로 쓴다(원본에 없던 한글 글자는 기본 글꼴로 보일 수 있다).
"""
from __future__ import annotations

import base64
import io
import re
from functools import lru_cache

from .settings import PROJECT_DIR, TEMPLATE_DIR, get_logger

log = get_logger(__name__)
get_logger("fontTools").setLevel("ERROR")
FONT_DIR = PROJECT_DIR / "fonts"
WEIGHTS = {400: "Paperlogy-4Regular.ttf", 600: "Paperlogy-6SemiBold.ttf", 800: "Paperlogy-8ExtraBold.ttf"}
TEMPLATES = {"final": "final_v11.html", "momentum": "momentum_v11.html"}   # 원본 대쉬보드_최종_v11 · 대쉬보드_모멘텀_v11


@lru_cache(maxsize=None)
def _template(kind: str) -> dict:
    s = (TEMPLATE_DIR / TEMPLATES[kind]).read_text(encoding="utf-8")
    style = s[s.find("<style>") + 7:s.find("</style>")]
    faces = re.findall(r"@font-face\{.*?\}", style, re.S)
    css = re.sub(r"@font-face\{.*?\}", "", style, flags=re.S)
    k = s.find('<div class="logo"')
    e = s.find("</div></header>")
    return {"faces": "".join(faces), "css": css, "logo": s[k:e + 6]}


def _subset_faces(text: str) -> str | None:
    if not all((FONT_DIR / f).exists() for f in WEIGHTS.values()):
        return None
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont
    except ImportError:
        return None
    out = []
    chars = "".join(sorted(set(text) | set("0123456789+-−.,%()~·:/ ")))
    for w, f in WEIGHTS.items():
        font = TTFont(FONT_DIR / f)
        opt = subset.Options()
        opt.flavor = "woff"
        opt.layout_features = ["*"]
        sub = subset.Subsetter(opt)
        sub.populate(text=chars)
        sub.subset(font)
        font.flavor = "woff"
        buf = io.BytesIO()
        font.save(buf)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        out.append(f"@font-face{{font-family:'Paperlogy';font-weight:{w};src:url(data:font/woff;base64,{b64}) format('woff')}}")
    return "".join(out)


# 한 파일에 여러 페이지 (2026-11-23): 맨 위 페이지 이동 표시 + 페이지 사이 구분, 인쇄하면 페이지마다 새 장.
# 원본 CSS 는 그대로 두고 이것만 덧붙인다 (색은 원본 토큰을 써서 다크 모드도 그대로 따라간다).
PAGES_CSS = (
    ".pnav{position:sticky;top:0;z-index:9;display:flex;justify-content:center;flex-wrap:wrap;gap:8px;"
    "padding:7px 16px;background:var(--bg);border-bottom:1px solid var(--line);font-size:13px}"
    ".pnav a{display:inline-flex;align-items:center;gap:7px;color:var(--ink);text-decoration:none;background:var(--card);"
    "border:1px solid var(--line);border-radius:4px;padding:4px 12px}"
    ".pnav a:hover{border-color:var(--or)}"
    ".pnav a b{display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;border-radius:50%;"
    "background:var(--or);color:#fff;font-size:11px;font-weight:700}"
    ".pg{scroll-margin-top:44px}"
    ".pg+.pg{margin-top:10px;padding-top:26px;border-top:3px solid var(--line)}"
    "@media print{.pnav{display:none}.pg+.pg{break-before:page;margin-top:0;padding-top:0;border-top:0}}"
)


def document(title: str, pages: list[dict]) -> str:
    """한 HTML 에 1페이지 · 2페이지 … 를 차례로 싣는다.

    pages = [{"id": "p1", "nav": "적정환율 모니터", "bar": 머리 막대 제목, "body": 본문(header 제외)}, …]
    CSS · 로고는 원본(final 템플릿 — 두 원본의 CSS 는 같다)에서, 글꼴은 모든 페이지 글자로 한 번에 잘라 넣는다."""
    from html import escape
    t = _template("final")
    nav = '<nav class="pnav">' + "".join(
        f'<a href="#{p["id"]}"><b>{i}</b>{escape(p["nav"])}</a>' for i, p in enumerate(pages, 1)) + "</nav>"
    text = re.sub(r"<[^>]+>", "", title + nav + "".join(p["bar"] + p["body"] for p in pages))
    faces = _subset_faces(text)
    if faces is None:
        log.warning("fonts/ 글꼴 없음 → 원본 HTML 의 글꼴 조각 사용")
        faces = t["faces"]
    head = ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1">\n'
            f'<title>{escape(title)}</title><style>{faces}{t["css"]}{PAGES_CSS}</style></head>')
    blocks = [f'<div class="wrap pg" id="{p["id"]}">\n<header class="top"><div class="bar">{escape(p["bar"])}</div>'
              f'{t["logo"]}</header>\n{p["body"]}\n</div>' for p in pages]
    return head + "<body>" + nav + "\n".join(blocks) + "</body></html>"
