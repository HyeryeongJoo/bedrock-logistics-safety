import traceback
from datetime import datetime, timezone, timedelta

import streamlit as st

from bedrock_client import bedrock_client
from models import (
    Decision,
    Evidence,
    OperationalCompliance,
    SafetyResult,
    SafetyViolation,
    Severity,
)
from storage import storage

st.set_page_config(page_title="물류 터미널 안전 컴플라이언스", layout="wide")
st.title("물류 터미널 안전 컴플라이언스 검사")
st.caption("Powered by Amazon Bedrock + TwelveLabs Pegasus 1.2")

# --- Sidebar: Severity & Decision 기준 ---
with st.sidebar:
    st.header("판정 기준")

    st.subheader("심각도 (Severity)")
    st.markdown("""
| 등급 | 의미 |
|---|---|
| **NONE** | 문제 없음 — 완벽히 규정 준수 |
| **LOW** | 경미한 문제 (예: 작은 쓰레기) |
| **MEDIUM** | 주의 필요 (예: 통로 쓰레기, PPE 1개 미착용) |
| **HIGH** | 즉시 조치 필요 (예: 택배 던지기, 비상구 차단) |
""")

    st.subheader("최종 판정 (Decision)")
    st.markdown("""
| 판정 | 조건 |
|---|---|
| :white_check_mark: **PASS** | 모든 카테고리 NONE |
| :warning: **WARNING** | LOW 또는 MEDIUM 존재 |
| :no_entry_sign: **VIOLATION** | HIGH 존재 |
""")

    st.subheader("운영 규정 준수 점수")
    st.markdown("""
기본 **100점**에서 위반 심각도별 감점:

| 심각도 | 감점 |
|---|---|
| **NONE** | 0점 |
| **LOW** | -5점 |
| **MEDIUM** | -15점 |
| **HIGH** | -30점 |

| 점수 구간 | 판정 |
|---|---|
| 90~100 | PASS (통과) |
| 40~89 | WARNING (주의) |
| 0~39 | VIOLATION (위반) |

60점 이상 **COMPLIANT**, 미만 **NON-COMPLIANT**
""")

    st.subheader("검사 카테고리 (5개)")
    st.markdown("""
1. **거친 취급 / 던지기**
2. **안전장비 미착용** (헬멧, 조끼, 안전화, 장갑)
3. **컨베이어 / 장비 오용**
4. **패키지 파손 / 유출**
5. **통로 차단 / 화재 위험**
""")

SEVERITY_COLORS = {"NONE": "green", "LOW": "blue", "MEDIUM": "orange", "HIGH": "red"}
SEVERITY_KR = {"NONE": "없음", "LOW": "낮음", "MEDIUM": "보통", "HIGH": "높음"}
DECISION_ICONS = {
    "PASS": ":white_check_mark:",
    "WARNING": ":warning:",
    "VIOLATION": ":no_entry_sign:",
}
DECISION_KR = {"PASS": "통과", "WARNING": "주의", "VIOLATION": "위반"}

SEVERITY_MAP = {s.value: s for s in Severity}


def _safe_severity(raw: str) -> Severity:
    upper = raw.upper().strip()
    if upper in SEVERITY_MAP:
        return SEVERITY_MAP[upper]
    if upper in ("WARNING", "MODERATE"):
        return Severity.MEDIUM
    if upper in ("CRITICAL", "SEVERE"):
        return Severity.HIGH
    if upper in ("INFO", "MINOR"):
        return Severity.LOW
    return Severity.NONE


def _safe_decision(raw: str) -> Decision:
    upper = raw.upper().strip()
    try:
        return Decision(upper)
    except ValueError:
        return Decision.WARNING


SEVERITY_DEDUCTIONS = {
    Severity.NONE: 0,
    Severity.LOW: 5,
    Severity.MEDIUM: 15,
    Severity.HIGH: 30,
}


def _compute_compliance_score(violations: list[SafetyViolation], decision: Decision) -> OperationalCompliance:
    """Calculate compliance score server-side based on violation severities."""
    total_deduction = sum(SEVERITY_DEDUCTIONS.get(v.severity, 0) for v in violations)
    score = max(0, 100 - total_deduction)

    # Ensure score aligns with decision
    if decision == Decision.PASS:
        score = max(score, 90)
    elif decision == Decision.WARNING:
        score = max(min(score, 89), 40)
    elif decision == Decision.VIOLATION:
        score = min(score, 39)

    label = "COMPLIANT" if score >= 60 else "NON-COMPLIANT"
    return score, label


def _build_result(request_id: str, s3_uri: str, analysis: dict) -> SafetyResult:
    violations = [
        SafetyViolation(
            category=v["category"],
            severity=_safe_severity(v.get("severity", "NONE")),
            evidence=[Evidence(**e) for e in v.get("evidence", [])],
        )
        for v in analysis.get("safety_violations", [])
    ]
    decision = _safe_decision(analysis.get("decision", "WARNING"))

    # Compute score server-side; use model reasoning if available
    score, label = _compute_compliance_score(violations, decision)
    model_reasoning = ""
    if "operational_compliance" in analysis:
        model_reasoning = analysis["operational_compliance"].get("reasoning", "")

    return SafetyResult(
        request_id=request_id,
        s3_uri=s3_uri,
        decision=decision,
        scene_description=analysis.get("scene_description", ""),
        operational_compliance=OperationalCompliance(
            score=score,
            label=label,
            reasoning=model_reasoning,
        ),
        safety_violations=violations,
        explanation=analysis.get("explanation", ""),
        status="completed",
    )


DECISION_ACTION_KR = {
    "PASS": "해당 없음 (위반 사항 없음)",
    "WARNING": "경고 조치 및 시정 권고",
    "VIOLATION": "즉시 시정 명령 및 재검사 필요",
}

SEVERITY_ACTION_KR = {
    "NONE": "조치 불필요",
    "LOW": "자체 개선 권고",
    "MEDIUM": "14일 이내 시정 조치 권고",
    "HIGH": "즉시 작업 중지 및 시정 명령",
}


def _generate_audit_report(result: SafetyResult, inspector: str, facility: str) -> str:
    kst = timezone(timedelta(hours=9))
    now = datetime.now(tz=kst)
    date_str = now.strftime("%Y년 %m월 %d일")
    time_str = now.strftime("%H:%M")

    decision = result.decision.value
    decision_kr = DECISION_KR.get(decision, decision)
    score = result.operational_compliance.score if result.operational_compliance else 0
    label = result.operational_compliance.label if result.operational_compliance else "N/A"
    label_kr = "준수" if label == "COMPLIANT" else "미준수"
    reasoning = (result.operational_compliance.reasoning if result.operational_compliance else "") or "N/A"

    violations_with_issues = [v for v in result.safety_violations if v.severity != Severity.NONE]
    violation_count = len(violations_with_issues)

    lines = []
    lines.append("=" * 70)
    lines.append("          물류 터미널 안전 컴플라이언스 감사 보고서")
    lines.append("=" * 70)
    lines.append("")
    lines.append("■ 보고서 정보")
    lines.append(f"  보고서 번호    : {result.request_id}")
    lines.append(f"  작성 일시      : {date_str} {time_str} (KST)")
    lines.append(f"  검사자         : {inspector or '(미입력)'}")
    lines.append(f"  대상 시설      : {facility or '(미입력)'}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 1. 검사 개요")
    lines.append("")
    lines.append("  본 보고서는 CCTV/작업 카메라 영상에 대한 AI 기반 자동 안전")
    lines.append("  컴플라이언스 검사 결과를 기록한 것으로, Amazon Bedrock 및")
    lines.append("  TwelveLabs Pegasus 1.2 멀티모달 AI 모델을 활용하여 시각 및")
    lines.append("  음성 정보를 종합 분석하였습니다.")
    lines.append("")
    lines.append("  검사 기준: 산업안전보건법 및 물류 터미널 안전 관리 규정")
    lines.append("  검사 항목: 5개 카테고리 (거친 취급, 안전장비, 장비 오용,")
    lines.append("             패키지 파손, 통로 차단/화재 위험)")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 2. 현장 상황 요약")
    lines.append("")
    lines.append(f"  {result.scene_description or 'N/A'}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 3. 검사 결과 요약")
    lines.append("")
    lines.append(f"  최종 판정         : {decision_kr} ({decision})")
    lines.append(f"  규정 준수 점수    : {score}/100 ({label_kr})")
    lines.append(f"  위반 카테고리 수  : {violation_count}/5개")
    lines.append(f"  조치 수준         : {DECISION_ACTION_KR.get(decision, 'N/A')}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 4. 규정 준수 분석")
    lines.append("")
    lines.append(f"  {reasoning}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 5. 세부 검사 결과")
    lines.append("")

    for i, v in enumerate(result.safety_violations, 1):
        sev = v.severity.value
        sev_kr = SEVERITY_KR.get(sev, sev)
        lines.append(f"  [{i}] {v.category}")
        lines.append(f"      심각도: {sev_kr} ({sev})")
        if sev == "NONE":
            lines.append("      결과  : 이상 없음")
        else:
            lines.append(f"      조치  : {SEVERITY_ACTION_KR.get(sev, 'N/A')}")
            for ev in v.evidence:
                lines.append(f"      - [{ev.timestamp}] ({ev.modality}) {ev.description}")
        lines.append("")

    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 6. 시정 조치 권고")
    lines.append("")

    if not violations_with_issues:
        lines.append("  위반 사항이 없으므로 별도 시정 조치가 필요하지 않습니다.")
    else:
        for i, v in enumerate(violations_with_issues, 1):
            sev = v.severity.value
            lines.append(f"  {i}. [{v.category}] {SEVERITY_ACTION_KR.get(sev, 'N/A')}")
        lines.append("")
        if any(v.severity == Severity.HIGH for v in violations_with_issues):
            lines.append("  ※ HIGH 등급 위반이 포함되어 있어 즉시 작업 중지 및")
            lines.append("    시정 완료 후 재검사가 필요합니다.")
        elif any(v.severity == Severity.MEDIUM for v in violations_with_issues):
            lines.append("  ※ MEDIUM 등급 위반이 포함되어 있어 14일 이내")
            lines.append("    시정 조치 완료 및 결과 보고가 필요합니다.")
        else:
            lines.append("  ※ 경미한 위반 사항으로, 자체 개선 후 차기 정기")
            lines.append("    검사 시 확인 예정입니다.")

    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 7. 종합 의견")
    lines.append("")
    lines.append(f"  {result.explanation or 'N/A'}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("■ 8. 서명")
    lines.append("")
    lines.append(f"  검사자  : {inspector or '_______________'}")
    lines.append(f"  서명    : _______________")
    lines.append(f"  일자    : {date_str}")
    lines.append("")
    lines.append(f"  관리자  : _______________")
    lines.append(f"  서명    : _______________")
    lines.append(f"  일자    : _______________")
    lines.append("")
    lines.append("=" * 70)
    lines.append("  본 보고서는 AI 분석 결과를 기반으로 자동 생성되었으며,")
    lines.append("  최종 판단은 현장 관리자의 확인을 거쳐야 합니다.")
    lines.append("=" * 70)

    return "\n".join(lines)


def run_analysis(file_bytes: bytes, filename: str) -> SafetyResult:
    request_id = storage.generate_request_id()
    status = st.empty()

    try:
        status.text("S3에 영상 업로드 중...")
        s3_uri = storage.upload_video_to_s3(file_bytes, request_id, filename)

        status.text("Amazon Bedrock (TwelveLabs Pegasus 1.2)으로 영상 분석 중...")
        analysis = bedrock_client.analyze_safety(s3_uri)

        result = _build_result(request_id, s3_uri, analysis)
        storage.save_result(request_id, result.model_dump(mode="json"))
        status.text("분석 완료!")
        return result

    except Exception as e:
        traceback.print_exc()
        status.error(f"분석 실패: {e}")
        return SafetyResult(
            request_id=request_id,
            explanation=f"오류: {e}",
            status="error",
        )


# --- 영상 업로드 ---
uploaded_file = st.file_uploader(
    "CCTV / 작업 카메라 영상을 업로드하세요",
    type=["mp4", "mov", "avi", "webm"],
)
if "result" not in st.session_state:
    st.session_state.result = None

if uploaded_file and st.button("안전 컴플라이언스 검사 시작"):
    st.session_state.result = run_analysis(uploaded_file.getvalue(), uploaded_file.name)

result = st.session_state.result


# --- 결과 표시 ---
if result and result.status != "error":
    st.divider()

    decision = result.decision.value
    icon = DECISION_ICONS.get(decision, "")
    decision_kr = DECISION_KR.get(decision, decision)

    st.subheader(f"{icon} 최종 판정: {decision_kr} ({decision})")

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("최종 판정", f"{decision_kr} ({decision})")
    with col2:
        if result.operational_compliance:
            label = result.operational_compliance.label
            label_kr = "준수" if label == "COMPLIANT" else "미준수"
            st.metric(
                "운영 규정 준수 점수",
                f"{result.operational_compliance.score}/100",
                delta=f"{label_kr} ({label})",
            )
    with col3:
        st.metric("요청 ID", result.request_id[:8] + "...")

    # 현장 설명
    st.subheader("현장 설명")
    st.write(result.scene_description or "N/A")

    # 판정 설명
    st.subheader("판정 근거")
    st.info(result.explanation or "N/A")

    # 규정 준수 분석
    if result.operational_compliance and result.operational_compliance.reasoning:
        st.subheader("규정 준수 분석")
        st.write(result.operational_compliance.reasoning)

    # 안전 위반 사항
    st.subheader("안전 위반 사항")
    if not result.safety_violations:
        st.success("안전 위반 사항이 감지되지 않았습니다.")
    else:
        for v in result.safety_violations:
            severity = v.severity.value
            severity_kr = SEVERITY_KR.get(severity, severity)
            with st.expander(
                f"{v.category} — 심각도: {severity_kr} ({severity})",
                expanded=severity != "NONE",
            ):
                if severity == "NONE":
                    st.write("이 카테고리에서 문제가 감지되지 않았습니다.")
                else:
                    for ev in v.evidence:
                        st.markdown(
                            f"- **[{ev.timestamp}]** ({ev.modality}): {ev.description}"
                        )

    # --- 감사 보고서 ---
    st.divider()
    st.subheader("감사 보고서 생성")
    st.caption("관리당국 제출용 정형 보고서를 생성합니다.")

    col_report1, col_report2 = st.columns(2)
    with col_report1:
        inspector_name = st.text_input("검사자 성명", value="")
    with col_report2:
        facility_name = st.text_input("시설명", value="물류 터미널")

    if st.button("감사 보고서 생성"):
        report = _generate_audit_report(result, inspector_name, facility_name)
        st.text_area("보고서 미리보기", report, height=500)
        st.download_button(
            label="보고서 다운로드 (.txt)",
            data=report.encode("utf-8"),
            file_name=f"감사보고서_{result.request_id[:8]}_{datetime.now(tz=timezone(timedelta(hours=9))).strftime('%Y%m%d')}.txt",
            mime="text/plain",
        )


# --- 분석 이력 ---
st.divider()
st.subheader("최근 분석 이력")

if st.button("이력 불러오기"):
    try:
        history = storage.list_results(limit=10)
        if not history:
            st.write("이전 분석 결과가 없습니다.")
        else:
            for item in history:
                dec = item.get("decision", "WARNING")
                icon = DECISION_ICONS.get(dec, "")
                dec_kr = DECISION_KR.get(dec, dec)
                rid = item.get("request_id", "")[:8]
                desc = (item.get("scene_description", "") or "")[:80]
                st.write(f"{icon} **{dec_kr}** | `{rid}...` | {desc}...")
    except Exception as e:
        st.warning(f"이력을 불러올 수 없습니다: {e}")
