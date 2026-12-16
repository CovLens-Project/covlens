# 02. 전체 아키텍처

작성 2026-12-16 · 2단계 산출물. 요구사항 번호(SR, Q, C)는 [01_REQUIREMENTS.md](01_REQUIREMENTS.md)를 따른다. 에이전트 내부 구조는 [03](03_AGENT_GRAPH.md), 테이블은 [04](04_DATA_MODEL.md), API는 [05](05_API_SPEC.md)에 있다.

## 1. 한눈에 보기

```text
 브라우저 ──HTTPS──▶ Next.js (Vercel)                      화면, 로그인 폼
    │                                                       서버 코드 없음에 가깝게 유지
    │  HTTPS + Bearer 토큰 (REST, JSON)
    ▼
 Caddy (EC2, TLS 종단) ──▶ api  (FastAPI 컨테이너)         요청 검증, 조회, 작업 등록, S3 서명 URL
                         └▶ worker (같은 이미지, 다른 명령)  LangGraph 실행, 색인, LLM 호출, 계산
                                 │            │
                 ┌───────────────┘            └──────────────┐
                 ▼                                           ▼
      RDS PostgreSQL 16 + pgvector                  S3 비공개 버킷
      업무 테이블 · 작업 큐 · 체크포인트 · 벡터         원본 파일 · 고정본 · 스냅샷 · 결과물
                 ▲
 브라우저 ──서명 URL PUT──▶ S3   (대용량 업로드는 Vercel·EC2를 거치지 않는다, C-08)

 worker ──HTTPS──▶ Anthropic API (Haiku 5.5 기본, Sonnet 5.5 승격)
 worker ──HTTPS──▶ Elexon Insights API (Viking Link 참고 지표만, C-03)
```

## 2. 컴포넌트와 경계

| 컴포넌트 | 위치 | 책임 | 하지 않는 일 |
| --- | --- | --- | --- |
| `web` | `frontend`, Vercel | 화면(SR-30~35), 로그인 폼, 상태 조회 폴링, S3 직접 업로드 | 판정·계산, DB 직접 접근, 비밀 키 보관 |
| `api` | `backend` 이미지, EC2 | 인증, 입력 검증, 조회 API, 실행·재개 작업 등록, 서명 URL 발급, 검토 결정 저장 | 그래프 실행, 임베딩 모델 적재, LLM 호출 |
| `worker` | 같은 이미지, EC2 | 작업 큐 소비, LangGraph 실행·재개, 색인·임베딩, LLM 호출, `calc`, Elexon 호출, 결과물 생성 | HTTP 요청 받기 |
| PostgreSQL | RDS | 업무 데이터, 작업 큐, LangGraph 체크포인트, 조항 벡터, 감사 이력 | 파일 원본 보관 |
| S3 | 비공개 버킷 | 업로드 원본, 실행 고정본, Elexon 응답 스냅샷, 발행 결과물 | 공개 배포(모든 객체 비공개, C-04) |

`api`와 `worker`는 한 Python 패키지(`covlens`)를 공유하고 같은 Docker 이미지에서 실행 명령만 다르다. 둘 사이의 통신은 DB의 작업 큐 하나다. 이렇게 하면 `api`가 재시작돼도 실행은 끊기지 않고, `worker`가 죽어도 체크포인트에서 이어 간다(Q-05).

### 버린 대안

| 대안 | 버린 이유 |
| --- | --- |
| Celery·Redis·SQS 같은 별도 큐 | 실행이 시간당 몇 건이다. 큐 테이블과 `FOR UPDATE SKIP LOCKED`로 충분하고 관리할 서비스가 하나 줄어든다. |
| Next.js 서버(BFF)가 백엔드를 대신 호출 | 화면마다 프록시 코드가 두 벌 생긴다. 시연 규모에서는 브라우저가 API를 직접 부르고 CORS를 허용 도메인으로 좁히는 편이 단순하다. |
| api 안에서 그래프 실행(BackgroundTasks) | 배포·재시작 때 실행이 끊기고, 임베딩 모델(약 2.2GB)이 API 프로세스 메모리를 차지한다. |
| 실시간 알림(WebSocket·SSE) | 실행 진행 화면만 필요하고 몇 분짜리다. 2초 폴링으로 충분하다(SR-31). |
| LangGraph Platform(관리형 서버) | 배포 구성이 EC2·RDS로 정해졌다. 오픈소스 LangGraph + Postgres 체크포인터로 같은 멈춤·재개를 얻는다. |

## 3. 실행 모델

### 3.1 작업 큐

- 테이블 `jobs`(종류, 실행 ID, 입력 JSON, 상태, 시도 횟수, 잠금 시각, 오류)를 큐로 쓴다. 상세는 [04](04_DATA_MODEL.md).
- 작업 종류는 셋이다: `run.start`(새 실행), `run.resume`(검토 결정 뒤 재개), `document.ingest`(업로드 직후 해시·텍스트 추출·색인 미리 하기).
- `worker`는 `SELECT … FOR UPDATE SKIP LOCKED`로 한 건씩 가져온다. 동시 실행 수는 설정값 `WORKER_CONCURRENCY`(기본 2)다.
- 시도 3회 실패하면 `failed`로 두고 실행 상태를 `실행 실패`로 바꾼다(화면 64 "다시 실행"이 새 `run.resume` 작업을 만든다).
- 같은 사업·기간에 활성 실행이 있으면 `api`가 새 실행을 만들지 않고 기존 실행 ID를 돌려준다(SR-02). DB 부분 유일 색인으로 보장한다.

### 3.2 멈춤과 재개

- 그래프는 LangGraph `interrupt()`로 사람 검토에서 멈춘다. 체크포인트는 `AsyncPostgresSaver`로 RDS에 저장한다. `thread_id`는 실행 ID다.
- 멈춤 지점은 둘이다. `human_review`(규칙·매핑·해석·판 충돌 결정)와 `publish_gate`(초안 확인·편집 뒤 발행). 자동 발행 조건이면 둘 다 그냥 지나간다(SR-23).
- 화면에서 검토 결정을 저장하면 `api`가 결정을 DB에 기록하고 `run.resume` 작업을 넣는다. `worker`가 `Command(resume=결정 묶음)`으로 그래프를 이어 간다(SR-22).
- 재개 경로(승인 → 06, 규칙 수정·해석 선택 → 03, 자료 보완 → 01, 반려 → 종료)는 그래프의 조건 엣지가 결정 묶음을 보고 고른다. 자료 보완 결정은 바로 재개하지 않는다. 실행을 `waiting_supplement`로 두고, 보완 자료를 등록한 뒤 `:resume-after-supplement`가 재개 작업을 넣는다. 같은 실행 안에서 01로 돌아가 새 고정본(`input_set_id`)을 만들고, 판정·계산 행은 회차(`input_set_id`)별로 남으므로 보완 전 결과(예: 80.96%)도 지워지지 않는다(SR-35).
- 노드는 다시 실행돼도 결과가 같도록 만든다. 외부 효과(S3 쓰기, 발행)는 실행 ID와 단계 키로 멱등 처리한다. 멱등 키는 `(run_id, input_set_id, node)`다. 발행은 `publications` 유일 키로 중복을 막는다(Q-05).

### 3.3 상태 조회

화면은 `GET /runs/{id}`를 2초마다 부른다. 응답에는 노드별 상태(대기·진행·완료·실패·건너뜀·멈춤, `04`의 `run_steps.status`와 같다)와 노드가 속한 에이전트 단계(1 조항 추출·규칙화, 2 판정, 3 원인 분석·보고), 현재 멈춘 지점, 판정 집계가 들어 있다. `worker`는 노드가 시작·끝날 때마다 `run_steps` 테이블을 갱신한다. 체크포인트를 화면용으로 직접 읽지 않는다(체크포인트 형식은 LangGraph 내부 사항이라 바뀔 수 있다).

## 4. 데이터 흐름

### 4.1 문서 등록 (SR-01, SR-06)

1. 화면이 `POST /uploads`로 서명 URL을 받는다. 키는 `uploads/{project_code}/{upload_id}/{파일명}`이고 `uploads` 테이블에 발급 기록을 남긴다.
2. 브라우저가 S3에 바로 PUT 한다(최대 100MB, 서명 15분).
3. 화면이 `POST /documents`로 메타데이터(종류, 판, 유효 기간, 언어, 실제/가상)를 등록한다.
4. `api`가 `document.ingest` 작업을 넣는다. `worker`가 SHA-256을 계산하고, 같은 해시가 있으면 텍스트·색인을 재사용하고, 없으면 텍스트 추출·조항 분할·임베딩까지 미리 한다. 실행 때 2a도 같은 함수를 부르므로 이미 처리된 파일은 재사용으로 바로 끝나고, `run_steps.summary`에 새로 처리한 건수와 재사용 건수가 남는다(흐름 상세판의 work·reuse). LLM이 필요한 조항 유형 분류는 실행 안에서만 한다.

### 4.2 점검 실행

```text
POST /runs ─▶ jobs(run.start) ─▶ worker: 01 접수 → 02(2a·2b·2c 병렬) → 03 → 04 → (05) → 검토 필요?
                                     │                                               │
                                     └─ run_steps, findings, rules, llm_calls 기록 ──┘
검토 필요 ─▶ interrupt, runs.status = 검토 대기 ─▶ 화면 체크리스트·검토
POST /runs/{id}/decisions ─▶ jobs(run.resume) ─▶ worker: 06 초안 → publish_gate(멈춤) 또는 03 복귀 또는 종료
자료 보완 결정 ─▶ waiting_supplement ─▶ 자료 등록 ─▶ POST /runs/{id}:resume-after-supplement ─▶ 01 복귀
POST /runs/{id}:publish ─▶ jobs(run.resume) ─▶ worker: publish
```

판정에 쓰인 모든 값은 DB 행(판정, 계산 기록, 규칙 버전, 입력 고정본)으로 남는다. 판정표 화면과 보고서는 이 행을 읽고, 체크포인트를 읽지 않는다.

### 4.3 고정본 (SR-05)

접수 단계에서 실행에 쓰는 파일마다 `run_inputs` 행(문서 판 ID, SHA-256, S3 키)을 만든다. S3 원본 키는 덮어쓰지 않고 새 업로드는 새 키를 쓴다. 그래서 고정본은 별도 복사 없이 키와 해시만 기록하면 된다. 실행 중 같은 문서에 새 판이 올라와도 실행은 기록된 키로 끝까지 간다.

## 5. LLM 연동

| 항목 | 결정 |
| --- | --- |
| 호출 경로 | Anthropic API 직접(열린 질문 OQ-04 가정). 공식 Python SDK `anthropic`. Bedrock으로 바꿔도 `covlens.llm` 모듈 하나만 고친다. |
| 기본 모델 | `claude-haiku-5-5`. 조항 유형 분류, 셀 매핑 제안, 규칙 추출, 가설·질문, 의견서 문단 |
| 승격 모델 | `claude-sonnet-5-5`. 규칙 추출 2회 실패, 조항 충돌, 해석 비교(SR-17) |
| 출력 형식 | 모든 호출이 Pydantic 모델을 구조화 출력(`client.messages.parse`)으로 받는다. 자유 문장을 파싱하지 않는다. |
| 입력 범위 | 조항 단위 묶음, 행 이름·라벨만(Q-04). 원문 전체, 모델 값 전체는 보내지 않는다. |
| 숫자 | LLM이 낸 숫자는 판정에 쓰지 않는다. 규칙의 기준값은 원문 인용 위치에서 코드가 다시 읽어 비교한다(SR-17 검증). |
| 기록 | 모든 호출을 `llm_calls`(실행 ID, 노드, 실제 응답 모델, 프롬프트 버전, 입력·출력 토큰, 캐시 토큰, 지연, 결과 상태)에 남긴다(Q-06). |
| 비용 | 실행당 비용은 `llm_calls` 합계로 구한다. 설정값 `LLM_BUDGET_USD_PER_RUN`(기본 2달러)을 넘으면 경고만 남기고 막지 않는다. 막으면 같은 입력의 판정표가 달라지기 때문이다. |

호출 세부 규약(effort, 프롬프트 캐싱, 거절·오류 처리)은 [03 6절](03_AGENT_GRAPH.md#6-llm-호출-규약)에 있다.

## 6. 임베딩과 검색

- 모델은 bge-m3 ONNX(fp32 약 2.2GB)를 `worker`만 메모리에 올린다. `api`는 의미 검색을 하지 않는다. 화면의 문서 검색은 제목·조 번호 키워드 검색만 쓴다.
- 모델 파일은 이미지에 넣지 않는다. EC2의 EBS 경로 `/opt/covlens/models/bge-m3`에 한 번 내려받고 컨테이너에 읽기 전용으로 붙인다. CI와 로컬 테스트는 같은 인터페이스의 가짜 임베더(고정 해시 벡터)를 쓴다.
- 벡터는 1024차원, `clause_chunks.embedding vector(1024)`. 조항이 사업당 수천 개라 근사 색인 없이 정확 검색으로 시작한다(느려지면 HNSW 추가). 키워드 검색은 PostgreSQL 전문 검색(`tsvector`, `simple` 사전)과 조 번호·숫자 정확 일치를 함께 쓴다. 두 결과를 RRF로 합친다(SR-13).
- 조항 수는 사업당 수천 개 수준이라 RDS 한 대로 충분하다.

## 7. 배포 구성

| 대상 | 구성 | 비고 |
| --- | --- | --- |
| 프론트엔드 | Vercel 프로젝트(루트 `frontend`). 운영은 `main`, 미리보기는 PR마다 | `NEXT_PUBLIC_API_BASE_URL`만 넣는다(백엔드 연결 전에는 `NEXT_PUBLIC_API_MOCKING=enabled`, D-25). 비밀 값 없음 |
| 백엔드 | EC2 한 대(서울 리전, 2 vCPU · 8GB 이상, 예: t3.large, C-09), Docker Compose로 `caddy`·`api`·`worker` 실행 | Caddy가 Let's Encrypt 인증서를 자동 발급해 TLS를 종단한다(C-10) |
| DB | RDS PostgreSQL 16, 단일 AZ, `db.t4g.small`, `vector` 확장 | 퍼블릭 접근 끔. EC2 보안 그룹에서만 5432 허용 |
| 파일 | S3 버킷 하나, 퍼블릭 차단, SSE-S3 암호화. 키를 덮어쓰지 않으므로 버전 관리는 켜지 않는다 | CORS는 Vercel 운영 도메인과 미리보기 도메인의 PUT만 허용 |
| 이미지 저장소 | ECR | |
| 비밀 값 | SSM Parameter Store(SecureString): `ANTHROPIC_API_KEY`, `DATABASE_URL`, `JWT_SECRET` | EC2 인스턴스 역할로 읽고 컨테이너 시작 때 환경 변수로 넣는다 |
| CI/CD | GitHub Actions. PR은 검사만, `main`은 이미지 빌드 → ECR 푸시 → SSM Run Command로 EC2에서 `migrate` 후 `compose up -d` | GitHub OIDC로 AWS 역할을 받는다. 장기 AWS 키를 저장소에 두지 않는다 |

기반 구축(EC2·RDS·S3·ECR·OIDC·SSM·Caddy)에는 하루 상한을 둔다. 넘으면 단순한 방법(GitHub Actions 비밀 값의 배포 키로 SSH 배포, EC2의 `.env` 파일)으로 내려가고 나중에 바꾼다. EC2에서 RDS·S3·SSM·ECR 접근은 인스턴스 역할 하나로 한다. SSH 포트는 열지 않고 SSM Session Manager로 접속한다. 보안 그룹 인바운드는 443(과 인증서 발급용 80)만 연다.

로컬 개발은 Docker Compose로 `postgres`(pgvector 이미지), `minio`(S3 대용), `api`, `worker`를 띄우고 `web`은 `pnpm dev`로 돌린다. 상세는 08에 적는다.

## 8. 보안과 자료 보호

| 주제 | 결정 |
| --- | --- |
| 인증 | 시연 계정(운용역, 검토자)을 시드로 만든다(열린 질문 OQ-05 가정). `POST /auth/login`이 이메일·비밀번호(argon2 해시)를 확인하고 12시간짜리 JWT를 준다. 화면은 토큰을 메모리와 `sessionStorage`에 둔다. |
| 권한 | 역할 두 개. 운용역은 자료 등록·점검 접수, 검토자는 그 밖에 승인·반려·발행. API 의존성 하나(`require_role`)로 검사한다. |
| CORS | 허용 출처를 설정값으로 고정(운영 도메인, Vercel 미리보기 패턴, `localhost:3000`). |
| 원본 파일 | 원본 파일 다운로드 API는 만들지 않는다. 근거는 문서 판의 `redistributable` 값으로 나눠 보여준다. 재배포 가능한 문서(Ofgem 공개 원문, MOCK 문서)는 해당 쪽을 이미지로 렌더링하고 근거 위치를 칠해 5분짜리 서명 URL로 보여준다(기획서 "조·항·쪽 스냅샷 1:1"). 재배포 조건을 확인하지 못한 문서(CENACE 원본, `_LOCAL_ONLY`)는 조항 발췌, 쪽 번호, 공식 출처 링크만 보여준다(C-04). |
| 저장소 | Git에 `dataset/demo/sources/`와 `_LOCAL_ONLY` 자료를 넣지 않는다. 모의 자료(`MOCK_`)와 CASE JSON은 테스트 고정값으로 넣는다. 시연 원문은 시드 스크립트가 로컬 경로에서 S3로 올린다. |
| LLM 전송 범위 | 5절 입력 범위. `llm_calls`에는 프롬프트 원문 대신 해시와 근거 ID 목록을 남긴다. |
| 모의 표시 | 문서는 `document_versions.is_mock`, 실행은 `runs.mode`, 승인은 `approvals.scope`로 구분한다. 모의 실행 결과를 렌더링하는 모든 API 응답에 `is_mock`을 넣고, 06 발행 검증이 모의 표시 누락을 막는다(SR-34, C-05). |

## 9. 코드 구조 (요약)

```text
covlens/
  frontend/                 Next.js (App Router, TypeScript)
  backend/
    src/covlens/
      api/                  FastAPI 라우터, 인증, 스키마(요청·응답)
      worker/               큐 소비 루프, 작업 처리기
      graph/                LangGraph 상태, 노드, 엣지 (03 문서)
      tools/                search_clauses, get_clause, get_model_cell, query_actuals, calc, rules_memory, fetch_market_prices
      ingest/               텍스트 추출, 조항 분할, 엑셀 읽기, 실적 정규화
      domain/               판정 결정표, 산식 레지스트리, 사업 설정(자리 틀·요인 트리·원인 사전·필수 자료 표)
      llm/                  Anthropic 클라이언트 래퍼, 프롬프트, 호출 기록
      db/                   SQLAlchemy 모델, Alembic 마이그레이션
      storage/              S3 래퍼
    tests/                  단위 테스트, CASE-1~3 골든 테스트
  packages/contracts/       OpenAPI 문서와 생성된 TypeScript 타입
  infra/                    docker-compose(로컬·운영), Caddyfile, EC2 준비 스크립트
  docs/planning/            기획 문서
  docs/design/              이 문서 세트
```

`packages/contracts`는 FastAPI가 내보내는 OpenAPI JSON을 커밋하고, 거기서 `openapi-typescript`로 TS 타입을 생성한다. CI는 커밋된 OpenAPI와 코드에서 새로 뽑은 OpenAPI가 다르면 실패한다. 이렇게 하면 프론트엔드와 백엔드가 계약 하나를 공유한다.

사업별 차이(조항 유형 목록, 자리 틀, 요인 트리, 원인 사전, 필수 자료 표, 산식 ID)는 `domain/projects/{viking_link,at_solar}.yaml` 설정 데이터로 둔다. 새 사업은 설정 파일과 산식만 추가해 붙인다(01 2절 확장성).

## 10. 요구사항 대응표

| 요구사항 | 담당 |
| --- | --- |
| SR-01, SR-06, C-08 | 4.1 문서 등록, S3 서명 URL, `document.ingest` |
| SR-02, SR-05 | 3.1 활성 실행 유일 색인, 4.3 고정본 |
| SR-10~21 | `worker`의 LangGraph 노드(03 문서) |
| SR-22, Q-05 | 3.2 `interrupt` + Postgres 체크포인터 + 멱등 발행 |
| SR-23~26 | 03 문서 사람 검토·06 노드, `publications` |
| SR-30~35 | `web`, 05 API |
| Q-02, Q-03 | `calc`와 결정표는 순수 함수, CASE 골든 테스트를 CI에서 실행 |
| Q-04 | 5절 입력 범위, 6절 로컬 임베딩 |
| Q-06 | `llm_calls`, 실행당 예산 경고 |
| C-04 | 8절 원본 파일 비공개·다운로드 없음 |

## 참고

- LangGraph 멈춤·재개(interrupt): https://docs.langchain.com/oss/python/langgraph/interrupts
- LangGraph Postgres 체크포인터(AsyncPostgresSaver): https://reference.langchain.com/python/langgraph.checkpoint.postgres/aio/AsyncPostgresSaver
- 1단계 참고 링크(Vercel 본문 한도, RDS pgvector, bge-m3 크기): [01_REQUIREMENTS.md](01_REQUIREMENTS.md#참고)
