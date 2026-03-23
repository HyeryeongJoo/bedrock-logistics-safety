import traceback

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
if uploaded_file and st.button("안전 컴플라이언스 검사 시작"):
    result = run_analysis(uploaded_file.getvalue(), uploaded_file.name)
else:
    result = None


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
