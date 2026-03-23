import json

import boto3

from config import settings

SAFETY_COMPLIANCE_PROMPT = """You are an expert logistics safety compliance inspector for a parcel delivery terminal.

Analyze this CCTV/work camera video thoroughly across all modalities (visuals, audio, on-screen text) and return a JSON response assessing safety compliance.

Safety Policy Rules:
1. Rough Handling / Throwing: No throwing, tossing, dropping, or kicking packages. All packages must be placed, not thrown. Stacking must be stable.
2. Safety Gear Violation: All workers must wear hard hats, steel-toe safety boots, gloves, and high-visibility vests in active work zones.
3. Conveyor / Equipment Misuse: No climbing on conveyors, no bypassing safety guards, maintain safe distance from moving parts, proper use of forklifts and hand carts only by authorized personnel.
4. Package Damage / Spillage: Flag any visible box damage (crushed, torn, dented), liquid leaks, tape failure, or wet packages.
5. Blocked Pathway / Fire Hazard: Emergency exits must be unobstructed, fire extinguishers accessible, aisles clear of stacked packages, no materials blocking safety signage.

Severity Levels for each category (MUST use one of these exactly):
- NONE: No issue detected
- LOW: Minor issue, informational
- MEDIUM: Moderate concern, needs attention
- HIGH: Serious violation, immediate action required

Decision Criteria:
- PASS: No violations detected, all safety protocols followed
- WARNING: Minor violations (e.g., missing gloves, single minor stacking issue) that require a reminder
- VIOLATION: Serious violations (e.g., throwing packages, missing hard hat near heavy machinery, blocked emergency exit) requiring immediate corrective action

For each of the 5 safety categories, you MUST include an entry in safety_violations (even if severity is NONE).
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
