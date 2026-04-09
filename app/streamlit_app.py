import traceback
from datetime import datetime, timezone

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

st.set_page_config(page_title="Logistics Terminal Safety Compliance", layout="wide")
st.title("Logistics Terminal Safety Compliance Inspection")
st.caption("Powered by Amazon Bedrock + TwelveLabs Pegasus 1.2")

# --- Sidebar: Severity & Decision 기준 ---
with st.sidebar:
    st.header("Decision Criteria")

    st.subheader("Severity Levels")
    st.markdown("""
| Level | Meaning |
|---|---|
| **NONE** | No issue — fully compliant |
| **LOW** | Minor issue (e.g., small litter) |
| **MEDIUM** | Needs attention (e.g., debris on walkway, missing 1 PPE item) |
| **HIGH** | Immediate action required (e.g., throwing packages, blocked exit) |
""")

    st.subheader("Final Decision")
    st.markdown("""
| Decision | Condition |
|---|---|
| :white_check_mark: **PASS** | All categories NONE |
| :warning: **WARNING** | Any LOW or MEDIUM |
| :no_entry_sign: **VIOLATION** | Any HIGH |
""")

    st.subheader("Compliance Score")
    st.markdown("""
Base **100 points**, deductions by severity:

| Severity | Deduction |
|---|---|
| **NONE** | 0 |
| **LOW** | -5 |
| **MEDIUM** | -15 |
| **HIGH** | -30 |

| Score Range | Decision |
|---|---|
| 90–100 | PASS |
| 40–89 | WARNING |
| 0–39 | VIOLATION |

60+ = **COMPLIANT**, below 60 = **NON-COMPLIANT**
""")

    st.subheader("Inspection Categories (5)")
    st.markdown("""
1. **Rough Handling / Throwing**
2. **Safety Gear Violation** (helmet, vest, boots, gloves)
3. **Conveyor / Equipment Misuse**
4. **Package Damage / Spillage**
5. **Blocked Pathway / Fire Hazard**
""")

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


DECISION_ACTION = {
    "PASS": "N/A (no violations)",
    "WARNING": "Warning issued, corrective action recommended",
    "VIOLATION": "Immediate corrective order and re-inspection required",
}

SEVERITY_ACTION = {
    "NONE": "No action required",
    "LOW": "Self-improvement recommended",
    "MEDIUM": "Corrective action within 14 days recommended",
    "HIGH": "Immediate work stoppage and corrective order",
}


def _generate_audit_report(result: SafetyResult, inspector: str, facility: str) -> str:
    now = datetime.now(tz=timezone.utc)
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M UTC")

    decision = result.decision.value
    score = result.operational_compliance.score if result.operational_compliance else 0
    label = result.operational_compliance.label if result.operational_compliance else "N/A"
    reasoning = (result.operational_compliance.reasoning if result.operational_compliance else "") or "N/A"

    violations_with_issues = [v for v in result.safety_violations if v.severity != Severity.NONE]
    violation_count = len(violations_with_issues)

    lines = []
    lines.append("=" * 70)
    lines.append("      Logistics Terminal Safety Compliance Audit Report")
    lines.append("=" * 70)
    lines.append("")
    lines.append("  Report Information")
    lines.append(f"  Report ID       : {result.request_id}")
    lines.append(f"  Date/Time       : {date_str} {time_str}")
    lines.append(f"  Inspector       : {inspector or '(not specified)'}")
    lines.append(f"  Facility        : {facility or '(not specified)'}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("  1. Inspection Overview")
    lines.append("")
    lines.append("  This report documents the results of an AI-powered automated safety")
    lines.append("  compliance inspection of CCTV/work camera footage, utilizing Amazon")
    lines.append("  Bedrock and TwelveLabs Pegasus 1.2 multimodal AI model to analyze")
    lines.append("  visual and audio information comprehensively.")
    lines.append("")
    lines.append("  Standards: Occupational safety regulations and logistics terminal")
    lines.append("             safety management guidelines")
    lines.append("  Categories: 5 (rough handling, safety gear, equipment misuse,")
    lines.append("              package damage, blocked pathways/fire hazards)")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("  2. Scene Summary")
    lines.append("")
    lines.append(f"  {result.scene_description or 'N/A'}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("  3. Results Summary")
    lines.append("")
    lines.append(f"  Final Decision       : {decision}")
    lines.append(f"  Compliance Score     : {score}/100 ({label})")
    lines.append(f"  Violation Categories : {violation_count}/5")
    lines.append(f"  Action Level         : {DECISION_ACTION.get(decision, 'N/A')}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("  4. Compliance Analysis")
    lines.append("")
    lines.append(f"  {reasoning}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("  5. Detailed Inspection Results")
    lines.append("")

    for i, v in enumerate(result.safety_violations, 1):
        sev = v.severity.value
        lines.append(f"  [{i}] {v.category}")
        lines.append(f"      Severity: {sev}")
        if sev == "NONE":
            lines.append("      Result : No issues detected")
        else:
            lines.append(f"      Action : {SEVERITY_ACTION.get(sev, 'N/A')}")
            for ev in v.evidence:
                lines.append(f"      - [{ev.timestamp}] ({ev.modality}) {ev.description}")
        lines.append("")

    lines.append("-" * 70)
    lines.append("")
    lines.append("  6. Corrective Action Recommendations")
    lines.append("")

    if not violations_with_issues:
        lines.append("  No violations detected. No corrective action required.")
    else:
        for i, v in enumerate(violations_with_issues, 1):
            sev = v.severity.value
            lines.append(f"  {i}. [{v.category}] {SEVERITY_ACTION.get(sev, 'N/A')}")
        lines.append("")
        if any(v.severity == Severity.HIGH for v in violations_with_issues):
            lines.append("  * HIGH-level violations detected. Immediate work stoppage")
            lines.append("    and re-inspection after corrective action is required.")
        elif any(v.severity == Severity.MEDIUM for v in violations_with_issues):
            lines.append("  * MEDIUM-level violations detected. Corrective action")
            lines.append("    must be completed within 14 days with a follow-up report.")
        else:
            lines.append("  * Minor violations only. Self-improvement recommended,")
            lines.append("    to be verified at the next scheduled inspection.")

    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("  7. Overall Assessment")
    lines.append("")
    lines.append(f"  {result.explanation or 'N/A'}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("")
    lines.append("  8. Signatures")
    lines.append("")
    lines.append(f"  Inspector : {inspector or '_______________'}")
    lines.append(f"  Signature : _______________")
    lines.append(f"  Date      : {date_str}")
    lines.append("")
    lines.append(f"  Manager   : _______________")
    lines.append(f"  Signature : _______________")
    lines.append(f"  Date      : _______________")
    lines.append("")
    lines.append("=" * 70)
    lines.append("  This report was auto-generated based on AI analysis results.")
    lines.append("  Final decisions must be confirmed by the on-site manager.")
    lines.append("=" * 70)

    return "\n".join(lines)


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


# --- 영상 업로드 ---
uploaded_file = st.file_uploader(
    "Upload CCTV / work camera footage",
    type=["mp4", "mov", "avi", "webm"],
)
if "result" not in st.session_state:
    st.session_state.result = None

if uploaded_file and st.button("Start Safety Compliance Inspection"):
    st.session_state.result = run_analysis(uploaded_file.getvalue(), uploaded_file.name)

result = st.session_state.result


# --- Results ---
if result and result.status != "error":
    st.divider()

    decision = result.decision.value
    icon = DECISION_ICONS.get(decision, "")

    st.subheader(f"{icon} Final Decision: {decision}")

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Decision", decision)
    with col2:
        if result.operational_compliance:
            label = result.operational_compliance.label
            st.metric(
                "Compliance Score",
                f"{result.operational_compliance.score}/100",
                delta=label,
            )
    with col3:
        st.metric("Request ID", result.request_id[:8] + "...")

    # Scene Description
    st.subheader("Scene Description")
    st.write(result.scene_description or "N/A")

    # Decision Explanation
    st.subheader("Decision Explanation")
    st.info(result.explanation or "N/A")

    # Compliance Analysis
    if result.operational_compliance and result.operational_compliance.reasoning:
        st.subheader("Compliance Analysis")
        st.write(result.operational_compliance.reasoning)

    # Safety Violations
    st.subheader("Safety Violations")
    if not result.safety_violations:
        st.success("No safety violations detected.")
    else:
        for v in result.safety_violations:
            severity = v.severity.value
            with st.expander(
                f"{v.category} — Severity: {severity}",
                expanded=severity != "NONE",
            ):
                if severity == "NONE":
                    st.write("No issues detected in this category.")
                else:
                    for ev in v.evidence:
                        st.markdown(
                            f"- **[{ev.timestamp}]** ({ev.modality}): {ev.description}"
                        )

    # --- Audit Report ---
    st.divider()
    st.subheader("Generate Audit Report")
    st.caption("Generate a formal report for regulatory submission.")

    col_report1, col_report2 = st.columns(2)
    with col_report1:
        inspector_name = st.text_input("Inspector Name", value="")
    with col_report2:
        facility_name = st.text_input("Facility Name", value="Logistics Terminal")

    if st.button("Generate Audit Report"):
        report = _generate_audit_report(result, inspector_name, facility_name)
        st.text_area("Report Preview", report, height=500)
        st.download_button(
            label="Download Report (.txt)",
            data=report.encode("utf-8"),
            file_name=f"audit_report_{result.request_id[:8]}_{datetime.now(tz=timezone.utc).strftime('%Y%m%d')}.txt",
            mime="text/plain",
        )


# --- Analysis History ---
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
