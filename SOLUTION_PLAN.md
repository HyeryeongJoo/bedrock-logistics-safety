# Logistics Terminal Safety Compliance via Amazon Bedrock - Solution Plan

## Overview

Amazon Bedrock의 TwelveLabs Pegasus 1.2 모델을 활용한 택배 물류 터미널 안전 컴플라이언스 자동 심사 시스템.
물류 터미널의 CCTV/작업 카메라 영상을 웹 UI에서 업로드하면, S3에 저장 후
Bedrock InvokeModel API로 분석하여 패키지 취급 규정 위반 감지, 안전 준수 판단,
영상 요약 생성, 판정(PASS/WARNING/VIOLATION)을 수행한다.

## Architecture

```
                  사용자 (HTTPS)
                       |
              CloudFront (HTTPS 강제)
                       |
              ALB (CloudFront IP만 허용)
                       |
              ┌────────────────┐
              │  ECS Fargate   │
              │  (Single App)  │
              │  Streamlit     │
              └───────┬────────┘
                      |
        ┌─────────────┼─────────────┐
        |             |              |
  ┌───────────┐ ┌───────────┐ ┌──────────────┐
  │ S3        │ │ DynamoDB  │ │ Amazon       │
  │ (videos)  │ │ (results) │ │ Bedrock      │
  └───────────┘ └───────────┘ │ (Pegasus1.2) │
                              └──────────────┘
```

### Design Decisions

- **S3 경유 Bedrock 호출**: 업로드된 비디오를 S3에 저장 후, Bedrock InvokeModel에 `s3Location` URI로 전달.
  S3에 영상이 보관되므로 재분석, 감사 추적, 아카이빙에 유리.
  최대 2GB / 1시간 비디오까지 지원 (base64 방식의 25MB 제한 없음).
- **인덱싱 단계 제거**: 기존 TwelveLabs Direct API는 Task API로 인덱싱 후 Analyze 호출 (수 분 대기).
  Bedrock은 S3의 비디오를 직접 읽어 즉시 분석. 대기 시간 대폭 단축.
- **IAM 인증**: TwelveLabs API Key 불필요. Fargate Task Role의 IAM 권한으로 Bedrock + S3 접근.
- **Structured Output**: `responseFormat.json_schema`로 JSON 스키마를 강제하여 파싱 안정성 확보.
- **단일 Fargate**: Streamlit 서버사이드 렌더링으로 Frontend/Backend 통합.

## Core Pipeline

```
CCTV/작업 카메라 영상 Upload (Streamlit file_uploader)
    |
    v
S3 Upload (videos/{request_id}/original.mp4)
    |
    v
Amazon Bedrock InvokeModel
    Model: twelvelabs.pegasus-1-2-v1:0
    Input: s3Location URI + Safety Compliance Prompt + JSON Schema
    |
    v
Structured JSON Response (responseFormat.json_schema)
    ├─ Safety Violation Analysis (5 categories)
    │   1. Rough Handling / Throwing
    │   2. Safety Gear Violation
    │   3. Conveyor / Equipment Misuse
    │   4. Package Damage / Spillage
    │   5. Blocked Pathway / Fire Hazard
    ├─ Operational Compliance Score (0-100, COMPLIANT/NON-COMPLIANT)
    ├─ Scene Description (2-5 sentences)
    └─ Final Decision (PASS / WARNING / VIOLATION) + Explanation
    |
    v
DynamoDB 저장 → Streamlit UI 표시
```

### Safety Policy Categories (5)

| # | Category | 감지 내용 |
|---|---|---|
| 1 | **Rough Handling / Throwing** | 택배 던지기, 과도한 충격, 부주의한 적재/하역 |
| 2 | **Safety Gear Violation** | 안전모/안전화/장갑 미착용, 반사조끼 없음 |
| 3 | **Conveyor / Equipment Misuse** | 컨베이어 위 올라가기, 장비 오용, 안전거리 미확보 |
| 4 | **Package Damage / Spillage** | 파손된 박스, 내용물 유출, 테이프 풀림, 젖은 패키지 |
| 5 | **Blocked Pathway / Fire Hazard** | 통로 적재물 방치, 소화기 접근 차단, 비상구 막힘 |

### Decision Criteria

- **PASS**: 위반 없음, 정상 작업
- **WARNING**: 경미한 위반 (예: 장갑 미착용), 현장 주의 알림 필요
- **VIOLATION**: 중대 위반 (예: 택배 던지기, 비상구 차단), 즉시 조치 필요

### Video Input

| 입력 방식 | 지원 | 방법 |
|---|---|---|
| File Upload (.mp4, .mov, .avi, .webm) | O | S3 업로드 → Bedrock에 S3 URI 전달 |

## Output Schema

```json
{
  "scene_description": "Two workers are unloading packages from a delivery truck onto a conveyor belt in Sorting Area B. One worker is tossing small packages from the truck bed to the conveyor, while the other is stacking larger boxes onto a hand cart. The area is well-lit with overhead fluorescent lighting, indicating a night shift operation.",
  "operational_compliance": {
    "score": 35,
    "label": "NON-COMPLIANT",
    "reasoning": "A worker is repeatedly throwing packages instead of placing them on the conveyor. Additionally, one worker is not wearing safety boots as required by terminal policy."
  },
  "safety_violations": [
    {
      "category": "Rough Handling / Throwing",
      "severity": "HIGH",
      "evidence": [
        {
          "timestamp": "00:05 - 00:12",
          "description": "Worker on the truck bed throws a small package approximately 2 meters onto the conveyor belt",
          "modality": "visual"
        },
        {
          "timestamp": "00:18 - 00:23",
          "description": "Same worker tosses another package overhand, package bounces on conveyor",
          "modality": "visual"
        }
      ]
    },
    {
      "category": "Safety Gear Violation",
      "severity": "MEDIUM",
      "evidence": [
        {
          "timestamp": "00:01 - 00:30",
          "description": "Worker near the hand cart is wearing sneakers instead of steel-toe safety boots",
          "modality": "visual"
        }
      ]
    },
    {
      "category": "Conveyor / Equipment Misuse",
      "severity": "NONE",
      "evidence": []
    },
    {
      "category": "Package Damage / Spillage",
      "severity": "LOW",
      "evidence": [
        {
          "timestamp": "00:20 - 00:22",
          "description": "Thrown package lands on corner and a slight dent is visible on the box",
          "modality": "visual"
        }
      ]
    },
    {
      "category": "Blocked Pathway / Fire Hazard",
      "severity": "NONE",
      "evidence": []
    }
  ],
  "decision": "VIOLATION",
  "explanation": "Critical violation detected: a worker is repeatedly throwing packages onto the conveyor belt (00:05, 00:18), which poses a high risk of product damage and violates package handling protocol. Additionally, one worker lacks proper safety footwear. Immediate corrective action is required — supervisor notification recommended."
}
```

## Bedrock API 호출

### Compliance Prompt

```
You are an expert logistics safety compliance inspector for a parcel delivery terminal.

Analyze this CCTV/work camera video thoroughly across all modalities (visuals, audio, on-screen text) and return a JSON response assessing safety compliance.

Safety Policy Rules:
1. Rough Handling / Throwing: No throwing, tossing, dropping, or kicking packages. All packages must be placed, not thrown. Stacking must be stable.
2. Safety Gear Violation: All workers must wear hard hats, steel-toe safety boots, gloves, and high-visibility vests in active work zones.
3. Conveyor / Equipment Misuse: No climbing on conveyors, no bypassing safety guards, maintain safe distance from moving parts, proper use of forklifts and hand carts only by authorized personnel.
4. Package Damage / Spillage: Flag any visible box damage (crushed, torn, dented), liquid leaks, tape failure, or wet packages.
5. Blocked Pathway / Fire Hazard: Emergency exits must be unobstructed, fire extinguishers accessible, aisles clear of stacked packages, no materials blocking safety signage.

Decision Criteria:
- PASS: No violations detected, all safety protocols followed
- WARNING: Minor violations (e.g., missing gloves, single minor stacking issue) that require a reminder
- VIOLATION: Serious violations (e.g., throwing packages, missing hard hat near heavy machinery, blocked emergency exit) requiring immediate corrective action

For each of the 5 safety categories, you MUST include an entry in safety_violations (even if severity is NONE).
```

### Request (S3 URI 방식)

```python
import boto3
import json

bedrock = boto3.client("bedrock-runtime", region_name="us-east-1")

body = json.dumps({
    "inputPrompt": SAFETY_COMPLIANCE_PROMPT,
    "mediaSource": {
        "s3Location": {
            "uri": "s3://logistics-safety-assets/videos/abc123/original.mp4",
            "bucketOwner": "123456789012"
        }
    },
    "temperature": 0,
    "maxOutputTokens": 4096,
    "responseFormat": {
        "type": "json_schema",
        "json_schema": {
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
                            "reasoning": {"type": "string"}
                        },
                        "required": ["score", "label", "reasoning"]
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
                                            "modality": {"type": "string"}
                                        },
                                        "required": ["timestamp", "description", "modality"]
                                    }
                                }
                            },
                            "required": ["category", "severity", "evidence"]
                        }
                    },
                    "decision": {"type": "string"},
                    "explanation": {"type": "string"}
                },
                "required": ["scene_description", "operational_compliance", "safety_violations", "decision", "explanation"]
            }
        }
    }
})

response = bedrock.invoke_model(
    modelId="twelvelabs.pegasus-1-2-v1:0",
    contentType="application/json",
    accept="application/json",
    body=body,
)

result = json.loads(response["body"].read())
analysis = json.loads(result["message"])
```

### Response

```json
{
  "message": "{\"scene_description\": \"Two workers are unloading...\", \"decision\": \"VIOLATION\", ...}",
  "finishReason": "stop"
}
```

## Constraints

| 항목 | 제한 |
|---|---|
| S3 비디오 크기 | 최대 2GB |
| 비디오 길이 | 최대 1시간 |
| 프롬프트 | 최대 2000 tokens |
| 출력 | 최대 4096 tokens |

## AWS Infrastructure

| Component | Service | Purpose |
|---|---|---|
| CDN | CloudFront | HTTPS 강제 |
| Load Balancer | ALB | CloudFront IP만 허용 |
| Compute | ECS Fargate (1 vCPU, 4GB, 40GB ephemeral) | 단일 앱 컨테이너 |
| AI Model | Amazon Bedrock (TwelveLabs Pegasus 1.2) | 비디오 분석 |
| Video Storage | S3 | 업로드 영상 보관 (7일 lifecycle) |
| Results DB | DynamoDB | 분석 결과, 판정 이력 (30일 TTL) |
| Container Registry | ECR | Docker image |
| IaC | CDK (Python) | 전체 인프라 코드화 (4 stacks) |
| Network | VPC (2 AZ, Public/Private Subnet, NAT) | Private subnet에 Fargate |

### Security

- ALB: CloudFront prefix list (`pl-3b927c52`) port 80만 허용
- CloudFront: HTTPS 강제 (`REDIRECT_TO_HTTPS`)
- IAM: Fargate Task Role → `bedrock:InvokeModel` + `s3:GetObject/PutObject` 권한
- Secrets Manager: 불필요 (IAM 인증)
- Fargate: Private subnet (NAT Gateway 경유 아웃바운드)

## Project Structure

```
bedrock-video-compliance/
├── app/
│   ├── Dockerfile
│   ├── requirements.txt          # boto3, streamlit, pydantic-settings
│   ├── streamlit_app.py          # Streamlit UI (Upload + 결과 뷰)
│   ├── config.py                 # 설정 (model_id, region, s3_bucket, etc.)
│   ├── models.py                 # Pydantic 모델 (Decision, SafetyViolation, etc.)
│   ├── bedrock_client.py         # Bedrock InvokeModel (Pegasus 1.2, S3 URI)
│   └── storage.py                # S3 Upload + DynamoDB CRUD
├── cdk/
│   ├── app.py
│   ├── cdk.json
│   ├── requirements.txt
│   └── stacks/
│       ├── network_stack.py
│       ├── storage_stack.py      # S3 (7일 lifecycle) + DynamoDB (30일 TTL)
│       ├── compute_stack.py      # ECS Fargate + Bedrock IAM + S3 IAM
│       └── cdn_stack.py
└── README.md
```

## Tech Stack

| Layer | Technology |
|---|---|
| IaC | AWS CDK (Python) |
| Compute | ECS Fargate |
| UI + Backend | Streamlit |
| Video Analysis | Amazon Bedrock → TwelveLabs Pegasus 1.2 |
| Storage | S3 (영상) + DynamoDB (결과) |
| CDN | CloudFront (HTTPS) |
| Auth | IAM (zero secrets) |

## Implementation Steps

### 1. `bedrock_client.py` (핵심 - 신규)

```python
class BedrockSafetyClient:
    def __init__(self):
        self._bedrock = boto3.client("bedrock-runtime", region_name=settings.aws_region)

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
```

### 2. `config.py`

- `bedrock_model_id`: `twelvelabs.pegasus-1-2-v1:0`
- `aws_region`: `us-east-1`
- `aws_account_id`: AWS 계정 ID (S3 bucketOwner용)
- `s3_bucket`: 비디오 저장 버킷
- `dynamodb_table`: `SafetyComplianceResults`

### 3. `storage.py`

- `upload_video_to_s3(file_bytes, request_id)`: 업로드 + S3 URI 반환
- `save_result()`, `get_result()`, `list_results()`: DynamoDB CRUD

### 4. `streamlit_app.py`

- File Upload → `uploaded_file.getvalue()` (bytes)
- S3 업로드 → S3 URI 획득
- `bedrock_client.analyze_safety(s3_uri)` 호출
- 결과 표시: Decision, Compliance Score, Scene Description, Safety Violations (카테고리별)

### 5. `models.py`

```python
class Decision(str, Enum):
    PASS = "PASS"
    WARNING = "WARNING"
    VIOLATION = "VIOLATION"

class Severity(str, Enum):
    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

class Evidence(BaseModel):
    timestamp: str
    description: str
    modality: str

class SafetyViolation(BaseModel):
    category: str
    severity: Severity
    evidence: list[Evidence]

class OperationalCompliance(BaseModel):
    score: int  # 0-100
    label: str  # COMPLIANT / NON-COMPLIANT
    reasoning: str

class SafetyResult(BaseModel):
    request_id: str
    scene_description: str
    operational_compliance: OperationalCompliance
    safety_violations: list[SafetyViolation]
    decision: Decision
    explanation: str
    status: str = "completed"
```

### 6. `compute_stack.py` (CDK)

- Task Role에 권한 추가:
  ```python
  task_def.task_role.add_to_policy(
      iam.PolicyStatement(
          actions=["bedrock:InvokeModel"],
          resources=["arn:aws:bedrock:us-east-1::foundation-model/twelvelabs.pegasus-1-2-v1:0"],
      )
  )
  bucket.grant_read_write(task_def.task_role)
  ```
- 환경변수: `BEDROCK_MODEL_ID`, `AWS_REGION`, `AWS_ACCOUNT_ID`, `S3_BUCKET`, `DYNAMODB_TABLE`

### 7. `requirements.txt`

```
streamlit>=1.30
boto3>=1.34
pydantic>=2.0
pydantic-settings>=2.0
```
