"""해설 만들기(문제변형 시험판, feature/variant 브랜치 전용).

해설이 없는 기출문제에 해설 초안을 만든다. 초안은 사람이 확인하고 '적용'해야 해설이 된다.
1) 원고 우선: 기출이 연결된 원고 쪽(±1)에서 근거를 찾아 쓰고, 근거 문장을 원고에서 다시 찾아 확인한다(G2와 같은 대조).
2) 웹 검색(선택): 원고에서 근거를 못 찾았거나 원고가 없을 때만. 출처(주소·인용문·날짜)를 남기고,
   인용문이 그 주소의 본문에 실제로 있는지 프로그램이 다시 내려받아 확인한다. 웹 해설은 늘 사람 확인 대상이다.
주어진 정답이 근거와 다르면 해설을 쓰지 않고 '정답 확인 필요'로 표시한다.
"""
from __future__ import annotations

import re
import threading
from urllib.parse import urlparse

from .ingest.pdf_text import normalize
from .llm.client import LLMClient
from .llm.prompts import render
from .store import now
from .validate import evidence
from .variant import render_prior

SCHEMA = {
    "type": "object",
    "properties": {
        "answer_check": {"type": "string", "enum": ["supported", "contradicts", "not_found"]},
        "answer_by_source": {"type": "string"},
        "explanation": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "object", "properties": {
            "page": {"type": "string"}, "quote": {"type": "string"}}, "required": ["page", "quote"]}},
        "sources": {"type": "array", "items": {"type": "object", "properties": {
            "url": {"type": "string"}, "title": {"type": "string"}, "publisher": {"type": "string"},
            "date": {"type": "string"}, "quote": {"type": "string"}}, "required": ["url", "quote"]}},
        "note": {"type": "string"},
    },
    "required": ["answer_check", "explanation", "evidence", "sources"],
}
# 근거로 쓰지 않는 출처(블로그·카페·질문 게시판·위키)
LOW_TRUST = ("blog.", "cafe.", "kin.naver", "tistory.com", "namu.wiki", "wikipedia.org", "brunch.co.kr",
             "velog.io", "youtube.com", "instagram.com", "facebook.com", "dcinside.com")
CHECK_KO = {"supported": "정답과 맞음", "contradicts": "정답과 다름", "not_found": "근거 없음"}
STATUS_KO = {"ok": "확인됨", "check": "사람 확인 필요", "answer": "정답 확인 필요", "none": "근거 못 찾음"}


def missing(project) -> list[dict]:
    """해설이 없는 기출."""
    return [it for it in project.items(status=["prior"]) if not str(it.get("explanation") or "").strip()]


def _pages_for(project, g: int) -> list[dict]:
    pages = project.pages
    out = []
    for j in (g - 1, g, g + 1):
        if 0 <= j < len(pages) and pages[j]["src"] == pages[g]["src"] and not pages[j].get("excluded"):
            text = project.page_text(j)
            out.append({"label": pages[j]["label"], "main": j == g, "text": text if j == g else text[:1500]})
    return out


def _check_manuscript(project, ev: list[dict], g: int) -> list[dict]:
    out = []
    for e in ev:
        q = (e.get("quote") or "").strip()
        if not q:
            continue
        hint = evidence.resolve_hint(project.pages, e.get("page"), g)
        m = evidence.locate(project.pages, q, hint)
        out.append({"page": m["label"] if m else e.get("page"), "quote": q,
                    "level": m["level"] if m else None, "g": m["g"] if m else None})
    return out


def low_trust(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower()
    return any(k in host for k in LOW_TRUST)


def fetch_text(url: str, timeout: float = 15.0) -> str:
    """출처 페이지 본문(태그 제거). 실패하면 빈 문자열."""
    import httpx
    try:
        r = httpx.get(url, timeout=timeout, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0 (exam-generator source check)"})
        if r.status_code >= 400:
            return ""
        html = r.text
    except Exception:  # noqa: BLE001
        return ""
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    return re.sub(r"(?s)<[^>]+>", " ", html)


def _check_web(sources: list[dict], fetch=fetch_text) -> list[dict]:
    out = []
    for s in sources:
        url, q = (s.get("url") or "").strip(), (s.get("quote") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        rec = {k: (s.get(k) or "").strip() for k in ("url", "title", "publisher", "date", "quote")}
        rec["low_trust"] = low_trust(url)
        body = normalize(fetch(url)) if q else ""
        nq = normalize(q)
        if not body:
            rec["verified"] = None  # 내려받지 못함(로그인·차단·자바스크립트 화면) — 사람이 직접 열어 확인
        else:
            rec["verified"] = bool(nq) and (nq in body or _coverage(nq, body) >= 0.85)
        out.append(rec)
    return out


def _coverage(nq: str, body: str, n: int = 8) -> float:
    """인용문을 n글자 조각으로 나눠 본문에 있는 조각 비율(띄어쓰기·줄바꿈 차이 흡수)."""
    parts = [nq[i:i + n] for i in range(0, max(1, len(nq) - n + 1), n)]
    return sum(1 for x in parts if x in body) / len(parts) if parts else 0.0


def explain_one(client: LLMClient, settings, project, item: dict, web: bool = False, fetch=fetch_text) -> dict:
    g = item.get("page")
    pages = _pages_for(project, g) if (g is not None and not web) else []
    system = render("explain_system.j2", web=web)
    no_answer = not str(item.get("answer") or "").strip()
    q = render_prior(item) + ("(없음 — 근거로 정답을 찾을 것)" if no_answer else "")
    user = render("explain_user.j2", question=q, pages=pages)
    res = client.structured(system, user, SCHEMA, model=settings.model_generate, task="explain",
                            context={"project": project, "page": g, "item": item, "web": web})
    draft = {"mode": "web" if web else "manuscript", "at": now(),
             "answer_check": res.get("answer_check", "not_found"), "answer_by_source": res.get("answer_by_source", ""),
             "explanation": (res.get("explanation") or "").strip(), "note": res.get("note", ""),
             "evidence": [], "sources": [], "problems": [], "no_answer": no_answer}
    if no_answer and draft["answer_check"] == "contradicts":
        draft["answer_check"] = "supported"  # 비교할 정답이 없으므로 '다름'이 아니라 '제안'
    if no_answer and draft["answer_check"] == "supported" and not str(draft["answer_by_source"]).strip():
        draft["answer_check"] = "not_found"
        draft["problems"].append("정답을 제안하지 못했습니다")
    if draft["answer_check"] == "contradicts":
        draft["status"] = "answer"
        draft["problems"].append(f"근거가 가리키는 답이 주어진 정답과 다릅니다: {draft['answer_by_source'] or '(미기재)'}"
                                 " — 기출 정답이 틀렸거나 제도가 바뀌었을 수 있습니다")
        draft["explanation"] = ""
    elif draft["answer_check"] != "supported" or not draft["explanation"]:
        draft["status"] = "none"
        draft["explanation"] = ""
    if web:
        draft["sources"] = _check_web(res.get("sources") or [], fetch)
        good = [s for s in draft["sources"] if s["verified"] and not s["low_trust"]]
        if "status" not in draft:
            draft["status"] = "ok" if good else "check"
            if not draft["sources"]:
                draft["status"], draft["explanation"] = "none", ""
                draft["problems"].append("출처를 남기지 않아 해설을 쓰지 않았습니다")
            elif not good:
                draft["problems"].append("출처 인용문을 프로그램이 확인하지 못했습니다(내려받기 실패·문장 불일치·블로그 등) — 출처를 직접 열어 확인하세요")
        draft["problems"].append("웹 검색 해설입니다 — 원고 근거가 아니므로 출처를 직접 확인하고 적용하세요")
    else:
        draft["evidence"] = _check_manuscript(project, res.get("evidence") or [], g)
        matched = [e for e in draft["evidence"] if e["level"]]
        if "status" not in draft:
            if matched:
                draft["status"] = "ok"
            else:
                draft["status"], draft["explanation"] = "none", ""
                draft["problems"].append("근거 문장을 원고에서 찾지 못해 해설을 쓰지 않았습니다")
    if no_answer and draft.get("status") == "ok":
        draft["status"] = "check"
    if no_answer and draft["answer_check"] == "supported":
        draft["problems"].insert(0, f"기출에 정답이 없어 근거로 정답을 제안했습니다: {draft['answer_by_source']} — 정답과 해설을 함께 확인하세요")
    return draft


def run(project, settings, keys: list[str], web_fallback: bool = False, progress=None, should_stop=None,
        fetch=fetch_text, cross: str = "web") -> dict:
    """keys마다: 원고 쪽이 있으면 원고로 → (선택) 확인되지 않으면 웹 검색. 초안은 item['explain_draft']에 저장.
    cross: 'web'(기본 — 웹 검색 해설·정답 제안은 Codex로 자동 교차 확인) / 'all' / 'none'.
    2026-11-09 시험에서 웹 해설 2건 모두 Codex가 핵심 누락을 잡아내 기본 흐름으로 넣었다."""
    if web_fallback and settings.provider_for("generate") not in ("claude_agent_sdk", "mock"):
        raise ValueError("웹 검색 해설은 'Claude 구독' 방식에서만 쓸 수 있습니다(AI 설정에서 출제 공급자를 확인하세요)")
    client = LLMClient(settings)
    n = {"ok": 0, "check": 0, "answer": 0, "none": 0, "stopped": False}
    for i, key in enumerate(keys):
        if should_stop and should_stop():
            n["stopped"] = True
            break
        it = project.item(key)
        if not it:
            continue
        draft = None
        if it.get("page") is not None:
            draft = explain_one(client, settings, project, it, web=False, fetch=fetch)
        if web_fallback and (draft is None or draft["status"] == "none"):
            first = draft
            draft = explain_one(client, settings, project, it, web=True, fetch=fetch)
            if first:
                draft["manuscript_try"] = {"status": first["status"], "problems": first["problems"]}
        if draft is None:
            draft = {"mode": "manuscript", "at": now(), "status": "none", "explanation": "", "evidence": [],
                     "sources": [], "answer_check": "not_found", "answer_by_source": "", "note": "",
                     "problems": ["원고 쪽이 연결되지 않았습니다(원고 등록·기출 쪽 다시 연결, 또는 웹 검색 사용)"]}
        it["explain_draft"] = draft
        project.save_item(it, "explain_draft", {"mode": draft["mode"], "status": draft["status"]})
        if draft.get("explanation") and (cross == "all" or (cross == "web" and (draft["mode"] == "web" or draft.get("no_answer")))):
            _auto_cross(project, settings, key)
            draft = project.item(key)["explain_draft"]
        n[draft["status"]] += 1
        if progress:
            progress(i + 1, len(keys))
    project.log("explain_run", {k: v for k, v in n.items()})
    return n


def _auto_cross(project, settings, key: str):
    """자동 교차 확인. 정답이 다르다고 하면 '정답 확인 필요', 해설에 고칠 점이 있으면 '사람 확인 필요'로 내린다.
    Codex를 쓸 수 없으면(로그인·설치) 초안은 그대로 두고 문제 목록에 남긴다."""
    provider = "mock" if settings.provider_for("generate") == "mock" else "codex_cli"
    it = project.item(key)
    d = it["explain_draft"]
    try:
        cc = cross_check(project, settings, key, provider=provider)
    except Exception as e:  # noqa: BLE001
        d["problems"].append(f"Codex 자동 교차 확인 실패: {str(e)[:150]} — 화면에서 [Codex로 교차 확인]을 다시 누르세요")
        it["explain_draft"] = d
        project.save_item(it, "explain_cross_fail", {})
        return
    it = project.item(key)
    d = it["explain_draft"]
    if not cc.get("answer_ok"):
        d["status"] = "answer"
        d["problems"].insert(0, f"Codex 교차 확인: 정답이 다르다고 판정 → {cc.get('your_answer')} — 정답을 직접 확인하세요")
    elif not cc.get("explanation_ok"):
        if d["status"] == "ok":
            d["status"] = "check"
        d["problems"].insert(0, "Codex 교차 확인: 해설에 고칠 점이 있습니다 — 아래 지적과 수정안을 보세요")
    it["explain_draft"] = d
    project.save_item(it, "explain_cross_auto", {"answer_ok": cc.get("answer_ok"), "explanation_ok": cc.get("explanation_ok")})


def apply(project, key: str, text: str | None = None, who: str = "", answer: str | None = None) -> dict:
    """초안(또는 사람이 고친 text)을 해설로 적용한다. 정답이 없던 기출은 제안(또는 사람이 고친) 정답도 함께 넣는다.
    근거·출처 기록은 explain_src에 남긴다."""
    it = project.item(key)
    d = it.get("explain_draft") or {}
    body = (text if text is not None else d.get("explanation", "")).strip()
    if not body:
        raise ValueError("해설 내용이 비어 있습니다")
    if d.get("no_answer") and not str(it.get("answer") or "").strip():
        ans = (answer if answer is not None else str(d.get("answer_by_source") or "")).strip()
        if not ans:
            raise ValueError("정답이 비어 있습니다")
        it["answer"] = ans.upper() if it.get("type") == "ox" else ans
        it["answer_src"] = {"mode": d.get("mode"), "proposed": d.get("answer_by_source"), "by": who, "at": now()}
    it["explanation"] = body
    it["explain_src"] = {"mode": d.get("mode"), "evidence": d.get("evidence", []), "sources": d.get("sources", []),
                         "edited": text is not None and text.strip() != d.get("explanation", "").strip(),
                         "by": who, "at": now(), "draft_at": d.get("at")}
    it.pop("explain_draft", None)
    project.save_item(it, "explain_apply", {"by": who, "mode": d.get("mode")})
    return it


def discard(project, key: str):
    it = project.item(key)
    it.pop("explain_draft", None)
    project.save_item(it, "explain_discard", {})


# ---------- 뒤에서 실행(화면을 옮겨도 계속, 중지 가능) ----------
JOBS: dict[str, dict] = {}


def start_job(project, settings, keys: list[str], web_fallback: bool, cross: str = "web") -> dict:
    job = JOBS.get(project.slug)
    if job and job["status"] == "running":
        return job
    job = {"status": "running", "done": 0, "total": len(keys), "stop": False, "error": "", "result": {}}
    JOBS[project.slug] = job

    def go():
        try:
            r = run(project, settings, keys, web_fallback, progress=lambda i, t: job.update(done=i),
                    should_stop=lambda: job["stop"], cross=cross)
            job.update(result=r, status="stopped" if r["stopped"] else "done")
        except Exception as e:  # noqa: BLE001
            job.update(status="error", error=str(e)[:300])
    threading.Thread(target=go, daemon=True, name=f"explain_{project.slug}").start()
    return job


# ---------- Codex 교차 확인(다른 AI가 독립적으로 정답·해설 검수) ----------
CHECK_SCHEMA = {"type": "object", "properties": {
    "answer_ok": {"type": "boolean"}, "your_answer": {"type": "string"}, "explanation_ok": {"type": "boolean"},
    "issues": {"type": "array", "items": {"type": "string"}}, "fixed_explanation": {"type": "string"}},
    "required": ["answer_ok", "your_answer", "explanation_ok", "issues", "fixed_explanation"]}
CHECK_SYSTEM = ("너는 평가문항 검수 전문가다. 다른 AI가 만든 기출문제의 정답과 해설을 독립적으로 검수한다. "
                "정답이 맞는지, 해설에 사실 오류·부정확한 수치·조문 오인용·빠진 핵심이 없는지 엄격히 본다. "
                "확실하지 않으면 issues에 '불확실'로 적는다. 해설에 문제가 있으면 fixed_explanation에 '~이다'체로 고친 해설을 쓰고, "
                "문제가 없으면 빈 문자열로 둔다.")


def cross_check(project, settings, key: str, provider: str = "codex_cli") -> dict:
    """초안을 다른 AI(기본 Codex)로 교차 확인한다(2026-11-09 시험: 웹 해설 2건 모두 핵심 누락·과대 서술을 잡아냄)."""
    it = project.item(key)
    d = it.get("explain_draft") or {}
    if not d.get("explanation"):
        raise ValueError("확인할 해설 초안이 없습니다")
    ans = str(it.get("answer") or "").strip() or str(d.get("answer_by_source") or "")
    user = (render_prior(it) + ("(없음)" if not str(it.get("answer") or "").strip() else "")
            + f"\n\n# 다른 AI가 제안한 정답: {ans}\n# 다른 AI의 해설\n{d['explanation']}\n"
            + ("# 다른 AI가 남긴 근거\n" + "\n".join(f"- {s.get('publisher', '')} {s.get('date', '')}: {s.get('quote', '')}"
                                                for s in d.get("sources", []))
               + "\n".join(f"- 원고 p.{e.get('page')}: {e.get('quote', '')}" for e in d.get("evidence", []))))
    client = LLMClient(settings)
    r = client.structured(CHECK_SYSTEM, user, CHECK_SCHEMA, model="", task="explain_check",
                          context={"item": it, "draft": d}, provider=provider)
    d["cross_check"] = {**{k: r.get(k) for k in CHECK_SCHEMA["properties"]}, "provider": provider, "at": now()}
    it["explain_draft"] = d
    project.save_item(it, "explain_cross_check", {"answer_ok": r.get("answer_ok"), "explanation_ok": r.get("explanation_ok")})
    return d["cross_check"]
