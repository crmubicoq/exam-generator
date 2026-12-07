"""쇼츠용 출제 옵션·쇼츠 양식 엑셀(HO-261207-shorts-question-option)."""
import re
import uuid
from pathlib import Path

from jinja2 import Environment, StrictUndefined
from openpyxl import load_workbook

from exam_gen.config import PROMPTS_DIR, criteria
from exam_gen.generate import generator as gen
from exam_gen.llm.prompts import render
from exam_gen.validate import shorts

SAMPLE_PDF = Path(__file__).resolve().parents[1] / "input_17-43.pdf"

KW = dict(course="c", subject_tag="AI", objectives="목표", chasi=1, label="3", text="본문", prev_label="2", prev_text="앞",
          next_label="4", next_text="뒤", slots=[{"sid": "S0001", "spec": "선다형 · 난이도 중"}],
          related=[], avoid=["[mcq] 환각"], feedback=["S0001: 이유"], revise=[], variant=[])


def test_shorts_off_leaves_generate_prompt_unchanged():
    """옵션을 끄면(또는 예전 호출처럼 넘기지 않으면) 출제 지시문은 쇼츠 블록만 뺀 원래 지시문과 글자까지 같다."""
    src = (PROMPTS_DIR / "generate_user.j2").read_text(encoding="utf-8")
    block = re.compile(r"\{% if shorts is defined and shorts %\}.*?\{% endif %\}", re.S)
    assert len(block.findall(src)) == 1
    original = Environment(undefined=StrictUndefined, keep_trailing_newline=True).from_string(block.sub("", src))
    expect = original.render(**KW)
    assert render("generate_user.j2", **KW, shorts=False) == expect
    assert render("generate_user.j2", **KW) == expect          # 예전 호출(shorts 없음)
    on = render("generate_user.j2", **KW, shorts=True)
    assert "쇼츠용 짧은 문항" in on and "발문 40자 이하" in on and on != expect
    assert "쇼츠" not in render("generate_system.j2", rubric={lv: "x" for lv in criteria()["difficulty_levels"]})
    assert criteria()["defaults"]["shorts"] is False


def test_generator_passes_shorts_only_when_option_on(monkeypatch):
    seen = []
    real = gen.render

    def spy(name, **kw):
        if name == "generate_user.j2":
            seen.append(kw.get("shorts"))
        return real(name, **kw)

    monkeypatch.setattr(gen, "render", spy)
    p = _project()
    from exam_gen.llm.settings import LLMSettings
    from exam_gen.plan.slots import build_slots
    mock = LLMSettings(provider="mock", workers=1)
    opts = dict(criteria()["defaults"])
    slots = build_slots(p.pages, {3: 2}, opts, start_index=1, seed=1)
    gen.start_batch(p, mock, slots, opts, background=False)
    assert seen and not any(seen)
    items = p.items()
    assert items and not any(it.get("shorts") for it in items)
    seen.clear()
    on = shorts.apply_options({**opts, "shorts": True})
    assert on["combo_pct"] == 0 and on["difficulty_calibrate"] is False
    slots = build_slots(p.pages, {4: 2}, on, start_index=10, seed=10)
    b = gen.start_batch(p, mock, slots, on, background=False)
    assert seen and all(seen)
    made = p.items(batch=b)
    assert made and all(it.get("shorts") for it in made)
    # 모의 출제 문항은 길이 상한을 넘으므로 쇼츠 길이 사유로 탈락(수동확인)하거나 통과 문항은 상한 안이어야 한다
    for it in made:
        if it["status"] in ("auto_pass", "warn"):
            assert not shorts.check(it)


def test_length_limits_per_type():
    ok = {"type": "mcq", "stem": "가" * 40, "choices": [{"text": "나" * 20}] * 4, "explanation": "다" * 100}
    assert shorts.check(ok) == []
    bad = {**ok, "stem": "가" * 41, "choices": [{"text": "나" * 21}] + [{"text": "나"}] * 3}
    msg = shorts.check(bad)[0]
    assert msg.startswith("G3: 쇼츠용 길이 초과") and "문제 41자(상한 40자)" in msg and "보기1 21자" in msg
    assert shorts.check({"type": "ox", "stem": "가" * 60, "explanation": "다" * 100}) == []
    assert "해설 101자" in shorts.check({"type": "ox", "stem": "가", "explanation": "다" * 101})[0]
    assert "답 13자" in shorts.check({"type": "short", "stem": "가", "answer": "나" * 13, "explanation": "다"})[0]
    assert "합계" in shorts.check({"type": "ox", "stem": "가" * 60, "explanation": "다" * 100,
                                  "choices": [{"text": "x" * 90}]})[0]


def test_human_edit_over_limit_is_warning_not_fail():
    from exam_gen import review_ops
    p = _project()
    item = {"key": "K1", "type": "ox", "stem": "가" * 80, "answer": "O", "explanation": "나" * 30, "shorts": True,
            "page": 3, "slot": {"type": "ox", "difficulty": "하", "answer": "O"}, "statements": [], "choices": [],
            "evidence": [], "validation": {}}
    fails, warns = review_ops.revalidate_code(p, item)
    assert not any("쇼츠" in f for f in fails)
    assert any(w.startswith("쇼츠용 길이 초과(경고)") for w in warns)


def test_shorts_excel_columns_and_answers(tmp_path, monkeypatch):
    from exam_gen.output import export_log, shorts_excel
    p = _project()
    base = {"page": 3, "source_pages": [3], "status": "approved", "statements": [], "evidence": []}
    rows = [
        {**base, "key": "K00001", "type": "mcq", "stem": "환각이란?", "answer": "2",
         "choices": [{"text": "가"}, {"text": "나"}, {"text": "다"}, {"text": "라"}], "explanation": "해설1"},
        {**base, "key": "K00002", "type": "ox", "stem": "참이다.", "answer": "x", "choices": [], "explanation": "해설2"},
        {**base, "key": "K00003", "type": "short", "stem": "( )는?", "answer": "트랜스포머", "choices": [], "explanation": "해설3"},
        {**base, "key": "K00004", "type": "mcq", "stem": "조합", "answer": "1", "statements": [{"label": "ㄱ"}],
         "choices": [{"text": "ㄱ"}] * 4, "explanation": "해설4"},
    ]
    import exam_gen.output.numbering as numbering
    monkeypatch.setattr(numbering, "select", lambda items, batch=None, scope=None, draft=False:
                        [it for it in items if it["status"] == "approved"])  # 승인 해시 검사는 integrity 테스트가 따로 본다
    r = shorts_excel.write(p, rows, tmp_path / "s.xlsx", subject="AI 용어")
    assert r["count"] == 3 and r["skipped_combo"] == 1 and r["over"] == []
    ws = load_workbook(r["path"]).active
    assert [c.value for c in ws[1]] == shorts_excel.HEADER
    vals = [[c.value for c in row] for row in ws.iter_rows(min_row=2)]
    assert vals[0][:10] == ["선다형", "AI 용어", 1, "환각이란?", "가", "나", "다", "라", "2", "해설1"]
    assert vals[1][0] == "진위형" and vals[1][8] == "X" and vals[1][4] is None
    assert vals[2][0] == "단답형" and vals[2][8] == "트랜스포머"
    assert vals[0][10] == "AI출제" and "p." in vals[0][11] and vals[0][12] == "K00001"
    # quiz-shorts-maker 필수 열(app/quizdata.py REQUIRED)
    assert {"과목", "번호", "문제", "정답", "해설"} <= set(shorts_excel.HEADER)
    assert export_log.history(p)[0]["kind"] == "shorts"


def _project():
    import pytest
    if not SAMPLE_PDF.exists():
        pytest.skip("샘플 원고 없음")
    from exam_gen.store import Project
    p = Project.create("쇼츠 테스트", uuid.uuid4().hex[:8])
    sid = p.add_source(SAMPLE_PDF)["id"]
    p.set_page_map(sid, 17, "printed", True)
    return p
