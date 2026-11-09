"""문제변형 시험판(feature/variant): 기출 변형 출제."""
from pathlib import Path

from exam_gen import variant as V
from exam_gen.config import criteria
from exam_gen.generate import generator as gen
from exam_gen.ingest import prior_items as P
from exam_gen.llm.settings import LLMSettings

SAMPLE_PDF = Path(__file__).resolve().parents[1] / "input_17-43.pdf"
MOCK = LLMSettings(provider="mock", workers=1)


def _project_with_priors():
    import uuid
    from exam_gen.store import Project
    p = Project.create("기출 변형 테스트", uuid.uuid4().hex[:8])
    sid = p.add_source(SAMPLE_PDF)["id"]
    p.set_page_map(sid, 17, "printed", True)
    priors = [{"type": "mcq", "stem": p.page_text(3)[:80] + " 이에 대한 설명으로 옳지 않은 것은?",
               "choices": ["가", "나", "다", "라"], "answer": "2", "explanation": "해설"},
              {"type": "ox", "stem": p.page_text(5)[:120], "answer": "O", "explanation": ""}]
    assert P.save(p, priors, "자체기출.xlsx") == 2
    return p


def test_variant_slots_targets():
    p = _project_with_priors()
    keys = [it["key"] for it in V.eligible(p)]
    assert len(keys) == 2
    slots = V.variant_slots(p, keys, ["format", "polarity", "case", "level"], per=1, level="최상")
    assert len(slots) == 8 and all(s["variant_of"] in keys and s["page"] is not None for s in slots)
    mcq, ox = keys[0], keys[1]
    by = {(s["variant_of"], s["variant"]["kind"]): s for s in slots}
    assert by[(mcq, "format")]["type"] == "short"          # 선다형 → 단답형
    assert by[(ox, "format")]["type"] == "mcq"             # 진위형 → 선다형
    pol = by[(mcq, "polarity")]
    assert pol["type"] == "mcq" and pol["polarity"] == "positive" and pol["answer"] != "2"  # 방향·정답 위치 바뀜
    assert by[(mcq, "case")]["difficulty"] == "상"
    assert by[(mcq, "level")]["difficulty"] == "최상"
    assert "원본 기출" not in by[(mcq, "format")]["variant"]["old"] and "정답: 2" in by[(mcq, "format")]["variant"]["old"]
    # 출제 지시문에 원본 기출과 변형 방법이 들어간다
    from exam_gen.llm.prompts import render
    user = render("generate_user.j2", course="c", subject_tag="", objectives="", prev_text="", next_text="", chasi=1, label="1", text="t", slots=[], related=[], avoid=[],
                  feedback=[], revise=[], variant=[{"sid": "S0001", "type_ko": "단답형", **by[(mcq, "format")]["variant"]}])
    assert "기출 변형 슬롯" in user and "정답: 2" in user and "형식 바꾸기 → 단답형" in user


def test_variant_batch_with_mock_records_origin():
    p = _project_with_priors()
    keys = [it["key"] for it in V.eligible(p)]
    b = V.start_variant(p, MOCK, keys, ["distractor"], per=1, background=False)
    assert b is not None
    made = [it for it in p.items(batch=b) if it.get("variant_of")]
    assert made, "모의 출제에서 변형 문항이 만들어져야 한다"
    for it in made:
        assert it["variant_of"] in keys and it["variant"]["kind"] == "distractor"
        if it["status"] in ("auto_pass", "warn"):
            assert any(w.startswith("기출 변형(") for w in it["validation"]["warnings"])
    assert len(V.variants_of(p, made[0]["variant_of"])) >= 1
    assert p.batches()[-1]["kind"] == "variant" if hasattr(p, "batches") else True


def test_variant_check_blocks_copy_of_original_but_not_same_concept():
    p = _project_with_priors()
    prior = V.eligible(p)[0]
    slot = V.variant_slots(p, [prior["key"]], ["distractor"])[0]
    pipe = gen.Pipeline(p, MOCK, 0, [slot], {**criteria()["defaults"]})
    copy_item = {"type": "mcq", "stem": prior["stem"], "choices": prior["choices"], "statements": [],
                 "answer": "1", "explanation": prior.get("explanation", ""), "key_point": prior["key_point"]}
    assert pipe._variant_check(copy_item, slot), "원본을 그대로 옮기면 탈락"
    fresh = {"type": "short", "stem": "다음 괄호 안에 들어갈 용어를 작성하시오. [완전히 새로운 문장 구성]",
             "choices": [], "statements": [], "answer": "용어", "explanation": "새 해설이다.", "key_point": prior["key_point"]}
    assert not pipe._variant_check(fresh, slot)
    # 원본 기출은 일반 G6 비교 대상에서 빠진다(같은 개념은 허용)
    assert all(e.get("key") != prior["key"] for e in pipe._dedup_others(slot))
