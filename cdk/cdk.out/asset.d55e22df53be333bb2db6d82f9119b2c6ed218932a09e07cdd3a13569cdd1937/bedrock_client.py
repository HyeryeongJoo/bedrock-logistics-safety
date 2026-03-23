import json

import boto3

from config import settings

SAFETY_COMPLIANCE_PROMPT = """You are an expert logistics safety compliance inspector for a parcel delivery terminal.

Analyze this CCTV/work camera video thoroughly across all modalities (visuals, audio, on-screen text) and return a JSON response assessing safety compliance.

Safety Policy Rules (be strict — flag anything even slightly suspicious):
1. Rough Handling / Throwing: No throwing, tossing, dropping, or kicking packages. All packages must be placed carefully, not thrown. Stacking must be stable and secure.
2. Safety Gear Violation: Check EVERY person visible in the video. Each worker MUST wear ALL of the following PPE:
   - Hard hat / safety helmet (must be on head, not carried)
   - High-visibility vest / reflective safety vest (fluorescent yellow or orange)
   - Steel-toe safety boots (not sneakers, sandals, or regular shoes)
   - Work gloves
   If ANY worker is missing even ONE item, flag it. Describe which worker (by location/appearance) and which PPE item is missing. Common violations: no helmet, no safety vest, wearing casual clothes instead of work gear.
3. Conveyor / Equipment Misuse: No climbing on conveyors, no bypassing safety guards, maintain safe distance from moving parts, proper use of forklifts and hand carts only by authorized personnel.
4. Package Damage / Spillage: Flag any visible box damage (crushed, torn, dented), liquid leaks, tape failure, wet packages, or items fallen on the ground.
5. Blocked Pathway / Fire Hazard: ALL walkways, aisles, roads, and work areas must be completely clear. Flag ANY objects, debris, trash, litter, garbage, scattered items, abandoned materials, spills, boxes, or obstacles on the ground — even small items. Emergency exits must be unobstructed, fire extinguishers accessible, and safety signage visible. If you see ANYTHING on the floor/ground that should not be there, this is a violation.

Severity Levels for each category (MUST use one of these exactly):
- NONE: Absolutely no issue detected — the area is perfectly clean and compliant
- LOW: Minor issue (e.g., a small piece of litter, slightly messy area)
- MEDIUM: Moderate concern that needs attention (e.g., visible trash/debris on walkway, missing one piece of PPE)
- HIGH: Serious violation requiring immediate action (e.g., throwing packages, blocked exit, large debris pile)

Decision Criteria:
- PASS: No violations detected at all — every category is NONE
- WARNING: Any category has LOW or MEDIUM severity
- VIOLATION: Any category has HIGH severity

IMPORTANT INSTRUCTIONS:
- Be STRICT and conservative. When in doubt, flag it.
- For each of the 5 safety categories, you MUST include an entry in safety_violations (even if severity is NONE).
- Look carefully at the ENTIRE frame — ground level, walkways, aisles, floors, roads. Any debris, trash, litter, or objects out of place on the ground is a pathway violation.
- Provide specific timestamps and detailed descriptions for every detected issue.
- ALL text values (scene_description, reasoning, explanation, evidence descriptions) MUST be written in Korean (한국어). Only the field names, category names, severity levels (NONE/LOW/MEDIUM/HIGH), decision values (PASS/WARNING/VIOLATION), labels (COMPLIANT/NON-COMPLIANT), and modality values (visual/speech/audio) stay in English.
Return ONLY valid JSON, no markdown formatting."""

SAFETY_JSON_SCHEMA = {
    "jsonSchema": {
        "name": "safety_compliance_result",
        "schema": {
            "type": "object",
            "properties": {
                "scene_description": {"type": "string"},
                "operational_compliance": {
                    "type": "object",
                    "properties": {
                        "score": {"type": "integer"},
                        "label": {"type": "string"},
                        "reasoning": {"type": "string"},
                    },
                    "required": ["score", "label", "reasoning"],
                },
                "safety_violations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "category": {"type": "string"},
                            "severity": {"type": "string"},
                            "evidence": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "timestamp": {"type": "string"},
                                        "description": {"type": "string"},
                                        "modality": {"type": "string"},
                                    },
                                    "required": [
                                        "timestamp",
                                        "description",
                                        "modality",
                                    ],
                                },
                            },
                        },
                        "required": ["category", "severity", "evidence"],
                    },
                },
                "decision": {"type": "string"},
                "explanation": {"type": "string"},
            },
            "required": [
                "scene_description",
                "operational_compliance",
                "safety_violations",
                "decision",
                "explanation",
            ],
        },
    },
}


class BedrockSafetyClient:
    def __init__(self):
        self._bedrock = boto3.client(
            "bedrock-runtime", region_name=settings.aws_region
        )

    def analyze_safety(self, s3_uri: str) -> dict:
        body = json.dumps({
            "inputPrompt": SAFETY_COMPLIANCE_PROMPT,
            "mediaSource": {
                "s3Location": {
                    "uri": s3_uri,
                    "bucketOwner": settings.aws_account_id,
                }
            },
            "temperature": 0,
            "maxOutputTokens": 4096,
            "responseFormat": SAFETY_JSON_SCHEMA,
        })
        response = self._bedrock.invoke_model(
            modelId=settings.bedrock_model_id,
            contentType="application/json",
            accept="application/json",
            body=body,
        )
        result = json.loads(response["body"].read())
        return json.loads(result["message"])


bedrock_client = BedrockSafetyClient()
