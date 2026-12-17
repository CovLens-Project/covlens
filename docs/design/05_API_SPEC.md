# 05. API 명세

작성 2026-12-16 · 2단계 산출물, 3단계 리뷰 반영. `web`(Next.js)과 `api`(FastAPI) 사이의 REST 계약이다. 정식 계약은 FastAPI가 만드는 OpenAPI 문서(`packages/contracts/openapi.json`)이고, 이 문서는 그 설계 원칙과 엔드포인트 목록이다. 이름은 [04 데이터 모델](04_DATA_MODEL.md)을 따른다. 화면 ID는 [docs/planning/09_WIREFRAMES.md](../planning/09_WIREFRAMES.md)를 따른다.

우선순위 칸의 **P1**은 시연 장면(CASE-1~3)에 꼭 필요한 것이고 먼저 만든다. **P2**는 화면 기획서에는 있지만 시연 흐름에 없어도 되는 것이고 P1이 끝난 뒤 만든다.

## 1. 공통 규칙

| 항목 | 규칙 |
| --- | --- |
| 기본 경로 | `https://{api-domain}/v1` |
| 형식 | JSON, UTF-8. 날짜는 ISO 8601(`2025-12-31`), 시각은 UTC(`2025-12-31T00:00:00Z`) |
| 인증 | `Authorization: Bearer {JWT}`. `/v1/auth/login`과 `/v1/health`만 예외 |
| 권한 | `operator`·`reviewer`. 검토자는 운용역 권한을 모두 갖는다 |
| 목록 | `?limit=100&offset=0`. 응답 `{items, total}`. 시연 규모라 커서 방식은 쓰지 않는다 |
| 오류 | `{"error": {"code": "RUN_ALREADY_ACTIVE", "message": "…", "details": {…}}}` + 알맞은 HTTP 상태 |
| 모의 표시 | 실행·문서·판정·보고서 응답 객체는 모두 `is_mock`을 갖는다(SR-34) |
| 근거 | 근거 목록 `evidence`의 항목은 종류별 형식을 갖는다(아래) |
| 코드 값 | 판정·표지·상태는 영어 코드로 주고받고, 화면이 한국어 라벨로 바꾼다. 라벨 사전은 `packages/contracts/labels.ko.json` |

근거 형식:

```jsonc
{"kind": "clause", "evidence_id": "clause:…:SC4", "document_title": "VL-10 …", "version_label": "2025-07-11",
 "clause_no": "SC4", "page": 37, "excerpt": "…", "translation_ko": "…", "source_url": "https://…",
 "bbox": [x0, y0, x1, y1], "page_image_url": "https://…(5분 서명, redistributable 문서만)"}
{"kind": "document", "evidence_id": "doc:…", "document_title": "MOCK_vl_allowed_outage_specification_OUT-2025-02.pdf", "role": "approval", "is_mock": true}
{"kind": "model_cell", "evidence_id": "cell:…", "sheet": "Assumptions", "cell": "C8", "value": 0.95, "model_version": "v1.0", "is_mock": true}
{"kind": "actual_row", "evidence_id": "row:…", "document_title": "MOCK_vl_outage_log.csv", "row": 3, "is_mock": true}
{"kind": "calc", "evidence_id": "calc:…", "formula_id": "vl.availability.v1", "result": 0.8671}
```

`redistributable`이 거짓인 문서(CENACE 원본, `_LOCAL_ONLY`)는 `page_image_url` 없이 발췌와 공식 출처 링크만 준다(C-04).

## 2. 엔드포인트

### 2.1 인증과 공통

| 메서드 · 경로 | 권한 | 우선 | 설명 | 화면 |
| --- | --- | --- | --- | --- |
| `POST /auth/login` | 없음 | P1 | `{email, password}` → `{token, user}` | 01 |
| `GET /me` | 모두 | P1 | 현재 사용자 | 공통 셸 |
| `GET /health` | 없음 | P1 | DB 연결·큐 지연 확인 | 배포 확인 |
| `GET /dashboard` | 모두 | P2 | 지표 카드, 점검 현황, 우선 확인할 일(검토 대기, 보완 대기, 발행 대기). 알림을 대신한다 | 02 |

### 2.2 사업과 문서

| 메서드 · 경로 | 권한 | 우선 | 설명 | 화면 |
| --- | --- | --- | --- | --- |
| `GET /projects` | 모두 | P1 | 사업 목록과 최근 점검 요약 | 03 |
| `GET /projects/{pid}` | 모두 | P1 | 개요, 설정(자동 발행 정책 포함) | 04, 55 |
| `PATCH /projects/{pid}` | reviewer | P2 | `auto_publish` 변경 | 05 |
| `GET /projects/{pid}/documents?folder&q` | 모두 | P1 | 폴더별 문서와 최신 판 | 06, 07-x |
| `POST /uploads` | operator | P1 | `{project_id, filename, size, mime}` → `{upload_id, url, headers, expires_at}` 서명 PUT URL | 08, 62 |
| `POST /projects/{pid}/documents` | operator | P1 | 업로드 완료 후 등록. `{upload_id, document_id?, role, folder, title, version_label, valid_from, valid_to, language, is_mock, redistributable, note}` → 문서 판 | 08 |
| `GET /documents/{did}` | 모두 | P1 | 판 목록, 처리 상태, 출처 링크 | 09 |
| `GET /document-versions/{vid}/clauses?q&page` | 모두 | P1 | 조항 목록(원문 발췌, 국문과 번역 상태 `translation.status`, 쪽, 라벨, 교차참조 표시). 원본 파일은 내주지 않는다 | 09, 16 |
| `POST /clauses/{cid}/translation` | 운용역·검토자 | P2 | 번역이 `failed`·`check_failed`인 조항의 번역을 다시 요청(작업 큐) | 09 |
| `GET /document-versions/{vid}/pages/{n}` | 모두 | P1 | 재배포 가능 문서의 쪽 이미지 서명 URL과 근거 위치. 그 밖의 문서는 403 | 16 |
| `GET /documents/{did}/compare?from&to` | 모두 | P2 | 판 비교(조항 본문 해시 기준 추가·삭제·수정) | 10 |
| `PATCH /documents/{did}` · `PATCH /document-versions/{vid}` | operator | P2 | 제목·폴더·유효일·비고 수정 | 11, 60 |
| `DELETE /document-versions/{vid}` | operator | P2 | 어떤 실행에도 고정되지 않은 판만 삭제. 고정된 판은 409 | 61 |
| `POST /document-versions/{vid}/ingest:retry` | operator | P2 | 처리 실패 재시도(실패 상세는 `GET /documents/{did}`에 포함) | 12 |

### 2.3 규칙·매핑

| 메서드 · 경로 | 권한 | 우선 | 설명 | 화면 |
| --- | --- | --- | --- | --- |
| `GET /projects/{pid}/rules?status` | 모두 | P1 | 자리별 최신 규칙 버전, 상태, 승인 기록 | 13, 14, 56 |
| `GET /rule-versions/{rvid}` | 모두 | P1 | 조건 항목, 원문과 국문, 근거, 해석 후보 | 15 |
| `GET /projects/{pid}/mappings` | 모두 | P1 | 모델 매핑 목록 | 17 |
| `GET /mappings/{mid}` | 모두 | P2 | 시트·칸, 수식 추적, 정의 차이 메모, `used_by`(이 지표를 쓰는 규칙: slot별 최신 버전) | 18, 19 |
| `GET /projects/{pid}/alert-policy` | 모두 | P2 | 경보 정책(저장소 YAML, 읽기 전용) | 20 |
| `GET /projects/{pid}/actuals?metric&from&to&bucket=month` | 모두 | P2 | 실적 시계열(`bucket=month`면 월별 집계)·정전 이벤트 | 21 |

규칙·매핑의 승인은 실행 검토에서만 한다. 승인 근거가 항상 특정 실행의 판정과 묶이게 하기 위해서다.

### 2.4 점검 실행

| 메서드 · 경로 | 권한 | 우선 | 설명 | 화면 |
| --- | --- | --- | --- | --- |
| `GET /runs?project_id&status` | 모두 | P1 | 분기별 점검 목록 | 27 |
| `POST /runs:preview` | operator | P1 | 접수 전 미리보기. `{project_id, period, reference_date, mode, apply_mock_defaults}` → 선택될 판, 제외 판과 사유, 결측 목록, 판 충돌 | 28, 29, 68 |
| `POST /runs` | operator | P1 | 접수. 같은 입력. 같은 사업·실행 방식·기간의 활성 실행이 있으면 `200 {run, existing: true}`, 새로 만들면 `201` | 29 |
| `GET /runs/{rid}` | 모두 | P1 | 실행 요약, 노드별 상태(`steps`), 멈춘 지점, 판정 집계, 고정 입력과 제외 판. 진행 화면이 2초마다 부른다 | 30 |
| `POST /runs/{rid}:retry` | operator | P2 | `failed` 실행을 마지막 체크포인트부터 재개 | 64 |
| `GET /runs/{rid}/findings?input_set_id&type&state` | 모두 | P1 | 판정표 행. 기본은 현재 회차, `input_set_id`로 이전 회차 | 31, 39, 57, 65 |
| `GET /findings/{fid}` | 모두 | P1 | 판정 상세: 정합성·준수·괴리, 계산 기록(산식, 입력과 출처, 결과), 근거, 원인 분석, 해석별 결과 | 32, 40 |
| `GET /runs/{rid}/coverage` | 모두 | P2 | 커버리지 리포트 | 30 |
| `GET /runs/{rid}/market-snapshots` | 모두 | P2 | Elexon 참고 지표 요약과 출처 표기 | 40 |

`steps` 형식: `[{node: "index_clauses", label: "조항 색인", stage: 1, status: "done", started_at, ended_at, summary: {work: 3, reuse: 8, clauses: 214}}]`. 노드 이름은 [03 2절](03_AGENT_GRAPH.md#2-그래프-구조)과 같고, `stage`는 기획서의 3단계 에이전트 번호다.

### 2.5 체크리스트와 검토

| 메서드 · 경로 | 권한 | 우선 | 설명 | 화면 |
| --- | --- | --- | --- | --- |
| `GET /runs/{rid}/checklist` | 모두 | P1 | 항목별 확인 상태 | 33, 41 |
| `PUT /runs/{rid}/checklist/{fid}` | reviewer | P1 | `{status: agreed·disagreed, note}`. `note`는 둘 다 필수(SR-33) | 33, 67 |
| `GET /runs/{rid}/review` | 모두 | P1 | 결정 요청 목록(무엇을, 왜, 선택지, 근거, 영향, 해석별 미리보기)과 잠금 여부. 체크리스트가 모두 확인되기 전에는 `locked: true` | 34, 42 |
| `POST /runs/{rid}/decisions` | reviewer | P1 | 결정 묶음 제출. 아래 참고 | 42, 43, 44, 37, 59 |
| `POST /runs/{rid}:resume-after-supplement` | operator | P1 | `waiting_supplement` 실행을 보완 자료 등록 뒤 01부터 재개 | 38, 63 |

`POST /runs/{rid}/decisions` 입력은 `{decisions: [{request_id?, action, reason, payload}]}`다. `reason`이 비면 422. 실행이 `waiting_review`가 아니거나 체크리스트가 잠겨 있으면 409. `action`별 처리:

| action | 대상 | payload | 결과 |
| --- | --- | --- | --- |
| `approve` | 규칙, 매핑, 해석(`{interpretation: "A"}`), 판 충돌(`{document_version_id}`) | 선택 값 | 해석 선택은 규칙 재계산, 판 충돌은 01 재개 |
| `revise` | 규칙 | 고친 칸(`threshold`, `deductions`, `formula_id` 등) | 03부터 재계산 |
| `reject` | 규칙, 매핑 | 없음 | 해당 항목 `판단 불가`(규칙 반려) |
| `supplement` | 실행 | `{requested_items: [...]}` | 실행이 `waiting_supplement`. 재개 작업을 넣지 않는다 |
| `reject_run` | 실행 | 없음 | 발행 없이 종료(`rejected`) |

응답은 `202 {route, status}`다. 경로를 정하는 규칙은 [03 2.3](03_AGENT_GRAPH.md#23-사람-검토와-재개-human_review).

### 2.6 보고서와 발행

| 메서드 · 경로 | 권한 | 우선 | 설명 | 화면 |
| --- | --- | --- | --- | --- |
| `GET /runs/{rid}/report-draft` | 모두 | P1 | 초안(문장, 근거)과 검증 결과 | 35 |
| `PUT /runs/{rid}/report-draft` | reviewer | P1 | `waiting_publish`일 때 편집 저장. 저장할 때 검증을 다시 돌린다 | 36 |
| `POST /runs/{rid}:publish` | reviewer | P1 | `waiting_publish` 실행을 발행으로 재개. 본문 `{comment?, follow_ups: [{item, owner?, due?}]}`(담당자 검토 의견·후속 조치, 모두 선택이라 `{}` 가능). 검증 실패 항목이 있으면 409와 목록 | 45, 46 |
| `POST /runs/{rid}:reject` | reviewer | P1 | `waiting_publish`·`waiting_supplement` 실행을 발행 없이 끝낸다(`rejected`). 본문 `{reason}` 필수(공백만이면 422 `REASON_REQUIRED`). 다른 상태는 409 `RUN_NOT_CLOSABLE`. 그래프는 재개하지 않는다(D-57) | 45 |
| `GET /reports?project_id&published` | 모두 | P1 | 보고서 목록(미발행 초안 포함) | 26, 66 |
| `GET /publications/{pubid}` | 모두 | P1 | 발행본(판정표, 원인 분석 보고서, Watchlist 제안, 질의서 초안) | 47 |
| `GET /follow-ups` · `PATCH /follow-ups/{id}` | 모두 · reviewer | P2 | 후속 조치 | 51, 52 |

자동 발행(SR-23)은 그래프가 `review_gate`와 `publish_gate`를 그냥 지나가는 경로라 API 호출이 없다. 발행본의 `published_by`가 `auto`로 남는다.

### 2.7 이력과 감사

| 메서드 · 경로 | 권한 | 우선 | 설명 | 화면 |
| --- | --- | --- | --- | --- |
| `GET /history?project_id&from&to` | 모두 | P1 | 실행·검토·발행 이력 | 25, 48 |
| `GET /runs/{rid}/audit` | 모두 | P1 | 감사 이벤트, 회차별 고정 입력, 규칙 버전, LLM 호출 요약, 이전·다음 실행 연결 | 49, 50 |

## 3. 업로드 흐름

```text
web                         api                                S3
 │ POST /uploads ──────────▶ │ 크기·형식 확인, uploads 기록,    │
 │                           │ 서명 URL 발급 ──────────────────▶ │
 │ ◀──────── url, upload_id  │                                   │
 │ PUT url (파일 본문) ─────────────────────────────────────────▶ │
 │ POST /projects/{pid}/documents ─▶ │ HEAD로 객체 확인, 판 등록  │
 │ ◀────────── 문서 판 (ingest_status: queued) │ jobs(document.ingest)
 │ GET /documents/{did} 폴링 ─▶ │ ingest_status: done · failed     │
```

허용 형식: PDF, DOCX, XLSX, XLSM(매크로는 실행하지 않음), CSV, JSON, ZIP(ZIP은 저장만 하고 풀어서 처리하지 않는다. 필요한 파일은 풀어서 따로 올린다). 최대 100MB.

## 4. 주요 응답 형태

```jsonc
// GET /runs/{rid}
{
  "id": "…", "run_no": "VL-R2", "project": {"id": "…", "code": "VL", "name": "Viking Link"},
  "mode": "mock", "apply_mock_defaults": true, "is_mock": true,
  "period": {"start": "2025-04-01", "end": "2026-03-31", "tz": "UTC"},   // 규제 연도(relevant year), CASE-2
  "reference_date": "2025-12-31",
  "status": "waiting_review", "current_node": "human_review", "input_set_id": "…",
  "steps": [{"node": "intake", "label": "접수", "stage": 1, "status": "done"}, "…"],
  "counts": {"normal": 0, "caution": 1, "suspected_breach": 0, "undeterminable": 1, "human_check": 1, "pending_approval": 2},
  "inputs": [{"role": "license", "title": "VL-10 …", "version_label": "2025-07-11", "is_mock": false, "sha256": "…"}],
  "exclusions": [{"title": "VL-03 …", "reason": "not_valid_on_reference_date"}],
  "missing": [], "warnings": [{"code": "market_unavailable", "message": "…"}],
  "parent_run_id": null
}
```

```jsonc
// GET /findings/{fid} 의 일부 (CASE-2 가용률)
{
  "verdict": "caution", "reason_codes": ["MODEL_MISMATCH", "BELOW_TARGET"],
  "flags": ["pending_approval", "provisional", "mock"],
  "consistency": {"result": "mismatch", "model_value": 0.95, "contract_value": 0.934},
  "compliance": {
    "value": 0.8671, "threshold": 0.80, "margin": {"value": 823480, "unit": "MWh"},
    "calc": {"formula_id": "vl.availability.v1",
             "inputs": [{"name": "IO", "value": 1631000, "unit": "MWh", "evidence_id": "row:…"}],
             "result": 0.8671}
  },
  "deviation": {"value": -1017380, "unit": "MWh", "material": true}
}
```

판정과 표지 코드의 한국어 라벨: `normal` 정상, `caution` 주의, `suspected_breach` 위반 의심, `undeterminable` 판단 불가, `human_check` 사람 확인, `pending_approval` 승인 대기, `provisional` 잠정, `mock` 모의. `원인 미확정`은 원인 분석 응답의 `unexplained: true`로 온다.
