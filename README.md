# Logistics Terminal Safety Compliance System

Amazon Bedrock (TwelveLabs Pegasus 1.2)를 활용한 택배 물류 터미널 안전 컴플라이언스 자동 심사 시스템.

## Demo

**데모 사이트**: https://d1gyncxf4k6ynh.cloudfront.net/

CCTV/작업 카메라 영상을 업로드하면 Amazon Bedrock의 TwelveLabs Pegasus 1.2 멀티모달 AI가 영상의 시각, 음성을 종합 분석하여:

- **Decision (PASS / WARNING / VIOLATION)**: 안전 규정 준수 여부 판정
- **Operational Compliance Score (0-100)**: 서버 사이드 산정 규정 준수 점수
- **Scene Description**: 영상 내용을 2-5문장으로 자동 요약 (한국어)
- **Decision Explanation**: 판정 근거를 명확히 서술 (한국어)
- **Safety Violations (5 categories)**: 5개 안전 카테고리별 위반 여부, 심각도, 타임스탬프 증거
- **Audit Report**: 관리당국 제출용 정형 감사 보고서 자동 생성 및 다운로드

## Sample Screenshot

![검사 결과 샘플 화면](img/results.png)

## Architecture

```
사용자 (HTTPS) → CloudFront → ALB → ECS Fargate (Streamlit)
                                         │
                          ┌──────────────┼──────────────┐
                          │              │              │
                       S3 (videos)  DynamoDB      Amazon Bedrock
                                    (results)    (Pegasus 1.2)
```

- **App**: Streamlit (단일 ECS Fargate 컨테이너, `st.session_state`로 결과 유지)
- **Video Analysis**: Amazon Bedrock → TwelveLabs Pegasus 1.2 (S3 URI, Structured Output)
- **Storage**: S3 (videos, 7일 lifecycle) + DynamoDB (results, 30일 TTL)
- **CDN**: CloudFront (HTTPS, ALB는 CloudFront IP만 허용)
- **Auth**: IAM Role (API Key 불필요)
- **IaC**: AWS CDK (Python, 4 stacks)

## Safety Policy Categories (5)

| # | Category | Detection |
|---|---|---|
| 1 | Rough Handling / Throwing | 택배 던지기, 과도한 충격, 부주의한 적재/하역 |
| 2 | Safety Gear Violation | 안전모, 반사조끼, 안전화, 장갑 — 1개라도 미착용 시 위반 |
| 3 | Conveyor / Equipment Misuse | 컨베이어 위 올라가기, 장비 오용, 안전거리 미확보 |
| 4 | Package Damage / Spillage | 파손된 박스, 내용물 유출, 테이프 풀림 |
| 5 | Blocked Pathway / Fire Hazard | 통로 쓰레기/적재물 방치, 소화기 접근 차단, 비상구 막힘 |

## Severity & Decision

| 심각도 | 의미 |
|---|---|
| **NONE** | 문제 없음 — 완벽히 규정 준수 |
| **LOW** | 경미한 문제 (예: 작은 쓰레기) |
| **MEDIUM** | 주의 필요 (예: 통로 쓰레기, PPE 1개 미착용) |
| **HIGH** | 즉시 조치 필요 (예: 택배 던지기, 비상구 차단) |

| 판정 | 조건 |
|---|---|
| **PASS** | 모든 카테고리 NONE |
| **WARNING** | LOW 또는 MEDIUM 존재 |
| **VIOLATION** | HIGH 존재 |

## Operational Compliance Score (운영 규정 준수 점수)

기본 **100점**에서 위반 심각도별 감점하여 **서버 사이드**에서 산정 (AI 모델 의존 제거):

| 심각도 | 감점 |
|---|---|
| NONE | 0점 |
| LOW | -5점 |
| MEDIUM | -15점 |
| HIGH | -30점 |

점수 구간별 판정 정합성 보장:

| 점수 구간 | 판정 | 라벨 |
|---|---|---|
| 90~100 | PASS | COMPLIANT |
| 60~89 | WARNING | COMPLIANT |
| 40~59 | WARNING | NON-COMPLIANT |
| 0~39 | VIOLATION | NON-COMPLIANT |

## Audit Report (감사 보고서)

분석 완료 후 관리당국 제출용 정형 감사 보고서를 자동 생성합니다.

**보고서 구성 (8개 섹션):**

| # | 섹션 | 내용 |
|---|---|---|
| 1 | 검사 개요 | 검사 방법, 기준 법규, 검사 항목 |
| 2 | 현장 상황 요약 | AI가 분석한 현장 설명 |
| 3 | 검사 결과 요약 | 최종 판정, 규정 준수 점수, 위반 수, 조치 수준 |
| 4 | 규정 준수 분석 | AI의 준수 여부 분석 근거 |
| 5 | 세부 검사 결과 | 5개 카테고리별 심각도, 증거(타임스탬프) |
| 6 | 시정 조치 권고 | 심각도별 조치 기한 (HIGH: 즉시, MEDIUM: 14일, LOW: 자체 개선) |
| 7 | 종합 의견 | 판정 근거 종합 서술 |
| 8 | 서명 | 검사자/관리자 서명란 |

**사용 방법:**
1. 영상 분석 완료 후 "감사 보고서 생성" 섹션에서 검사자 성명, 시설명 입력
2. "감사 보고서 생성" 버튼 클릭 → 미리보기 확인
3. "보고서 다운로드 (.txt)" 버튼으로 텍스트 파일 저장

## Pipeline

```
Video Upload (Streamlit)
  → S3 저장
  → Bedrock InvokeModel (S3 URI, responseFormat.jsonSchema)
  → 구조화 JSON 응답
  → 서버 사이드 점수 산정
  → DynamoDB 저장
  → UI 표시 (한국어)
  → 감사 보고서 생성/다운로드
```

기존 TwelveLabs Direct API 방식 대비:
- 인덱싱 단계 제거 (수 분 대기 → 즉시 분석)
- API Key 불필요 (Secrets Manager → IAM Role)
- Structured Output (`responseFormat.jsonSchema`) 지원

## Deploy to AWS

```bash
cd cdk
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
npx aws-cdk bootstrap
npx aws-cdk deploy --all
```

## Deployed Environment

| Resource | Value |
|---|---|
| CloudFront URL | `https://d1gyncxf4k6ynh.cloudfront.net` |
| Region | us-east-1 |
| Bedrock Model | `twelvelabs.pegasus-1-2-v1:0` |
| CDK Stacks | LogisticsNetwork, LogisticsStorage, LogisticsCompute, LogisticsCdn |

## Project Structure

```
bedrock-video-compliance/
├── app/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── streamlit_app.py          # Streamlit UI + 감사 보고서 생성 + 점수 산정
│   ├── config.py                 # Settings (model_id, region, etc.)
│   ├── models.py                 # Pydantic models (SafetyResult, etc.)
│   ├── bedrock_client.py         # Bedrock InvokeModel (Pegasus 1.2) + 프롬프트
│   └── storage.py                # S3 + DynamoDB
├── cdk/
│   ├── app.py
│   ├── cdk.json
│   ├── requirements.txt
│   └── stacks/
│       ├── network_stack.py      # VPC, Subnets, NAT
│       ├── storage_stack.py      # S3 + DynamoDB
│       ├── compute_stack.py      # ECS Fargate + Bedrock IAM
│       └── cdn_stack.py          # CloudFront
├── SOLUTION_PLAN.md
└── README.md
```

## Tech Stack

| Layer | Technology |
|---|---|
| IaC | AWS CDK (Python) |
| Compute | ECS Fargate (1 vCPU, 4GB, auto-scaling 1~5) |
| UI + Backend | Streamlit (session_state) |
| Video Analysis | Amazon Bedrock → TwelveLabs Pegasus 1.2 |
| Storage | S3 (videos, 7일 lifecycle) + DynamoDB (results, 30일 TTL) |
| CDN | CloudFront (HTTPS, ALB origin restriction) |
| Auth | IAM (zero secrets) |
| Output | 한국어 UI + 정형 감사 보고서 (.txt) |
