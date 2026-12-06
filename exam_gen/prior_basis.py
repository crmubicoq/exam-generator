"""원고 없이 기출문제와 해설만 있을 때: 기출 해설을 '근거 문서(PDF)'로 만들어 원고처럼 등록한다
(문제변형 시험판, feature/variant 브랜치 전용).

- 기출 1문항 = 근거 문서 1쪽. 쪽에는 해설과, 주어진 정답에서 확실히 참으로 확인되는 내용만 싣는다.
  · 진위형 정답 O → 진술 자체가 참 / 정답 X 진술은 싣지 않는다(거짓 문장이 근거로 쓰이지 않게)
  · 선다형 '옳은 것' → 정답 보기가 참 / '옳지 않은 것' → 정답이 아닌 보기 3개가 참
  · 단답형 → 발문과 정답 용어
  · 조합형(ㄱㄴㄷㄹ)은 진술별 참·거짓을 알 수 없어 해설만 싣는다
- 등록 후 각 기출을 자기 쪽에 연결하므로, 변형 출제의 근거 대조·하이라이트가 이 문서 위에서 그대로 동작한다.
- 한계: 해설·정답에 적힌 내용 안에서만 변형할 수 있다. 기출 정답이 틀렸으면 근거도 틀린다(해설 만들기에서 정답 확인 권장).
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pymupdf

from .output.evidence_pdf import A4, _archive, _css, _e
from .variant import _is_positive

TITLE = "기출 해설 근거 문서"


def facts(it: dict) -> list[str]:
    """주어진 정답에서 참으로 확인되는 문장."""
    t, ans = it.get("type"), str(it.get("answer", "")).strip()
    if t == "ox":
        return [it["stem"].strip()] if ans.upper() == "O" and it.get("stem") else []
    if t == "short":
        return [f"{it.get('stem', '').strip()} — 정답: {ans}"] if ans else []
    if t == "mcq" and not it.get("statements"):
        ch = [c["text"] for c in it.get("choices") or [] if c.get("text")]
        if not ans.isdigit() or not (1 <= int(ans) <= len(ch)):
            return []
        if not all(_is_sentence(c) for c in ch):
            return []  # 보기가 이름·용어뿐이면(예: '비영업대금의 이익') 참·거짓 문장이 아니다 — 해설만 싣는다
        k = int(ans) - 1
        return [ch[k]] if _is_positive(it) else [c for i, c in enumerate(ch) if i != k]
    return []


def _is_sentence(text: str) -> bool:
    """서술 문장인지('~다', '~다.' 로 끝남)."""
    return bool(re.search(r"다[.\s)]*$", (text or "").strip()))


def usable(project) -> list[dict]:
    """근거 문서에 넣을 수 있는 기출: 해설이 있거나 참으로 확인되는 문장이 있는 것."""
    return [it for it in project.items(status=["prior"])
            if str(it.get("explanation") or "").strip() or facts(it)]


def build_pdf(items: list[dict], out: Path) -> list[str]:
    """기출마다 새 쪽에서 시작하는 PDF를 만든다. 반환: 쪽 순서대로의 기출 키(긴 기출이 두 쪽이면 첫 쪽 기준)."""
    css = _css() + " .k{color:#666;font-size:8.5pt} .f{margin-left:10pt}"
    writer = pymupdf.DocumentWriter(str(out))
    rect = pymupdf.Rect(0, 0, A4[0], A4[1])
    where = rect + (50, 55, -50, -55)
    order = []
    for it in items:
        body = [f"<p class='k'>{_e(TITLE)} · 기출 {_e(it['key'])}</p>"]
        if str(it.get("explanation") or "").strip():
            body.append(f"<h2>해설</h2><p>{_e(it['explanation'].strip())}</p>")
        fs = facts(it)
        if fs:
            body.append("<h2>정답으로 확인되는 내용</h2>" + "".join(f"<p class='f'>· {_e(x)}</p>" for x in fs))
        story = pymupdf.Story(html="".join(body), user_css=css, archive=_archive())
        more = 1
        first = True
        while more:
            dev = writer.begin_page(rect)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            order.append(it["key"] if first else None)
            first = False
    writer.close()
    return order


def register(project) -> dict:
    """근거 문서를 만들어 원고로 등록하고 각 기출을 자기 쪽에 연결한다. 반환: {source, linked, skipped}."""
    items = usable(project)
    if not items:
        raise ValueError("해설이나 정답으로 확인되는 내용이 있는 기출이 없습니다. 먼저 '해설 만들기'로 해설을 만드세요.")
    with tempfile.TemporaryDirectory(prefix="prior_basis_") as td:
        pdf = Path(td) / f"{TITLE}.pdf"
        order = build_pdf(items, pdf)
        src = project.add_source(pdf, f"{TITLE}.pdf")
    sid = src["id"]
    project.set_page_map(sid, 1, "pdf", True)
    by_idx = {p["idx"]: p["g"] for p in project.pages if p["src"] == sid}
    linked = 0
    for idx, key in enumerate(order):
        if key is None or idx not in by_idx:
            continue
        it = project.item(key)
        g = by_idx[idx]
        it["page"], it["chasi"], it["source_pages"] = g, project.pages[g]["chasi"], [g]
        it["basis_page"] = {"source": sid, "idx": idx}
        project.save_item(it, "prior_basis_link", {"source": sid, "page": g})
        linked += 1
    all_priors = len(project.items(status=["prior"]))
    project.log("prior_basis", {"source": sid, "linked": linked, "skipped": all_priors - linked})
    return {"source": sid, "linked": linked, "skipped": all_priors - linked}
