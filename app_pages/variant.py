"""기출 변형 출제 (문제변형 시험판 — feature/variant 브랜치 전용, 배포하지 않음).

등록한 기출을 출발점으로, 같은 원고 근거에서 새 문항을 만든다. 만든 문항은 일반 문항처럼 검수·출력한다."""
from collections import Counter

import pandas as pd
import streamlit as st

from exam_gen import ui
from exam_gen import variant as V
from exam_gen.llm import settings as llm_settings

STATUS_KO = {"auto_pass": "자동통과", "warn": "경고", "manual": "수동확인", "approved": "승인", "deleted": "삭제"}

p = ui.require_project(ui.current_project())
ui.header("기출 변형 출제 (시험판)", "auto_fix_high",
          "등록한 기출문제를 출발점으로, 같은 원고 근거에서 새 문항을 만듭니다. 만든 문항은 일반 문항처럼 검수·출력합니다.")
st.warning("**시험 중인 기능입니다(배포하지 않음).** 회사가 직접 만든 기출처럼 **저작권상 쓸 수 있는 기출만** 변형하세요. "
           "외부 시험·교재 기출은 변형해도 원본과 비슷하면 2차적 저작물이 될 수 있습니다.", icon=":material/science:")

with st.expander("어떻게 만드나요?", icon=":material/help:", expanded=False):
    st.markdown(
        "- 근거는 **기출이 아니라 원고**에서 다시 찾습니다. 형식·원고 근거·규칙·AI 독립 풀이·AI 검수·중복 검사를 일반 출제와 똑같이 거칩니다.\n"
        "- 원본 기출과 **발문·보기 문장이 너무 비슷하면 탈락**시키고 다시 만듭니다(기출을 외운 수험생이 그대로 맞히지 않게).\n"
        "- 원본 기출의 정답이 원고와 다르면 원고를 따릅니다.\n"
        "- 만든 문항에는 **원본 기출 번호**가 남아 검수 화면 경고·엑셀 검증 메모에서 확인할 수 있습니다.")

priors = p.items(status=["prior"])
if not priors:
    st.info("등록된 기출이 없습니다. **기출문제 등록**에서 먼저 기출을 올리세요.", icon=":material/info:")
    st.page_link("app_pages/prior.py", label="기출문제 등록으로 가기", icon=":material/history_edu:")
    st.stop()

# ---------- 원고가 없을 때: 기출 해설로 근거 문서 만들기 ----------
from exam_gen import prior_basis as PB  # noqa: E402

_has_basis = any(s.get("filename") == f"{PB.TITLE}.pdf" for s in p.meta.get("sources", []))
with st.expander("원고가 없을 때: 기출 해설로 근거 문서 만들기", icon=":material/description:",
                 expanded=not p.pages and not _has_basis):
    st.markdown("원고 없이 기출문제와 해설만 있으면, **해설을 모아 '근거 문서(PDF)'를 만들어 원고처럼 등록**합니다. "
                "그러면 변형 문항의 근거를 해설에서 찾아 확인하고, 근거PDF에도 해설 위에 출처가 표시됩니다.")
    st.caption("근거 문서에는 기출마다 **해설**과, 주어진 정답에서 **확실히 참인 내용**만 싣습니다(예: '옳지 않은 것' 문제의 "
               "정답이 아닌 보기, 진위형 O 진술). 거짓 문장은 싣지 않습니다. **해설에 적힌 내용 안에서만** 변형할 수 있어서, "
               "형식·방향 바꾸기는 잘 되지만 사례 바꾸기처럼 새 내용이 필요한 변형은 어렵습니다. 해설이 없는 기출은 먼저 "
               "**해설 만들기**로 해설을 만드세요. AI를 쓰지 않습니다.")
    _u = PB.usable(p)
    if _has_basis:
        st.info("이미 근거 문서를 등록했습니다. 해설을 더 만들었으면 원고 등록에서 근거 문서를 지우고 다시 만드세요.",
                icon=":material/info:")
    elif st.button(f"근거 문서 만들어 등록 (기출 {len(_u)}문항)", icon=":material/note_add:", disabled=not _u):
        try:
            _r = PB.register(p)
            st.toast(f"근거 문서를 등록했습니다: 기출 {_r['linked']}문항 연결", icon=":material/check:")
            st.rerun()
        except ValueError as e:
            st.error(str(e))

elig = V.eligible(p)
made = Counter(it.get("variant_of") for it in p.items() if it.get("variant_of") and it.get("status") != "deleted")
if len(elig) < len(priors):
    st.caption(f"기출 {len(priors)}문항 중 **{len(elig)}문항**을 변형할 수 있습니다. 나머지는 원고 쪽이 연결되지 않았거나"
               " 그 쪽이 출제 제외라서 근거를 찾을 수 없습니다(기출문제 등록 → '기출 쪽 다시 연결').")

# ---------- ① 변형할 기출 고르기 ----------
st.subheader("① 변형할 기출 고르기")
rows = [{"변형": False, "기출 번호": it["key"], "유형": V.TYPE_KO.get(it.get("type"), "-"),
         "발문": it.get("stem", "")[:120], "정답": str(it.get("answer", ""))[:30],
         "원고 쪽": p.pages[it["page"]]["label"], "이미 만든 변형": made.get(it["key"], 0),
         "파일": it.get("prior_source", "")} for it in elig]
c1, c2 = st.columns([1, 4])
all_on = c1.toggle("전부 선택", value=False)
if all_on:
    for r in rows:
        r["변형"] = True
df = st.data_editor(pd.DataFrame(rows), hide_index=True, width="stretch", key=f"variant_pick_{all_on}",
                    disabled=[k for k in rows[0] if k != "변형"] if rows else [],
                    column_config={"발문": st.column_config.TextColumn(width="large")})
keys = [r["기출 번호"] for _, r in df.iterrows() if r["변형"]]

# ---------- ② 변형 방법 ----------
st.subheader("② 변형 방법")
kinds = []
for k, info in V.KINDS.items():
    if st.checkbox(f"**{info['ko']}**", value=k in ("format", "distractor"), key=f"vk_{k}"):
        kinds.append(k)
    st.caption(info["desc"])
level = "중"
if "level" in kinds:
    level = st.segmented_control("바꿀 난이도", ["하", "중", "상", "최상"], default="상", key="v_level") or "상"
per = st.number_input("방법마다 기출 1개당 만들 문항 수", 1, 3, 1,
                      help="같은 방법으로 여러 개를 만들면 서로도 문장이 달라야 합니다.")

# ---------- ③ 예상과 시작 ----------
st.subheader("③ 출제 시작")
s = llm_settings.load()
n_slots = len(keys) * len(kinds) * int(per)
est = V.estimate(n_slots, s)
if not keys or not kinds:
    st.info("변형할 기출과 변형 방법을 하나 이상 고르세요.", icon=":material/info:")
else:
    st.markdown(f"기출 **{len(keys)}문항** × 방법 **{len(kinds)}가지** × **{per}개** = 새 문항 **{n_slots}개**"
                f" · 예상 AI 호출 약 **{est['calls']}회**")
    st.caption("걸리는 시간은 아직 실측 전입니다. 처음에는 5~10문항으로 시험해 시간을 확인하세요. "
               "Claude 구독 사용량을 씁니다.")
    ok = st.checkbox("AI 사용량이 드는 것을 확인했고, 저작권상 쓸 수 있는 기출입니다", key="v_ok")
    if st.button(f"변형 출제 시작 ({n_slots}문항)", type="primary", icon=":material/play_arrow:", disabled=not ok):
        b = V.start_variant(p, s, keys, kinds, int(per), level)
        if b is None:
            st.error("만들 수 있는 슬롯이 없습니다(원고 쪽이 연결된 기출인지 확인하세요).")
        else:
            st.session_state["batch"] = b
            st.switch_page("app_pages/progress.py")

# ---------- 결과: 원본과 변형 나란히 ----------
done = [it for it in p.items() if it.get("variant_of") and it.get("status") != "deleted"]
if done:
    st.divider()
    st.subheader(f":material/compare: 만든 변형 {len(done)}문항")
    st.caption("원본 기출과 변형 문항을 나란히 봅니다. 검수·수정·승인은 **검수** 화면에서 합니다.")
    by = {}
    for it in done:
        by.setdefault(it["variant_of"], []).append(it)
    for key, its in by.items():
        src = p.item(key) or {}
        with st.expander(f"{key} — {src.get('stem', '')[:60]}  ·  변형 {len(its)}개", icon=":material/history_edu:"):
            st.markdown(f"**원본 기출** ({V.TYPE_KO.get(src.get('type'), '-')})")
            st.code(V.render_prior(src), language=None, wrap_lines=True)
            for it in its:
                st.markdown(f"**{it['key']}** · {it.get('variant', {}).get('ko', '')} · "
                            f"{V.TYPE_KO.get(it['type'])} · 난이도 {it.get('difficulty')} · "
                            f"{STATUS_KO.get(it['status'], it['status'])}")
                st.code(V.render_prior(it), language=None, wrap_lines=True)
    st.page_link("app_pages/review.py", label="검수로 가기", icon=":material/fact_check:")
