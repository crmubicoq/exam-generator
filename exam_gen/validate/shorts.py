"""쇼츠용 출제(옵션, 기본 끔) — 짧은 문항 글자 수 검사.

quiz-shorts-maker(쇼츠 영상 앱)에 그대로 올릴 문항은 30~45초여야 한다. 실측(2026-12-07, 10편):
영상초 ≈ −3.5 + 0.179 × (문제 + 보기 합 + 해설 글자 수) → 40초 ≈ 240자, 30초 ≈ 190자.
글자 수는 공백 포함. 상한은 요청서(HO-261207-shorts-question-option) 권장 초기값 — 시험 결과로 조정한다.
출제 중에는 넘으면 탈락(G3) → 기존 재출제 흐름, 사람이 고칠 때는 경고만.
"""
from __future__ import annotations

TOTAL_MAX = 240  # 문제 + 보기 합 + 해설(≈ 40초)
LIMITS = {
    "mcq": {"stem": 40, "choice": 20, "explanation": 100},
    "ox": {"stem": 60, "explanation": 100},
    "short": {"stem": 70, "answer": 12, "explanation": 90},
}
NAMES = {"stem": "문제", "choice": "보기", "answer": "답", "explanation": "해설"}


def total_chars(item: dict) -> int:
    return len(item.get("stem") or "") + sum(len(c.get("text") or "") for c in item.get("choices") or []) \
        + len(item.get("explanation") or "")


def check(item: dict) -> list[str]:
    """넘친 항목 메시지 목록(없으면 []). 메시지는 재출제 사유로 AI에게 그대로 전달된다."""
    lim = LIMITS.get(item.get("type"))
    if not lim:
        return []
    out = []
    for k in ("stem", "explanation", "answer"):
        if k in lim:
            n = len(str(item.get(k) or ""))
            if n > lim[k]:
                out.append(f"{NAMES[k]} {n}자(상한 {lim[k]}자)")
    if "choice" in lim:
        for i, c in enumerate(item.get("choices") or [], 1):
            n = len(c.get("text") or "")
            if n > lim["choice"]:
                out.append(f"보기{i} {n}자(상한 {lim['choice']}자)")
    if item.get("statements"):
        out.append("조합형(ㄱㄴㄷㄹ) 진술 사용 — 쇼츠용은 조합형 금지")
    tot = total_chars(item)
    if tot > TOTAL_MAX:
        out.append(f"문제+보기+해설 합계 {tot}자(목표 {TOTAL_MAX}자 이하)")
    if not out:
        return []
    return ["G3: 쇼츠용 길이 초과 — " + " · ".join(out) + " — 개념 하나만 짧게 묻고 해설은 핵심 한두 문장으로 줄일 것"]


def apply_options(opts: dict) -> dict:
    """쇼츠용을 켜면 조합형 0 · 난이도 보정 끔(보정은 상·최상 사례형 슬롯을 늘려 길이 상한과 부딪힌다)."""
    if not opts.get("shorts"):
        return opts
    return {**opts, "combo_pct": 0, "difficulty_calibrate": False, "difficulty_topup": False}
