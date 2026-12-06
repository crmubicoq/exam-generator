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
    assert "항목 바꾸기" in user and "상식으로 걸러지는 오답" in user  # 2026-11-10: 변형 정답 단서 줄이기
    assert "원고 기준을 묻는다" in user and "원고 개념으로 명시" in V.KINDS["case"]["guide"]  # 상식 단서 대응 (가)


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


# ---------- 2단계: 해설 만들기 ----------
def test_explain_manuscript_draft_and_apply():
    from exam_gen import explain as X
    p = _project_with_priors()
    keys = [it["key"] for it in X.missing(p)]
    assert len(keys) == 1  # 해설이 빈 기출(진위형)만
    r = X.run(p, MOCK, keys, web_fallback=False)
    assert r["ok"] == 1
    d = p.item(keys[0])["explain_draft"]
    assert d["mode"] == "manuscript" and d["evidence"][0]["level"] in ("L1", "L2") and d["explanation"]
    it = X.apply(p, keys[0], None, who="검수자")
    assert it["explanation"] and "explain_draft" not in it and it["explain_src"]["by"] == "검수자"
    assert not X.missing(p)


def test_explain_contradiction_and_unverified_web(monkeypatch):
    from exam_gen import explain as X
    from exam_gen.generate import mock
    p = _project_with_priors()
    key = X.missing(p)[0]["key"]
    # 근거가 다른 답을 가리키면 해설을 쓰지 않는다
    monkeypatch.setattr(mock, "_explain", lambda ctx: {"answer_check": "contradicts", "answer_by_source": "X",
                                                       "explanation": "써서는 안 됨", "evidence": [], "sources": []})
    X.run(p, MOCK, [key])
    d = p.item(key)["explain_draft"]
    assert d["status"] == "answer" and d["explanation"] == "" and "X" in d["problems"][0]
    # 웹: 인용문이 본문에 있으면 확인, 블로그는 믿기 어려운 출처, 내려받기 실패는 '자동 확인 안 됨'
    src = [{"url": "https://www.law.go.kr/a", "quote": "지연이체 서비스는 3시간 뒤 입금된다"},
           {"url": "https://blog.naver.com/x", "quote": "지연이체 서비스는 3시간 뒤 입금된다"},
           {"url": "https://gone.example/z", "quote": "아무 문장"}]
    pages = {"https://www.law.go.kr/a": "<p>제1조 지연이체 서비스는\n3시간 뒤 입금된다.</p>",
             "https://blog.naver.com/x": "지연이체 서비스는 3시간 뒤 입금된다"}
    chk = X._check_web(src, fetch=lambda u: pages.get(u, ""))
    assert chk[0]["verified"] is True and not chk[0]["low_trust"]
    assert chk[1]["low_trust"] and chk[2]["verified"] is None
    # 웹 모드 초안은 확인된 믿을 만한 출처가 없으면 '사람 확인 필요'
    monkeypatch.setattr(mock, "_explain", lambda ctx: {"answer_check": "supported", "explanation": "해설이다.",
                                                       "evidence": [], "sources": src[1:]})
    X.discard(p, key)
    it = p.item(key)
    it["page"] = None
    p.save_item(it, "test", {})
    X.run(p, MOCK, [key], web_fallback=True, fetch=lambda u: pages.get(u, ""))
    d = p.item(key)["explain_draft"]
    assert d["mode"] == "web" and d["status"] == "check" and any("웹 검색 해설" in x for x in d["problems"])


def test_explain_web_requires_claude_subscription():
    import pytest
    from exam_gen import explain as X
    p = _project_with_priors()
    with pytest.raises(ValueError):
        X.run(p, LLMSettings(provider="codex_cli"), [X.missing(p)[0]["key"]], web_fallback=True)


# ---------- 3단계: 원고 없이 기출+해설 → 근거 문서 ----------
def test_prior_basis_document_and_variant_without_manuscript():
    import uuid
    from exam_gen import prior_basis as PB
    from exam_gen.store import Project
    p = Project.create("원고 없음", uuid.uuid4().hex[:8])
    P.save(p, [
        {"type": "mcq", "stem": "지연이체 서비스에 대한 설명으로 옳지 않은 것은?",
         "choices": ["이체 후 3시간 뒤에 입금된다", "창구 거래에는 적용되지 않는다", "취소할 수 없다", "전자금융거래에 적용된다"],
         "answer": "3", "explanation": "지연이체 서비스는 입금 전까지 취소할 수 있다. 전자금융거래에서 이체 후 3시간 뒤에 입금된다."},
        {"type": "ox", "stem": "보이스피싱 피해금 환급은 피해구제 신청 후 진행된다.", "answer": "X", "explanation": ""},
    ], "자체기출.xlsx")
    mcq, ox = sorted(p.items(status=["prior"]), key=lambda x: x["key"])
    assert "취소할 수 없다" not in PB.facts(mcq) and "창구 거래에는 적용되지 않는다" in PB.facts(mcq)
    assert PB.facts(ox) == []  # 정답 X 진술은 근거에 넣지 않는다
    assert [it["key"] for it in PB.usable(p)] == [mcq["key"]]
    r = PB.register(p)
    assert r["linked"] == 1 and r["skipped"] == 1
    linked = p.item(mcq["key"])
    assert linked["page"] is not None and "입금 전까지 취소할 수 있다" in p.page_text(linked["page"]).replace("\n", " ")
    assert "취소할 수 없다" not in p.page_text(linked["page"])
    # 근거 문서 위에서 변형 출제(모의)가 돈다
    assert [it["key"] for it in V.eligible(p)] == [mcq["key"]]
    b = V.start_variant(p, MOCK, [mcq["key"]], ["format"], background=False)
    assert any(it.get("variant_of") == mcq["key"] for it in p.items(batch=b))


def test_explain_proposes_answer_when_missing_and_basis_skips_noun_choices(monkeypatch):
    import uuid
    from exam_gen import explain as X
    from exam_gen import prior_basis as PB
    from exam_gen.generate import mock
    from exam_gen.store import Project
    p = Project.create("정답 없음", uuid.uuid4().hex[:8])
    P.save(p, [{"type": "mcq", "stem": "원천징수 세율이 가장 높은 것은?",
                "choices": ["비영업대금의 이익", "비실명 금융자산에 대한 이자", "잉여금의 배당", "인정배당"],
                "answer": "", "explanation": ""}], "기출.txt")
    key = p.items(status=["prior"])[0]["key"]
    seen = {}

    def fake(ctx):
        seen["web"] = ctx.get("web")
        return {"answer_check": "supported", "answer_by_source": "2", "explanation": "비실명 이자는 90%로 가장 높다.",
                "evidence": [], "sources": [{"url": "https://www.law.go.kr/a", "quote": "비실명 이자 90"}]}
    monkeypatch.setattr(mock, "_explain", fake)
    X.run(p, MOCK, [key], web_fallback=True, fetch=lambda u: "비실명 이자 90 퍼센트")
    d = p.item(key)["explain_draft"]
    assert seen["web"] and d["no_answer"] and d["answer_by_source"] == "2"
    assert d["status"] == "check" and "정답을 제안" in d["problems"][0]  # 정답 제안은 늘 사람 확인
    it = X.apply(p, key, None, who="검수자")
    assert it["answer"] == "2" and it["answer_src"]["proposed"] == "2"
    assert PB.facts(it) == []  # 보기가 이름뿐이면 참 내용으로 쓰지 않는다
    assert [x["key"] for x in PB.usable(p)] == [key]  # 해설은 있으므로 근거 문서에는 들어간다


def test_sentence_level_original_copy_is_blocked_and_g5_sees_original():
    from exam_gen import explain as X
    from exam_gen.validate import review_llm
    p = _project_with_priors()
    prior = {"type": "mcq", "choices": [{"text": "집합투자기구가 상장주식을 대상으로 하는 장내파생상품을 직접 취득한 후 매도하여 발생한 매매차익은 이익에 포함되지 아니한다."}],
             "statements": [], "stem": "옳은 것은?"}
    copy_short = {"type": "short", "answer": "장내파생상품", "choices": [], "statements": [],
                  "stem": "다음 괄호 안에 들어갈 용어를 작성하시오. [집합투자기구가 상장주식을 대상으로 하는 (     )(을)를 직접 취득한 후 매도하여 얻은 매매차익은 이익에 포함되지 아니한다.]"}
    other = {"type": "short", "answer": "비영업대금의 이익", "choices": [], "statements": [],
             "stem": "다음 괄호 안에 들어갈 용어를 작성하시오. [(     )의 원천징수세율은 원칙적으로 25%이다.]"}
    assert V.sentence_similarity(copy_short, prior)[0] >= V.SENTENCE_BLOCK
    assert V.sentence_similarity(other, prior)[0] < V.SENTENCE_BLOCK
    slot = V.variant_slots(p, [V.eligible(p)[0]["key"]], ["format"])[0]
    note = review_llm._variant_note({"slot": slot})
    assert "원본 유사" in note and "정답: 2" in note
    assert review_llm._variant_note({"slot": {}}) == ""
    # Codex 교차 확인(모의)
    key = X.missing(p)[0]["key"]
    X.run(p, MOCK, [key])
    cc = X.cross_check(p, MOCK, key, provider="mock")
    assert cc["answer_ok"] and p.item(key)["explain_draft"]["cross_check"]["provider"] == "mock"


# ---------- 2026-11-10 보완 ----------
def test_short_distractor_asks_other_term_and_same_term_blocked():
    import uuid
    from exam_gen.store import Project
    p = Project.create("단답 변형", uuid.uuid4().hex[:8])
    sid = p.add_source(SAMPLE_PDF)["id"]
    p.set_page_map(sid, 17, "printed", True)
    P.save(p, [{"type": "short", "stem": "다음 괄호 안에 들어갈 용어를 작성하시오. [" + p.page_text(3)[:60] + " (     )]",
                "answer": "기억 보조 장치", "explanation": "해설이다."}], "자체기출.xlsx")
    key = V.eligible(p)[0]["key"]
    s = V.variant_slots(p, [key], ["distractor"])[0]
    assert s["type"] == "short" and "기억 보조 장치" in s["variant"]["guide"] and "다른 용어" in s["variant"]["guide"]
    pipe = gen.Pipeline(p, MOCK, 0, [s], {**criteria()["defaults"]})
    same = {"type": "short", "answer": "기억 보조 장치", "stem": "다음 괄호 안에 들어갈 용어를 작성하시오. [전혀 다른 문장으로 쓴 지문이다 (     )]",
            "choices": [], "statements": [], "explanation": "", "key_point": ""}
    assert any("같은 용어" in f for f in pipe._variant_check(same, s))


def test_original_explanation_sentence_reuse_blocked_except_basis_mode():
    old = {"status": "prior", "type": "mcq", "choices": [], "statements": [],
           "explanation": "정답은 2번이다. 공모 적격집합투자기구의 과세대상 이익은 원칙적으로 배당소득으로 과세되는 것이다."}
    new = {"type": "short", "answer": "배당소득", "choices": [], "statements": [],
           "stem": "다음 괄호 안에 들어갈 용어를 작성하시오. [공모 적격집합투자기구의 과세대상 이익은 원칙적으로 (     )(으)로 과세된다.]"}
    assert V.sentence_similarity(new, old)[0] >= V.SENTENCE_BLOCK
    assert V.sentence_similarity(new, {**old, "basis_page": {"idx": 0}})[0] < V.SENTENCE_BLOCK  # 해설이 유일한 근거인 모드


def test_variant_copy_rejected_in_code_gates_before_ai():
    p = _project_with_priors()
    prior = V.eligible(p)[0]
    s = V.variant_slots(p, [prior["key"]], ["distractor"])[0]
    pipe = gen.Pipeline(p, MOCK, 0, [s], {**criteria()["defaults"]})
    copy_item = {"type": "mcq", "stem": prior["stem"], "statements": [], "answer": "1", "explanation": "",
                 "choices": [{"text": c["text"], "is_true": False} for c in prior["choices"]], "evidence": [], "key_point": ""}
    pipe_fails = pipe._variant_check(copy_item, s)
    assert pipe_fails  # 코드 관문에서 바로 걸러 G4·G5 호출을 쓰지 않는다
    import inspect
    assert "_variant_check" in inspect.getsource(gen.Pipeline._code_gates)


def test_web_explanation_auto_cross_check(monkeypatch):
    from exam_gen import explain as X
    from exam_gen.generate import mock
    p = _project_with_priors()
    key = X.missing(p)[0]["key"]
    it = p.item(key)
    it["page"] = None
    p.save_item(it, "test", {})
    monkeypatch.setattr(mock, "_explain_check", lambda ctx: {"answer_ok": False, "your_answer": "X", "explanation_ok": False,
                                                             "issues": ["핵심 누락"], "fixed_explanation": "고친 해설이다."})
    X.run(p, MOCK, [key], web_fallback=True, fetch=lambda u: "")
    d = p.item(key)["explain_draft"]
    assert d["cross_check"]["issues"] == ["핵심 누락"] and d["status"] == "answer" and "Codex 교차 확인" in d["problems"][0]
    # 원고 해설은 기본으로 자동 확인하지 않는다
    p2 = _project_with_priors()
    k2 = X.missing(p2)[0]["key"]
    X.run(p2, MOCK, [k2])
    assert "cross_check" not in p2.item(k2)["explain_draft"]


def test_new_keys_do_not_overwrite_after_prior_rows_deleted():
    """기출(P…) 행을 지운 뒤 새 문항 키가 기존 K 키와 겹쳐 덮어쓰던 버그(main에도 있음, v1.1.1 예정)."""
    import uuid
    from exam_gen.store import Project
    p = Project.create("키 겹침 테스트", uuid.uuid4().hex[:8])
    for i in range(3):
        p.save_item({"key": f"P{i + 1:05d}", "status": "prior", "stem": f"기출 {i}"})
    for i in range(3):
        p.save_item({"status": "warn", "stem": f"문항 {i}"})
    p.delete_items(["P00001", "P00002", "P00003"])
    new = p.save_item({"status": "warn", "stem": "새 문항"})
    assert new["key"] == "K00004"
    assert len(p.items()) == 4
