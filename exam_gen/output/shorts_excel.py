"""쇼츠 양식 엑셀 — quiz-shorts-maker(쇼츠 영상 앱)가 그대로 읽는 열 배치(HO-261207-shorts-question-option).

열(첫 줄 머리글): 유형 · 과목 · 번호 · 문제 · 보기1~4 · 정답 · 해설 · 정답출처 · 근거 · 문항ID
- 유형: 선다형(정답은 보기 번호 1~4) · 진위형(정답 O/X) · 단답형(정답 칸에 답 글자)
- 정답출처: AI출제 · 근거: 원고 파일명과 쪽(사람 확인용 — 영상에는 나오지 않는다)
- 과목은 영상 태그줄에 나오므로 짧게(예: 'AI 용어')
기본 출력 대상은 승인한 문항만(numbering.select scope='approved').
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from ..validate import shorts
from . import export_log, numbering
from .excel import page_cell

HEADER = ["유형", "과목", "번호", "문제", "보기1", "보기2", "보기3", "보기4", "정답", "해설", "정답출처", "근거", "문항ID"]
TYPE_KO = {"mcq": "선다형", "ox": "진위형", "short": "단답형"}
WIDTH = {"A": 8, "B": 10, "C": 6, "D": 40, "E": 18, "F": 18, "G": 18, "H": 18, "I": 8, "J": 50, "K": 10, "L": 22, "M": 10}


def source_cell(project, item: dict) -> str:
    """근거: 원고 파일명 + 쪽(여러 원고면 파일명별)."""
    pc = page_cell(project, item)
    if not pc:
        return ""
    srcs = {project.pages[g]["src"] for g in item.get("source_pages") or [] if g < len(project.pages)}
    if len(srcs) == 1:
        name = next((Path(s["filename"]).stem for s in project.meta["sources"] if s["id"] in srcs), "")
        return f"{name} p.{pc}" if name else f"p.{pc}"
    return pc


def row(project, item: dict, subject: str, no: int) -> list:
    t = item["type"]
    ch = [c.get("text", "") for c in item.get("choices") or []] if t == "mcq" else []
    ch = (ch + [""] * 4)[:4]
    ans = str(item.get("answer", "")).strip()
    if t == "ox":
        ans = ans.upper()
    return [TYPE_KO[t], subject, no, item.get("stem", ""), *ch, ans, item.get("explanation", ""),
            "AI출제", source_cell(project, item), item["key"]]


def write(project, items_all: list[dict], out_path: Path, *, subject: str, scope: str = "approved",
          batch: int | None = None) -> dict:
    """쇼츠 양식 엑셀을 만든다. 조합형(ㄱㄴㄷㄹ)은 영상 양식에 없으므로 뺀다."""
    sel = [it for it in numbering.select(items_all, batch=batch, scope=scope) if not it.get("statements")]
    final = numbering.number(sel, "continuous", (project.meta.get("options") or {}).get("order_by", "key"))
    wb = Workbook()
    ws = wb.active
    ws.title = "쇼츠"
    ws.append(HEADER)
    for c in ws[1]:
        c.font = Font(bold=True)
    long_fill = PatternFill("solid", fgColor="FFF2CC")
    over = []
    for it in final:
        ws.append(row(project, it, subject, it["no"]))
        if shorts.check(it):  # 길이 상한을 넘는 문항(사람 수정·쇼츠 옵션 없이 낸 문항)은 노란 행으로 알린다
            over.append(it["key"])
            for c in ws[ws.max_row]:
                c.fill = long_fill
    for col, w in WIDTH.items():
        ws.column_dimensions[col].width = w
    for r in ws.iter_rows(min_row=2):
        for c in r:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    export_log.record(project, "shorts", out_path, final, scope=scope, batch=batch)
    return {"path": str(out_path), "count": len(final), "over": over,
            "skipped_combo": len(numbering.select(items_all, batch=batch, scope=scope)) - len(sel)}
