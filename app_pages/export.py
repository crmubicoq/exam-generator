"""5. 출력 — 양식 엑셀, 근거PDF(문항별 추출본·원고 전체 표시본)."""
from collections import Counter
from datetime import datetime

import streamlit as st

from exam_gen import review_ops, ui
from exam_gen import select_final
from exam_gen.output import evidence_pdf, exam_paper, excel, export_log, numbering, shorts_excel

p = ui.require_project(ui.current_project())
ui.header("출력", "download", "① 출력할 문항을 고르고(출력 대상) ② 필요한 파일을 만들어 내려받습니다. 만든 파일은 출력 이력에 남습니다.")
items = p.items()
c = Counter(it["status"] for it in items)
# 결과 파일은 프로젝트별로 기억한다(다른 프로젝트로 바꿨을 때 이전 파일이 보이지 않게)
res = st.session_state.setdefault("export_results", {}).setdefault(str(p.dir), {})


@st.dialog("검수하지 않은 문항이 있습니다")
def _pending_dialog(pc: dict):
    total = sum(pc.values())
    st.markdown(f"아직 승인·삭제하지 않은 문항이 **{total}개** 있습니다 — "
                f"수동확인 {pc['manual']} · 경고 {pc['warn']} · 자동통과 {pc['auto_pass']}")
    st.caption("납품용 출력(출력 대상 **'승인한 문항만'**)에는 이 문항들이 빠집니다. 검수를 마친 뒤 출력하는 것을 권합니다.")
    c1, c2 = st.columns(2)
    if c1.button("검수로 이동", type="primary", icon=":material/fact_check:", width="stretch"):
        st.switch_page("app_pages/review.py")
    if c2.button("그대로 출력 화면 보기", width="stretch"):
        st.rerun()


# 담당자 피드백 2026-11-06: 검수가 남아 있으면 출력 화면에 들어올 때 알린다(프로젝트마다 세션당 한 번)
_pc = review_ops.pending_counts(items)
_seen = st.session_state.setdefault("export_pending_seen", set())
if sum(_pc.values()) and str(p.dir) not in _seen:
    _seen.add(str(p.dir))
    _pending_dialog(_pc)

# AI 검증을 미룬 문항(수정 후 재검증 생략 승인 · 빠른 출제)은 납품 전에 나중 검증하도록 늘 보이게 알린다
_skipped = review_ops.skipped_items(p)
if _skipped:
    _ovr = sum(1 for it in _skipped if (it.get("validation") or {}).get("human_override"))
    _parts = ([f"수정 후 AI 재검증 생략으로 승인 {_ovr}문항"] if _ovr else []) + \
             ([f"빠른 출제 {len(_skipped) - _ovr}문항"] if len(_skipped) - _ovr else [])
    with st.container(border=True):
        c1, c2 = st.columns([4, 1], vertical_alignment="center")
        c1.markdown(f":orange[:material/schedule:] **아직 AI 검증 전인 문항이 {len(_skipped)}개 있습니다** — " + " · ".join(_parts))
        c1.caption("급할 때 먼저 처리한 문항입니다. 시간이 되면 품질 리포트의 **'생략한 AI 검증 실행'**으로 검증하세요"
                   "(뒤에서 실행되며, 통과하면 승인이 유지됩니다). 납품 전에 검증하는 것을 권합니다.")
        if c2.button("품질 리포트로", icon=":material/verified:", width="stretch"):
            st.switch_page("app_pages/quality.py")

# ---------- 최종 문항 자동 선정 ----------
with st.expander("최종 문항 자동 선정 — 여유분까지 출제한 문항에서 목표 수만큼 고르기", icon=":material/checklist:",
                 expanded=False):
    st.caption("목표 난이도·유형·차시 분포에 맞춰 고릅니다. 같은 원리 묶음에서는 1문항만, 정답 단서·이의 제기·AI 검증 생략 문항은 "
               "뒤로 미룹니다(수동확인·삭제는 제외). AI를 쓰지 않습니다. 고른 결과는 아래 출력 대상 **'최종 선정 문항만'**으로 내보냅니다.")
    _opts = p.meta.get("options", {})
    c1, c2 = st.columns([1, 2], vertical_alignment="bottom")
    n_target = c1.number_input("목표 문항 수", 1, 5000, int(_opts.get("total", 300)))
    if c2.button("자동 선정", icon=":material/auto_awesome:"):
        st.session_state["final_select"] = select_final.select(p, int(n_target))
        st.rerun()
    rep = st.session_state.get("final_select")
    n_sel = sum(1 for it in items if it.get("selected") and it["status"] not in ("deleted",))
    if n_sel:
        st.markdown(f"현재 선정 **{n_sel}문항**")
    if rep:
        st.write(f"목표 {rep['target']} · 선정 {rep['selected']} (후보 {rep['candidates']}, 원리 반복으로 뒤로 미룬 문항 {rep['repeat_spare']})")
        st.caption("유형 " + " · ".join(f"{k} {v[0]}/{v[1]}" for k, v in rep["type"].items())
                   + "  |  난이도 " + " · ".join(f"{k} {v[0]}/{v[1]}" for k, v in rep["difficulty"].items())
                   + "  |  차시 " + " · ".join(f"{k}차시 {v[0]}/{v[1]}" for k, v in rep["chasi"].items()) + "  (선정/목표)")
        if rep["lacking"]:
            st.warning(f"후보가 모자라 {rep['lacking']}문항이 부족합니다. 추가 출제가 필요합니다.", icon=":material/warning:")
        if rep["short_difficulty"]:
            st.warning("목표보다 모자란 난이도: " + " · ".join(f"{k} {v}문항" for k, v in rep["short_difficulty"].items()),
                       icon=":material/trending_down:")

# ---------- 출력 설정 ----------
with st.container(border=True):
    m = st.columns(6)
    for col, (label, key) in zip(m, [("승인", "approved"), ("자동통과", "auto_pass"), ("경고", "warn"),
                                     ("수동확인", "manual"), ("보류", "hold"), ("삭제", "deleted")]):
        col.metric(label, c.get(key, 0))
    s1, s2 = st.columns([3, 2])
    # 출력 대상에 따라 범위별 문항 수가 달라지므로 먼저 그린다(화면 배치는 오른쪽)
    with s2:
        scope = st.radio("출력 대상", list(numbering.SCOPES), format_func=numbering.SCOPES.get, key="export_scope")
        st.caption("**전체(검수 없이)**: 삭제한 문항만 빼고 모두 출력합니다. 자동 검증에서 탈락한 문항은 엑셀에 **연한 빨강 행**으로, "
                   "근거PDF에는 '자동 검증 탈락'으로 표시됩니다.  \n"
                   "**자동 검증 통과**: 탈락 문항을 뺍니다(엑셀 첫 줄에 '초안' 표시).  \n"
                   "**승인한 문항만**: 검수 화면에서 사람이 승인한 문항만 — 최종 납품용입니다.")
    batches = p.batches()
    KIND = {"initial": "최초 출제", "additional": "추가 출제", "repair": "페이지 재출제"}

    def _scope_label(b):
        n = len(numbering.select(items, batch=b, scope=scope))
        if b is None:
            return f"전체 (모든 출제 회차) · {n}문항"
        info = batches[b - 1]
        day = (info.get("created") or "")[5:10].replace("-", "/")
        return f"{b}회차 · {KIND.get(info['kind'], info['kind'])} · {day} · {n}문항"

    with s1:
        inc_hold = st.toggle(f"보류 문항 포함 ({c.get('hold', 0)}문항)", value=True, disabled=not c.get("hold"),
                             help="검수 화면에서 '보류'로 둔 문항입니다. 포함하면 엑셀에 연한 보라 행으로 표시됩니다.")
        if not inc_hold:
            items = [it for it in items if it.get("status") != "hold"]
        batch = st.selectbox("출력 범위", [None] + [b["batch"] for b in batches], format_func=_scope_label)
        st.caption("**회차**는 '출제 시작'을 한 번 누른 단위입니다(처음 출제 = 1회차, 이후 추가 출제마다 2, 3 …). "
                   "보통은 **전체**를 고르고, 추가 출제분만 따로 납품할 때 해당 회차를 고릅니다.")
        # 문항 순서(담당부서 2차 피드백 #3): 엑셀·근거PDF·시험지가 같은 번호를 쓰도록 프로젝트 옵션에 저장한다
        _opts = p.meta.get("options", {})
        _cur = _opts.get("order_by", "key")
        order_by = st.radio("문항 순서", list(numbering.ORDERS), index=list(numbering.ORDERS).index(_cur),
                            format_func=numbering.ORDERS.get, horizontal=True, key="export_order")
        if order_by != _cur:
            p.update_meta(options={**_opts, "order_by": order_by})
        st.caption("문항번호(D열)도 이 순서로 매깁니다. **문항ID 순**은 검수 화면의 문항ID(R열) 순서 그대로라 추가 출제분이 뒤에 모입니다. "
                   "**양식 순**은 차시 → 유형(선다형·진위형·단답형) → 원고 쪽 순서입니다.")

sel = numbering.select(items, batch=batch, scope=scope)
if not sel:
    st.warning("출력할 문항이 없습니다. " + ("검수 화면에서 승인하거나 출력 대상을 바꾸세요." if scope == "approved" else ""))
    st.stop()
n_manual = sum(1 for it in sel if it.get("status") == "manual")
st.markdown(f"**출력 대상 {len(sel)}문항**" + (f" · 자동 검증 탈락 {n_manual}문항 포함" if n_manual else ""))
stamp = datetime.now().strftime("%Y%m%d_%H%M")
base = p.dir / "exports"
tag = {"all": "검수전_", "passed": "초안_", "approved": "", "selected": "최종선정_"}.get(scope, "") + (f"{batch}회차_" if batch else "")


def _name(path: str) -> str:
    return path.replace("\\", "/").split("/")[-1]


def _show_pdfs(key: str):
    for r in res.get(key, []):
        name = _name(r["path"])
        st.download_button(f"{name} ({r['items']}문항 · {r['pages']}쪽)", open(r["path"], "rb").read(),
                           file_name=name, icon=":material/download:", width="stretch", key=f"dl_{name}")
        if r["no_highlight"]:
            st.error(f"하이라이트가 없는 문항이 있습니다: {', '.join(r['no_highlight'])} — 근거를 확인해 주세요.")
        else:
            st.success("모든 문항의 근거 표시가 완료되었습니다.", icon=":material/check_circle:")


# ---------- 출력물 3종 ----------
# 카드 높이가 설명 길이에 따라 달라도 버튼 줄은 카드 아래쪽에 맞춘다
st.markdown("<style>[data-testid=stLayoutWrapper]:has(> [class*='st-key-export_act_']){margin-top:auto !important}</style>",
            unsafe_allow_html=True)
k1, k2, k3 = st.columns(3)
with k1.container(border=True, height="stretch"):
    st.markdown("##### :material/table_view: 평가문항 엑셀")
    st.caption("제출 양식 그대로 4행부터 채웁니다.\n\n"
               "- **최종 시트**: 위에서 고른 출력 대상, 번호 순서대로\n"
               "- **검수용(수정표시)** 숨김 시트: 삭제 = 회색 줄, 수정 = 노란 칸·빨간 글씨\n"
               "- **검증리포트** 시트: 난이도·유형·정답 위치 분포, 페이지 커버리지")
    act = st.container(key="export_act_xlsx")
    if act.button("엑셀 만들기", type="primary", icon=":material/play_arrow:", width="stretch"):
        with st.spinner("엑셀 작성 중…"):
            r = excel.write(p, items, base / f"{tag}평가문항_{stamp}.xlsx", batch=batch, scope=scope)
        res["xlsx"] = r
    if res.get("xlsx"):
        path = res["xlsx"]["path"]
        act.download_button(f"{_name(path)} ({res['xlsx']['count']}문항)", open(path, "rb").read(), file_name=_name(path),
                           icon=":material/download:", width="stretch")

with k2.container(border=True, height="stretch"):
    st.markdown("##### :material/description: 문항별 근거PDF")
    st.caption("**문항 하나씩 근거를 검토할 때** 씁니다.\n\n"
               "- 문항마다 안내 페이지(발문·보기·정답·해설) 뒤에 근거 원고 페이지를 붙입니다.\n"
               "- 같은 원고 페이지가 여러 문항에서 반복되므로 쪽수가 많습니다.\n"
               "- 기존 '근거PDF 추출본'과 같은 형식입니다.")
    act = st.container(key="export_act_extract")
    split = act.toggle("차시별 파일로 나누기", value=False, help="300문항 규모에서는 파일이 커지므로 차시별로 나눕니다.")
    if act.button("추출본 만들기", type="primary", icon=":material/play_arrow:", width="stretch"):
        outs = []
        with st.spinner("근거PDF 작성 중…"):
            for ch in (sorted({it.get("chasi") for it in sel}) if split else [None]):
                name = f"{tag}근거PDF_추출본{'_' + str(ch) + '차시' if ch else ''}_{stamp}.pdf"
                outs.append(evidence_pdf.build(p, items, base / name, mode="extract", batch=batch, chasi=ch, scope=scope))
        res["extract"] = outs
    with act:
        _show_pdfs("extract")

with k3.container(border=True, height="stretch"):
    st.markdown("##### :material/menu_book: 원고 전체 근거PDF")
    st.caption("**원고 전체에 고르게 출제됐는지 한눈에 볼 때** 씁니다.\n\n"
               "- 원고의 각 페이지를 한 번씩만 넣고, 그 페이지에서 나온 모든 문항의 라벨을 함께 표시합니다.\n"
               "- 라벨이 없는 페이지는 출제되지 않은 페이지입니다.\n"
               "- 문항 수와 상관없이 쪽수가 원고 분량 정도로 유지됩니다.")
    act = st.container(key="export_act_overview")
    if act.button("전체 표시본 만들기", type="primary", icon=":material/play_arrow:", width="stretch"):
        with st.spinner("근거PDF 작성 중…"):
            res["overview"] = [evidence_pdf.build(p, items, base / f"{tag}근거PDF_원고전체_{stamp}.pdf",
                                                  mode="overview", batch=batch, scope=scope)]
    with act:
        _show_pdfs("overview")

# ---------- 쇼츠 양식 엑셀 (문제변형 시험판, HO-261207) ----------
with st.container(border=True):
    st.markdown("##### :material/smart_display: 쇼츠 양식 엑셀 (시험 기능)")
    st.caption("쇼츠 영상 프로그램(quiz-shorts-maker)에 그대로 올리는 엑셀입니다. 열: 유형 · 과목 · 번호 · 문제 · 보기1~4 · 정답 · "
               "해설 · 정답출처 · 근거 · 문항ID. 기본은 **승인한 문항만** 내보내며, 조합형(ㄱㄴㄷㄹ)은 빠집니다. 쇼츠 길이 상한을 넘는 "
               "문항은 노란 행으로 표시합니다(출제 옵션의 '쇼츠용으로 출제'를 켜고 낸 문항을 권합니다).")
    c1, c2, c3 = st.columns([1, 1, 1.2], vertical_alignment="bottom")
    sh_subject = c1.text_input("과목(영상 태그줄에 표시 — 짧게)", value=p.meta.get("subject_tag") or "", max_chars=12,
                               placeholder="예: AI 용어")
    sh_approved = c2.toggle("승인한 문항만", value=True, help="끄면 위 '출력 대상'을 따릅니다.")
    if c3.button("쇼츠 엑셀 만들기", type="primary", icon=":material/play_arrow:", width="stretch",
                 disabled=not sh_subject.strip()):
        sh_scope = "approved" if sh_approved else scope
        sh_tag = {"all": "검수전_", "passed": "초안_", "selected": "최종선정_"}.get(sh_scope, "") + (f"{batch}회차_" if batch else "")
        if not [it for it in numbering.select(items, batch=batch, scope=sh_scope) if not it.get("statements")]:
            res.pop("shorts", None)
            st.warning("내보낼 문항이 없습니다. " + ("검수 화면에서 승인하거나 '승인한 문항만'을 끄세요." if sh_approved
                                                  else "위 '출력 대상'·'출력 범위'를 바꾸세요."), icon=":material/warning:")
        else:
            with st.spinner("쇼츠 엑셀 작성 중…"):
                res["shorts"] = shorts_excel.write(p, items, base / f"{sh_tag}쇼츠_{stamp}.xlsx", subject=sh_subject.strip(),
                                                   scope=sh_scope, batch=batch)
    if res.get("shorts"):
        r = res["shorts"]
        st.download_button(f"{_name(r['path'])} ({r['count']}문항)", open(r["path"], "rb").read(),
                           file_name=_name(r["path"]), icon=":material/download:", key="dl_shorts")
        if r["over"]:
            st.warning(f"쇼츠 길이 상한을 넘는 문항 {len(r['over'])}개: {', '.join(r['over'])} — 영상이 45초를 넘을 수 있습니다.",
                       icon=":material/warning:")
        if r["skipped_combo"]:
            st.caption(f"조합형 {r['skipped_combo']}문항은 쇼츠 양식에 없어 뺐습니다.")

# ---------- 시험지 PDF ----------
with st.container(border=True):
    st.markdown("##### :material/quiz: 시험지 PDF (검토·회의용)")
    st.caption("문항번호·발문·보기를 시험지처럼 싣습니다. 위에서 고른 출력 대상·범위를 따릅니다.")
    c1, c2, c3 = st.columns([1, 1, 1.2], vertical_alignment="bottom")
    with_ans = c1.toggle("정답·해설 포함", value=True)
    by_ch = c2.toggle("차시별 구분", value=True)
    if c3.button("시험지 만들기", type="primary", icon=":material/play_arrow:", width="stretch"):
        with st.spinner("시험지 작성 중…"):
            res["paper"] = exam_paper.build(p, items, base / f"{tag}시험지{'_정답포함' if with_ans else ''}_{stamp}.pdf",
                                            scope=scope, batch=batch, with_answer=with_ans, by_chasi=by_ch)
    if res.get("paper"):
        r = res["paper"]
        st.download_button(f"{_name(r['path'])} ({r['items']}문항 · {r['pages']}쪽)", open(r["path"], "rb").read(),
                           file_name=_name(r["path"]), icon=":material/download:", key="dl_paper")

# ---------- 출력 이력 ----------
hist = export_log.history(p)
with st.expander(f"출력 이력 ({len(hist)}회) — 언제 어떤 파일을 몇 문항으로 만들었는지", icon=":material/history:"):
    st.caption("출력할 때마다 문항번호 ↔ 문항키 ↔ 그때의 문항 내용이 기록됩니다. 서비스에 올린 파일의 몇 번 문항에 "
               "이의신청이 오면 **이의신청 조회** 화면에서 이 기록으로 바로 찾습니다.")
    if not hist:
        st.caption("아직 출력 기록이 없습니다.")
    for e in hist[:30]:
        c1, c2 = st.columns([4, 1.2], vertical_alignment="center")
        c1.markdown(f"{e['at'][:16].replace('T', ' ')} · **{export_log.KIND_KO.get(e['kind'], e['kind'])}** · "
                    f"{numbering.SCOPES.get(e['scope'], e['scope'])} · {e['n']}문항 · `{e['file']}`")
        path = e.get("path")
        try:
            data = open(path, "rb").read() if path else None
        except OSError:
            data = None
        if data:
            c2.download_button("다시 받기", data, file_name=e["file"], key=f"hist_dl_{e['id']}",
                               icon=":material/download:", width="stretch")
        else:
            c2.caption("파일 없음")

st.caption(f"만든 파일은 프로젝트 폴더의 exports 에도 저장됩니다: {base}")
