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

st.set_page_config(page_title="Logistics Safety Compliance", layout="wide")
st.title("Logistics Terminal Safety Compliance Checker")
st.caption("Powered by Amazon Bedrock + TwelveLabs Pegasus 1.2")

SEVERITY_COLORS = {"NONE": "green", "LOW": "blue", "MEDIUM": "orange", "HIGH": "red"}
DECISION_ICONS = {
    "PASS": ":white_check_mark:",
    "WARNING": ":warning:",
    "VIOLATION": ":no_entry_sign:",
}


SEVERITY_MAP = {s.value: s for s in Severity}


def _safe_severity(raw: str) -> Severity:
    upper = raw.upper().strip()
    if upper in SEVERITY_MAP:
        return SEVERITY_MAP[upper]
    # Map unexpected values to closest match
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


def _build_result(request_id: str, s3_uri: str, analysis: dict) -> SafetyResult:
    return SafetyResult(
        request_id=request_id,
        s3_uri=s3_uri,
        decision=_safe_decision(analysis.get("decision", "WARNING")),
        scene_description=analysis.get("scene_description", ""),
        operational_compliance=OperationalCompliance(
            **analysis["operational_compliance"]
        )
        if "operational_compliance" in analysis
        else None,
        safety_violations=[
            SafetyViolation(
                category=v["category"],
                severity=_safe_severity(v.get("severity", "NONE")),
                evidence=[Evidence(**e) for e in v.get("evidence", [])],
            )
            for v in analysis.get("safety_violations", [])
        ],
        explanation=analysis.get("explanation", ""),
        status="completed",
    )


def run_analysis(file_bytes: bytes, filename: str) -> SafetyResult:
    request_id = storage.generate_request_id()
    status = st.empty()

    try:
        status.text("Uploading video to S3...")
        s3_uri = storage.upload_video_to_s3(file_bytes, request_id, filename)

        status.text("Analyzing video via Amazon Bedrock (TwelveLabs Pegasus 1.2)...")
        analysis = bedrock_client.analyze_safety(s3_uri)

        result = _build_result(request_id, s3_uri, analysis)
        storage.save_result(request_id, result.model_dump(mode="json"))
        status.text("Analysis complete!")
        return result

    except Exception as e:
        traceback.print_exc()
        status.error(f"Analysis failed: {e}")
        return SafetyResult(
            request_id=request_id,
            explanation=f"Error: {e}",
            status="error",
        )


# --- Input Section ---
uploaded_file = st.file_uploader(
    "Upload a CCTV / work camera video",
    type=["mp4", "mov", "avi", "webm"],
)
if uploaded_file and st.button("Analyze Safety Compliance"):
    result = run_analysis(uploaded_file.getvalue(), uploaded_file.name)
else:
    result = None


# --- Results Section ---
if result and result.status != "error":
    st.divider()

    decision = result.decision.value
    icon = DECISION_ICONS.get(decision, "")

    # Decision header
    st.subheader(f"{icon} Decision: {decision}")

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Decision", decision)
    with col2:
        if result.operational_compliance:
            st.metric(
                "Operational Compliance",
                f"{result.operational_compliance.score}/100",
                delta=result.operational_compliance.label,
            )
    with col3:
        st.metric("Request ID", result.request_id[:8] + "...")

    # Scene Description
    st.subheader("Scene Description")
    st.write(result.scene_description or "N/A")

    # Explanation
    st.subheader("Decision Explanation")
    st.info(result.explanation or "N/A")

    # Compliance Reasoning
    if result.operational_compliance and result.operational_compliance.reasoning:
        st.subheader("Compliance Reasoning")
        st.write(result.operational_compliance.reasoning)

    # Safety Violations
    st.subheader("Safety Violations")
    if not result.safety_violations:
        st.success("No safety violations detected.")
    else:
        for v in result.safety_violations:
            severity = v.severity.value
            with st.expander(
                f"{v.category} - Severity: {severity}",
                expanded=severity != "NONE",
            ):
                if severity == "NONE":
                    st.write("No issues detected in this category.")
                else:
                    for ev in v.evidence:
                        st.markdown(
                            f"- **[{ev.timestamp}]** ({ev.modality}): {ev.description}"
                        )


# --- History Section ---
st.divider()
st.subheader("Recent Analysis History")

if st.button("Load History"):
    try:
        history = storage.list_results(limit=10)
        if not history:
            st.write("No previous analyses found.")
        else:
            for item in history:
                dec = item.get("decision", "WARNING")
                icon = DECISION_ICONS.get(dec, "")
                rid = item.get("request_id", "")[:8]
                desc = (item.get("scene_description", "") or "")[:80]
                st.write(f"{icon} **{dec}** | `{rid}...` | {desc}...")
    except Exception as e:
        st.warning(f"Could not load history: {e}")
