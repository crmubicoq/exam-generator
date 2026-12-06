"""해설 만들기 (문제변형 시험판 — feature/variant 브랜치 전용, 배포하지 않음).

해설이 없는 기출에 해설 초안을 만들고, 사람이 확인한 뒤 적용한다."""
import streamlit as st

from exam_gen import explain as X
from exam_gen import ui
from exam_gen.llm import settings as llm_settings
from exam_gen.variant import render_prior

p = ui.require_project(ui.current_project())
ui.header("해설 만들기 (시험판)", "edit_note",
          "해설이 없는 기출문제에 해설 초안을 만듭니다. 초안은 사람이 확인하고 '적용'을 눌러야 해설이 됩니다.")
st.warning("**시험 중인 기능입니다(배포하지 않음).** 저작권상 쓸 수 있는 기출만 쓰세요.", icon=":material/science:")
with st.expander("어떻게 만드나요?", icon=":material/help:", expanded=True):
    st.markdown(
        "1. **원고에서 먼저 찾습니다.** 기출이 연결된 원고 쪽(앞뒤 1쪽 포함)에서 근거를 찾아 해설을 쓰고, "
        "근거 문장이 원고에 실제로 있는지 프로그램이 다시 확인합니다.\n"
        "2. **웹 검색(선택)**: 원고에서 근거를 못 찾았거나 원고가 없을 때만 씁니다. 공공기관·법령·협회 같은 믿을 만한 출처를 "
        "우선하고, 해설마다 **출처 주소·인용문·날짜**를 남깁니다. 인용문이 그 주소에 실제로 있는지 프로그램이 내려받아 확인합니다.\n"
        "3. **주어진 정답이 근거와 다르면** 해설을 쓰지 않고 **'정답 확인 필요'**로 알려 드립니다(기출 정답 오류·제도 변경 가능성).\n"
        "4. 근거를 찾지 못하면 해설을 지어내지 않고 **'근거 못 찾음'**으로 둡니다.")

missing = X.missing(p)
drafts = [it for it in p.items(status=["prior"]) if it.get("explain_draft")]
st.markdown(f"해설이 없는 기출 **{len(missing)}문항** · 확인을 기다리는 초안 **{len(drafts)}개**")

# ---------- 실행 ----------
job = X.JOBS.get(p.slug)
with st.container(border=True):
    st.markdown("#### :material/play_arrow: 해설 초안 만들기")
    todo = [it for it in missing if not it.get("explain_draft")]
    no_page = sum(1 for it in todo if it.get("page") is None)
    cross_all = st.toggle("원고 해설도 **Codex로 자동 교차 확인**", value=False,
                          help="웹 검색 해설과 정답 제안은 늘 자동으로 교차 확인합니다.")
    st.caption("웹 검색으로 만든 해설과, 정답이 없어 제안한 정답은 **Codex가 자동으로 다시 확인**합니다(문항당 약 30초 추가). "
               "원고 해설까지 확인하려면 위 스위치를 켜세요. Codex 로그인이 필요합니다.")
    web = st.toggle("원고에서 근거를 못 찾으면 **웹 검색**으로 찾기", value=False,
                    help="Claude 구독 방식에서만 됩니다.")
    st.caption("웹 검색을 켜면 문항 내용이 검색어로 외부에 나갑니다. **회사 보안 정책상 괜찮은지** 확인한 뒤 켜세요. "
               "웹 검색은 원고보다 시간이 더 걸립니다(실측 전 — 첫 시험에서 측정)."
               + (f" 원고 쪽이 연결되지 않은 기출 {no_page}문항은 웹 검색을 켜야 해설을 만들 수 있습니다." if no_page else ""))
    n = st.number_input("이번에 만들 문항 수", 1, max(1, len(todo)), min(5, max(1, len(todo))), disabled=not todo,
                        help="처음에는 5문항 정도로 시험해 품질과 시간을 확인하세요.")
    st.caption(f"예상 AI 호출: 문항당 1회(원고) · 웹 검색으로 넘어가면 1회 더 — 최대 약 {int(n) * (2 if web else 1)}회")
    running = job and job["status"] == "running"
    if st.button(f"해설 초안 만들기 ({int(n) if todo else 0}문항)", type="primary", icon=":material/auto_awesome:",
                 disabled=not todo or bool(running)):
        try:
            X.start_job(p, llm_settings.load(), [it["key"] for it in todo[:int(n)]], web, "all" if cross_all else "web")
            st.rerun()
        except ValueError as e:
            st.error(str(e))


@st.fragment(run_every=2)
def _job_view():
    j = X.JOBS.get(p.slug)
    if not j:
        return
    if j["status"] == "running":
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        c1.progress(j["done"] / (j["total"] or 1), text=f"해설 만드는 중… {j['done']}/{j['total']}문항 (다른 화면을 봐도 계속됩니다)")
        if c2.button("중지", icon=":material/stop_circle:", width="stretch", key="explain_stop"):
            j["stop"] = True
    else:
        r = j.get("result") or {}
        if j["status"] == "error":
            st.error(f"오류: {j['error']}")
        else:
            st.success(f"{'완료' if j['status'] == 'done' else '중지'} — 확인됨 {r.get('ok', 0)} · 사람 확인 필요 {r.get('check', 0)}"
                       f" · 정답 확인 필요 {r.get('answer', 0)} · 근거 못 찾음 {r.get('none', 0)}. 아래에서 확인하세요.")
        if st.button("결과 보기", key="explain_refresh"):
            X.JOBS.pop(p.slug, None)
            st.rerun(scope="app")


_job_view()

# ---------- 초안 확인·적용 ----------
st.subheader(":material/fact_check: 초안 확인")
who = st.text_input("확인자 이름", value=st.session_state.get("reviewer", ""), key="explain_who")
if not drafts:
    st.caption("확인할 초안이 없습니다.")
COLOR = {"ok": "green", "check": "orange", "answer": "red", "none": "gray"}
for it in drafts:
    d = it["explain_draft"]
    tag = f":{COLOR[d['status']]}[{X.STATUS_KO[d['status']]}]"
    mode = "웹 검색" if d["mode"] == "web" else "원고"
    with st.expander(f"{it['key']} · {tag} · {mode} — {it.get('stem', '')[:60]}", expanded=d["status"] != "none"):
        st.code(render_prior(it), language=None, wrap_lines=True)
        st.markdown(f"**정답 판정**: {X.CHECK_KO.get(d['answer_check'], d['answer_check'])}"
                    + (f" — 근거가 가리키는 답: **{d['answer_by_source']}**" if d.get("answer_by_source") else ""))
        for pr in d.get("problems", []):
            st.warning(pr, icon=":material/warning:")
        if d.get("note"):
            st.caption(f"AI 메모: {d['note']}")
        for e in d.get("evidence", []):
            lv = {"L2": ":green[원고에서 확인]", "L1": ":orange[부분 일치]"}.get(e.get("level"), ":red[원고에서 못 찾음]")
            st.markdown(f"- p.{e.get('page')} {lv}: “{e['quote']}”")
        for s in d.get("sources", []):
            v = {True: ":green[인용문 확인]", False: ":red[인용문 불일치]", None: ":orange[자동 확인 안 됨 — 직접 열어 보세요]"}[s.get("verified")]
            low = " · :red[믿기 어려운 출처(블로그 등)]" if s.get("low_trust") else ""
            st.markdown(f"- [{s.get('title') or s['url']}]({s['url']}) {s.get('publisher', '')} {s.get('date', '')} · {v}{low}  \n"
                        f"  “{s.get('quote', '')}”")
        cc = d.get("cross_check")
        b1, b2 = st.columns([1, 3], vertical_alignment="center")
        if b1.button("Codex로 교차 확인", key=f"exx_{it['key']}", icon=":material/fact_check:", disabled=not d.get("explanation")):
            with st.spinner("Codex가 정답·해설을 확인하는 중… (약 30초)"):
                try:
                    X.cross_check(p, llm_settings.load(), it["key"])
                    st.rerun()
                except Exception as e:  # noqa: BLE001
                    st.error(f"Codex 확인 실패: {e} — Codex 로그인(Codex_로그인.bat)을 확인하세요")
        b2.caption("다른 AI(Codex)가 정답과 해설을 따로 검수합니다. 웹 검색 해설은 꼭 받아 보세요"
                   "(시험에서 2건 모두 빠진 핵심·과대 서술을 잡아냈습니다).")
        if cc:
            good = cc.get("answer_ok") and cc.get("explanation_ok")
            (st.success if good else st.error)(
                f"Codex 확인: 정답 {'맞음' if cc.get('answer_ok') else '다름 → ' + str(cc.get('your_answer'))} · "
                f"해설 {'문제없음' if cc.get('explanation_ok') else '고칠 점 있음'}", icon=":material/fact_check:")
            for x in cc.get("issues") or []:
                st.markdown(f"- {x}")
            if cc.get("fixed_explanation") and st.button("Codex 수정안을 해설 칸에 넣기", key=f"exf_{it['key']}"):
                st.session_state[f"ex_{it['key']}"] = cc["fixed_explanation"]
                st.rerun()
        ans = None
        if d.get("no_answer"):
            ans = st.text_input("정답(기출에 정답이 없어 근거로 제안한 값 — 고쳐서 적용할 수 있습니다)",
                                value=str(d.get("answer_by_source") or ""), key=f"exn_{it['key']}",
                                help="선다형은 보기 번호(1~4), 진위형은 O/X, 단답형은 용어")
        text = st.text_area("해설(고쳐서 적용할 수 있습니다)", value=d.get("explanation", ""), key=f"ex_{it['key']}", height=110)
        need_ok = d["mode"] == "web" or d["status"] != "ok" or d.get("no_answer")
        conf = st.checkbox("출처·근거를 직접 확인했습니다", key=f"exc_{it['key']}") if need_ok else True
        c1, c2 = st.columns(2)
        if c1.button("해설로 적용", key=f"exa_{it['key']}", type="primary", icon=":material/check:",
                     disabled=not text.strip() or not who.strip() or not conf or (ans is not None and not ans.strip())):
            X.apply(p, it["key"], text, who.strip(), answer=ans)
            st.toast(f"{it['key']} 해설을 적용했습니다.", icon=":material/check:")
            st.rerun()
        if c2.button("초안 버리기", key=f"exd_{it['key']}", icon=":material/delete:"):
            X.discard(p, it["key"])
            st.rerun()
        if not who.strip():
            st.caption("적용하려면 위에 확인자 이름을 넣으세요.")
