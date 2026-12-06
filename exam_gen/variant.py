"""기출 변형 출제(문제변형 시험판, feature/variant 브랜치 전용).

등록한 기출(status prior, 원고 쪽 연결됨)을 출발점으로 같은 원고 근거에서 새 문항을 만든다.
- 근거는 기출이 아니라 원고에서 다시 찾는다(G2 근거 대조·G4·G5 그대로).
- 원본 기출·같은 기출의 다른 변형과 문장이 너무 비슷하면 탈락(generator._variant_check).
- 결과 문항에는 variant_of(원본 기출 키)·variant(종류)를 남긴다.
"""
from __future__ import annotations

import random
import re
import zlib

KINDS: dict[str, dict] = {
    "format": {"ko": "형식 바꾸기",
               "desc": "같은 내용을 다른 문항 유형으로 묻습니다(선다형 → 단답형, 진위형 → 선다형, 단답형 → 선다형).",
               "guide": "원본 기출과 같은 핵심 내용을 지정된 다른 문항 유형으로 묻는다. 원본의 발문·보기 문장을 그대로 옮기지 않는다."},
    "polarity": {"ko": "방향 바꾸기",
                 "desc": "'옳은 것 고르기' ↔ '옳지 않은 것 고르기'로 바꾸고 정답 위치도 바꿉니다(선다형 기출만, 그 밖은 형식 바꾸기로 처리).",
                 "guide": "원본 기출과 같은 주제를 묻되 고르는 방향(옳은 것 ↔ 옳지 않은 것)을 바꾼다. 보기는 원고 근거로 새로 구성하고, 원본 보기 문장을 그대로 쓰지 않는다."},
    "distractor": {"ko": "보기 새로 만들기",
                   "desc": "같은 개념을 같은 유형으로 묻되, 발문을 새로 쓰고 함정 보기를 원고의 다른 내용으로 새로 만듭니다.",
                   "guide": "원본 기출과 같은 개념을 같은 유형으로 묻되 발문을 새로 쓰고, 함정 보기는 원본과 다른 원고 내용으로 새로 만든다."},
    "case": {"ko": "사례 바꾸기",
             "desc": "같은 원리를 새로운 상황(고객·거래 사례)에 적용해 묻습니다. 난이도는 '상'으로 출제합니다.",
             "guide": ("원본 기출이 묻는 원리를 원본과 다른 구체적 사례(인물·상황·조건)에 적용해 판단하게 한다. 사례의 사실관계는 원고 내용 안에서만 만든다. "
                       "발문은 '원고의 ○○(분류·기준·단계·역할 구분)에 비추어 맞지 않는 것'처럼 판단 기준을 원고 개념으로 명시한다. "
                       "'적절하지 않은 대응'을 묻더라도 오답(정답 보기)은 실무상 그럴듯하지만 원고의 기준을 잘못 적용한 대응이어야 한다.")},
    "level": {"ko": "난이도 바꾸기",
              "desc": "같은 개념을 지정한 난이도(하·중·상·최상)로 다시 출제합니다.",
              "guide": "원본 기출과 같은 개념을 지정된 난이도에 맞게 다시 출제한다(쉽게: 단일 사실 확인, 어렵게: 조건 결합·비교·적용)."},
}
TYPE_KO = {"mcq": "선다형", "ox": "진위형", "short": "단답형"}
FORMAT_TO = {"mcq": "short", "ox": "mcq", "short": "mcq"}


def render_prior(it: dict) -> str:
    """AI에 보여 줄 원본 기출(정답·해설 포함)."""
    lines = [f"[{TYPE_KO.get(it.get('type'), it.get('type'))}] 발문: {it.get('stem', '')}"]
    lines += [f"  {s['label']}. {s['text']}" for s in it.get("statements") or []]
    lines += [f"  {i}) {c['text']}" for i, c in enumerate(it.get("choices") or [], 1)]
    lines.append(f"정답: {it.get('answer', '')}")
    if it.get("explanation"):
        lines.append(f"해설: {it['explanation']}")
    return "\n".join(lines)


_BLANK = re.compile(r"\(\s*\)")
_SHORT_HEAD = re.compile(r"^다음 괄호 안에 들어갈 (?:용어|말)[^.]*\.\s*")


def sentence_units(it: dict) -> list[str]:
    """원본 유사 검사용 문장 단위: 보기·진술, 진위형 진술, 단답형은 빈칸에 정답을 채운 문장.
    발문(묻는 말)은 같은 주제라 원래 비슷하므로 넣지 않는다."""
    out = [c.get("text", "") if isinstance(c, dict) else str(c) for c in it.get("choices") or []]
    out += [s.get("text", "") if isinstance(s, dict) else str(s) for s in it.get("statements") or []]
    if it.get("type") == "ox":
        out.append(it.get("stem", ""))
    if it.get("type") == "short":
        filled = _BLANK.sub(str(it.get("answer", "")), it.get("stem", ""))
        out.append(_SHORT_HEAD.sub("", filled).strip("[] "))
    return [u for u in out if len(_toks(u)) >= 4]


def explanation_units(it: dict) -> list[str]:
    """원본 해설 문장(원본 유사 검사용). 원고 없이 해설로 만든 근거 문서 모드(basis_page)는 해설이 유일한 근거라 빼다."""
    if it.get("basis_page"):
        return []
    parts = re.split(r"(?<=다)[.]\s*", it.get("explanation") or "")
    return [x.strip() for x in parts if len(_toks(x)) >= 4]


def _toks(text: str) -> set[str]:
    from .validate.dedup import _STOP, _stem
    return {_stem(w) for w in re.findall(r"[0-9A-Za-z가-힣]+", text or "") if w not in _STOP and len(w) > 1}


def sentence_similarity(new: dict, old: dict) -> tuple[float, str, str]:
    """두 문항의 문장 단위 최대 유사도와 그 문장 쌍."""
    from .validate.dedup import jaccard
    best = (0.0, "", "")
    olds = sentence_units(old) + (explanation_units(old) if old.get("status") == "prior" else [])
    for a in sentence_units(new):
        ta = _toks(a)
        for b in olds:
            s = jaccard(ta, _toks(b))
            if s > best[0]:
                best = (round(s, 2), a, b)
    return best


SENTENCE_BLOCK = 0.6  # 2026-11-09 실측 보정: 원본 정답 보기를 빈칸만 바꾼 문항 0.8, 통과시킬 변형 0.23~0.27


def eligible(project) -> list[dict]:
    """변형할 수 있는 기출: 원고 쪽이 연결되고 그 쪽이 출제 제외가 아닌 것."""
    pages = project.pages
    return [it for it in project.items(status=["prior"])
            if it.get("page") is not None and it["page"] < len(pages) and not pages[it["page"]].get("excluded")]


def _target(prior: dict, kind: str, level: str, rng: random.Random) -> dict:
    """변형 종류에 맞는 슬롯 조건(유형·난이도·방향·정답 위치)."""
    t0 = prior.get("type") or "mcq"
    d0 = prior.get("difficulty") or "중"
    t, d, pol = t0, d0, "negative"
    if kind == "format":
        t = FORMAT_TO.get(t0, "mcq")
    elif kind == "polarity":
        if t0 == "mcq" and not prior.get("statements"):
            pol = "negative" if _is_positive(prior) else "positive"
        else:
            t = FORMAT_TO.get(t0, "mcq")
    elif kind == "case":
        t, d = "mcq", "상"
    elif kind == "level":
        d = level
    if t == "short" and d == "최상":
        d = "상"
    s = {"type": t, "difficulty": d, "combo": False}
    if t == "mcq":
        s["polarity"] = pol if kind == "polarity" else rng.choice(["negative"] * 4 + ["positive"])
        old = str(prior.get("answer", "")).strip()
        s["answer"] = str(rng.choice([n for n in (1, 2, 3, 4) if str(n) != old] or [1, 2, 3, 4]))
    elif t == "ox":
        s["answer"] = rng.choice(["O", "X"])
    return s


def _is_positive(prior: dict) -> bool:
    stem = prior.get("stem", "")
    return not any(w in stem for w in ("옳지 않은", "틀린", "아닌", "적절하지 않은", "거리가 먼"))


def variant_slots(project, keys: list[str], kinds: list[str], per: int = 1, level: str = "중") -> list[dict]:
    """기출 keys × 변형 종류 kinds × per개 슬롯. 원고 쪽이 없는 기출은 건너뛴다."""
    pages = project.pages
    start = project.next_sid_number()
    out = []
    for key in keys:
        it = project.item(key)
        if not it or it.get("status") != "prior" or it.get("page") is None:
            continue
        g = it["page"]
        for kind in kinds:
            for k in range(per):
                rng = random.Random(zlib.crc32(f"{key}:{kind}:{k}".encode()))
                s = {"sid": f"S{start + len(out):04d}", "page": g, "chasi": pages[g]["chasi"],
                     "label": pages[g]["label"], **_target(it, kind, level, rng)}
                s["variant_of"] = key
                s["variant"] = {"kind": kind, "ko": KINDS[kind]["ko"], "guide": _guide(it, kind, s["type"]),
                                "old": render_prior(it), "n": k + 1}
                out.append(s)
    return out


def _guide(prior: dict, kind: str, new_type: str) -> str:
    """변형 방법 안내. 단답형·진위형에는 '보기'가 없으므로 그 유형에 맞게 바꾼다(2026-11-09 시험: 단답형에 '보기 새로 만들기'를
    쓰니 같은 용어를 다시 물어 C 판정)."""
    g = KINDS[kind]["guide"]
    if kind == "distractor" and new_type == "short":
        return ("원본 기출과 같은 단원·주제를 묻되, 원본 정답 용어(" + str(prior.get("answer", "")) + ")가 아닌 원고의 다른 용어를 "
                "정답으로 묻는다. 원본 해설에 나온 예시·설명 문장을 빈칸 지문으로 쓰지 않는다.")
    if kind == "distractor" and new_type == "ox":
        return "원본 기출과 같은 주제에서, 원본 진술과 다른 원고 내용을 진술로 삼아 새로 묻는다(원본 진술을 부정형으로 바꾸기만 하지 않는다)."
    return g


def estimate(n_slots: int, settings) -> dict:
    """대략적인 호출 수: 묶음(chunk)마다 출제 1 + G4 1 + G5 1, 재출제 여유 30%."""
    size = max(1, getattr(settings, "chunk_size", 8))
    base = 3 * ((n_slots + size - 1) // size)
    return {"slots": n_slots, "calls": round(base * 1.3)}


def start_variant(project, settings, keys: list[str], kinds: list[str], per: int = 1, level: str = "중",
                  background: bool = True) -> int | None:
    from .config import criteria
    from .generate.generator import start_batch
    slots = variant_slots(project, keys, kinds, per, level)
    if not slots:
        return None
    # 변형은 정해진 기출 수만큼만 만든다: 빠른 출제·난이도 보충 출제는 끈다
    opts = {**criteria()["defaults"], **project.meta.get("options", {}), "fast_mode": False, "difficulty_topup": False}
    return start_batch(project, settings, slots, opts, kind="variant", background=background)


def variants_of(project, key: str) -> list[dict]:
    return [it for it in project.items() if it.get("variant_of") == key and it.get("status") != "deleted"]
