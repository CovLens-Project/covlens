# 07. 작업 분해와 의존성

작성 2026-12-16 · 4단계 산출물(Sonnet 5.5 · High). 02~05 설계와 06 리뷰 결과를 구현 작업으로 나눈다. 작업 하나는 **Implementer 하나가 단독으로 맡아 하루 안팎에 끝낼 수 있는 크기**이고, 작업마다 **Verifier가 확인할 완료 기준과 검증 명령**이 있다. 오케스트레이션 방법은 [08 개발 환경](08_DEV_SETUP.md)과 저장소의 `CLAUDE.md`, `.claude/agents/`에 있다.

## 1. 읽는 법

| 칸 | 뜻 |
| --- | --- |
| ID | 트랙 글자 + 번호. 커밋·PR 제목에 쓴다(예: `feat(graph): D-03 resolve_rules 노드`) |
| 선행 | 이 작업을 시작하기 전에 끝나 있어야 하는 작업 |
| 크기 | S(반나절), M(하루), L(이틀. 가능하면 나눈다) |
| 산출물 | 만들거나 고칠 주요 경로. `agent/`는 `backend/src/covlens/`, `tests/`는 `backend/tests/`, `web/`은 `frontend/` |
| 완료 기준 | Verifier가 확인할 것. 모두 맞아야 완료 |
| 검증 | Verifier가 돌릴 명령. 공통 명령은 2절 |

모든 작업의 공통 완료 기준: 린트·타입 검사 통과, 새 코드에 테스트가 있음, 설계 문서와 다른 판단을 했으면 `docs/design/09_DECISIONS.md`에 항목 추가, 커밋 규칙 준수(`CLAUDE.md`).

## 2. 공통 검증 명령

```bash
make lint          # ruff + mypy(agent), eslint + tsc(web)
make test          # pytest(agent, 가짜 LLM·가짜 임베더) + vitest(web)
make golden        # CASE-1~3 골든 테스트만
make contracts-check  # OpenAPI 계약과 생성 타입이 코드와 같은지
make up            # 로컬 docker compose (postgres, minio, api, worker)
```

## 3. 트랙과 의존성

```text
          ┌─ C 도메인 계산 (DB 없이 시작) ──────────────────────────┐
S 골격 ───┼─ A 백엔드 기반 ─┬─ B 자료 처리 ─┐                        ├─ D 그래프 ─┬─ I 시연
 (5단계)  │                 ├─ E LLM ───────┼────────────────────────┘            │
          │                 └─ F API ───────┴──────────────────────── G 웹 ───────┘
          └─ H 배포 (언제든, 하루 상한)
```

- **바로 시작할 수 있는 것**(선행이 S-01뿐): C-01~C-04, A-01, A-03, A-05, F-01, G-01, H-01. E-01은 A-01 뒤에 시작한다. 한 번에 돌리는 Implementer는 최대 3개이므로 첫 묶음은 임계 경로의 A-01, 판정 수치를 고정하는 C-01, 웹을 풀어 주는 F-01로 한다.
- **임계 경로**: A-01 → A-02 → B-01 → D-01 → D-03 → D-04 → D-06 → D-08 → I-02. 이 줄이 늦으면 시연이 늦는다.
- **웹**은 F의 계약(`packages/contracts`)만 있으면 목 데이터로 먼저 만들 수 있다. F-01이 계약 초안을 먼저 낸다.

## 4. 작업 목록

### S. 저장소 골격 (5단계에서 완료)

| ID | 작업 | 산출물 |
| --- | --- | --- |
| S-01 | 모노레포 구조, 공통 설정, CI 워크플로, 로컬 compose, 에이전트 지침 | 저장소 전체 골격. 08 문서 |

### C. 도메인 계산 (DB·LLM 없음)

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| C-01 | 산식 레지스트리와 Viking Link 산식(가용률 AA, 최소 기준 여유, 목표 대비, 모델 대비 괴리) | S-01 | M | `agent/domain/formulas/vl.py`, `registry.py` | CASE-2 입력으로 86.71%, 823,480MWh, −1,017,380MWh. OUT-2025-02 승인 없음 입력으로 80.96%, 117,880MWh. 산식마다 ID·버전 | `pytest tests/domain/test_formulas_vl.py` |
| C-02 | AT Solar 산식(COD 지연 일수, 해지 요청 가능 시점, COD 변경 한도) | S-01 | S | `agent/domain/formulas/at.py` | 152일, 2020-06-30, 2022-06-30 | `pytest tests/domain/test_formulas_at.py` |
| C-03 | 판정 결정표 순수 함수 `judge()`와 사유 코드·표지(`provisional` 포함) | S-01 | M | `agent/domain/judge.py`, `reason_codes.py` | 02_DOMAIN_SPEC 결정표 5줄 각각의 테스트. CASE-2는 `caution` + `MODEL_MISMATCH`, `BELOW_TARGET` + `provisional` | `pytest tests/domain/test_judge.py` |
| C-04 | 사업 설정 YAML 스키마와 두 사업 설정 파일, 공통 조건 유형 목록 | S-01 | M | `agent/domain/clause_types.yaml`, `projects/vl.yaml`, `projects/at.yaml`, `config.py`(Pydantic 로더) | 04 4절의 키 모두. 로더가 스키마 검증. 유형 11종 + 늘 뽑는 5종 표시 | `pytest tests/domain/test_config.py` |
| C-05 | 골든 테스트 고정값과 하네스(규칙 고정값 + 모의 입력 → `judge`) | C-01, C-02, C-03, C-04 | M | `tests/fixtures/`, `tests/golden/test_cases.py` | 01 6절 표의 모든 행이 테스트로 있음. 자동 발행용 "모두 정상" 사례 포함 | `make golden` |

### A. 백엔드 기반

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| A-01 | SQLAlchemy 모델과 첫 Alembic 마이그레이션(04의 모든 테이블, pgvector 확장, 활성 실행 부분 유일 색인, 사유 비어 있음 금지 제약) | S-01 | L | `agent/db/models/*.py`, `migrations/` | `alembic upgrade head`가 빈 DB에서 성공. 04 문서의 테이블·칸 이름과 일치. 유일 색인·CHECK 제약 테스트 | `make up && make migrate && pytest tests/db` |
| A-02 | 작업 큐와 워커 루프(`SKIP LOCKED`, 시도 3회, 동시 실행 수 설정) | A-01 | M | `agent/worker/queue.py`, `loop.py` | 두 워커가 같은 작업을 잡지 않음. 3회 실패 시 `failed`. 종료 신호에 안전하게 멈춤 | `pytest tests/worker` |
| A-03 | S3 래퍼(서명 PUT URL, HEAD, 읽기, 쪽 이미지용 짧은 서명 GET), MinIO로 테스트 | S-01 | S | `agent/storage/s3.py` | 로컬 MinIO에서 업로드·확인·읽기 왕복 | `pytest tests/storage` |
| A-04 | 인증(argon2, JWT 12시간, `require_role`), 시드 사용자 | A-01 | S | `agent/api/auth.py`, `agent/db/seed.py` | 잘못된 비밀번호 401, 권한 없는 역할 403, 토큰 만료 처리 | `pytest tests/api/test_auth.py` |
| A-05 | 구조화 로그와 설정 로딩(환경 변수, 비밀 값 마스킹) | S-01 | S | `agent/settings.py`, `agent/logging.py` | 비밀 값이 로그에 안 나옴. 설정 누락 시 시작 실패 메시지 | `pytest tests/test_settings.py` |

### B. 자료 처리 (LLM 제외)

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| B-01 | PDF·DOCX 텍스트 추출(쪽·좌표 보존, 글자 없는 쪽 표시)과 해시 기반 재사용 | A-01, A-03 | M | `agent/ingest/text.py` | 모의 PDF에서 쪽·좌표 보존. 스캔 쪽은 `text_extractable=false`. 같은 해시는 다시 처리하지 않음 | `pytest tests/ingest/test_text.py` |
| B-02 | 조항 분할, 본문 해시, 판 비교(추가·삭제·수정) | B-01, C-04 | M | `agent/ingest/clauses.py` | 영어·스페인어 패턴(`cláusula10.1(k)` 같은 띄어쓰기 없는 표기 포함). CASE-1의 두 판 SC4 본문 해시가 같음 | `pytest tests/ingest/test_clauses.py` |
| B-03 | 정의어 사전, 교차참조 연결, 깨진 참조, 참조 내용 확인(코드 쪽: 같은 대상을 가리키는 다른 참조와 대조) | B-02 | M | `agent/ingest/refs.py` | CASE-3 고정값에서 7.1(d)→10.1(k)가 `mismatch=true`, `suggested_target=10.1(l)` | `pytest tests/ingest/test_refs.py` |
| B-04 | 임베더 인터페이스(bge-m3 ONNX, 가짜 임베더)와 청크 저장 | A-01 | M | `agent/search/embedder.py`, `chunks.py` | 가짜 임베더로 테스트 통과. 실제 모델은 `BGE_M3_PATH`가 있을 때만 로드 | `pytest tests/search/test_embedder.py` |
| B-05 | 하이브리드 검색(메타데이터 필터 + 벡터 + 전문·조 번호 정확 일치, RRF) | B-04 | M | `agent/search/hybrid.py`, `agent/tools/search.py`(`search_clauses`, `get_clause` 두 방식) | 조 번호로 정확 일치가 1위. 필터(사업·판·기준일·언어) 동작 | `pytest tests/search` |
| B-06 | 엑셀 읽기(값·수식, XLSM 매크로 미실행), 지표 사전 후보, 정의 일치 검사 | A-01, C-04 | M | `agent/ingest/model.py`, `agent/tools/model_cell.py` | 모의 VL 모델에서 `Assumptions!C8`=0.95, 모의 AT 모델의 COD 칸 | `pytest tests/ingest/test_model.py` |
| B-07 | 실적 정규화(UTC, 단위), 정전 이벤트와 승인·통지 문서 짝짓기, 체결 요약 JSON 읽기 | A-01, C-04 | M | `agent/ingest/actuals.py`, `agent/tools/actuals.py` | CASE-2: OUT-2025-02는 승인, OUT-2025-03은 통지만. 차감은 승인만. CASE-3 계약·실제 COD 읽기 | `pytest tests/ingest/test_actuals.py` |
| B-09 | 조항 국문 도메인 번역: 문서 처리 단계에서 한국어가 아닌 조항을 20개씩 `translate_clauses`, 용어집·정의어 사전을 프롬프트에 넣음, 본문 해시로 재사용, 숫자·날짜·조 번호 보존 검사와 용어집 준수 검사, 재생성 1회, 상태 기록(D-22) | B-03, E-02 | M | `agent/ingest/translate.py`, `agent/domain/translation_checks.py`, `agent/domain/glossary.ko.yaml`(공통 + VL·AT 용어 초안) | 가짜 LLM으로: 같은 해시는 다시 부르지 않음. 숫자를 빠뜨리거나 용어집 번역어를 안 쓴 번역은 재생성 뒤 `check_failed`. 용어집 용어 첫 등장에 원어 병기. 번역 실패가 문서 처리를 실패시키지 않음. 모의 VL 조항(영어)과 AT 조항(스페인어) 고정값으로 확인 | `pytest tests/ingest/test_translate.py` |
| B-08 | Elexon 어댑터: 공식 문서로 MID·System Prices 경로 확인 후 구현, 응답 스냅샷 저장 | A-03 | S | `agent/tools/market.py` | 확인한 경로를 코드 주석과 09_DECISIONS에 기록. 녹화 응답으로 테스트. 실패 시 `market_unavailable` | `pytest tests/tools/test_market.py` |

### E. LLM 연동

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| E-01 | `llm.call(task, payload)`: 작업 표(03 6절), 구조화 출력, 거절 처리, Sonnet 대체 옵션, 호출 기록, 가짜 LLM | A-01 | M | `agent/llm/client.py`, `tasks.py`, `fake.py` | 가짜 LLM으로 모든 작업 호출 가능. `refusal` 시 승격 신호. `llm_calls`에 실제 응답 모델·토큰 기록 | `pytest tests/llm` |
| E-02 | 프롬프트와 출력 스키마: `classify_clauses`, `check_xref`, `translate_clauses`(용어집·정의어를 받는 도메인 번역 프롬프트), `propose_mapping` | E-01 | M | `agent/llm/prompts/*.md`, `schemas.py` | 스키마마다 가짜 응답 테스트. 프롬프트에 원문 전체·모델 값 전체를 넣지 않음(Q-04) | `pytest tests/llm/test_prep_tasks.py` |
| E-03 | 프롬프트와 출력 스키마: `extract_rule`(+승격), `compare_interpretations` | E-01 | M | 같은 곳 | `RuleDraft`에 인용·근거 ID·기준값·산식 ID·`ambiguous` | `pytest tests/llm/test_rule_tasks.py` |
| E-04 | 프롬프트와 출력 스키마: `hypotheses`(도구 셋 제한), `questions`, `draft_paragraphs` | E-01 | M | 같은 곳 | 가설 `check.tool`이 셋 밖이면 스키마 거부 | `pytest tests/llm/test_explain_tasks.py` |
| E-05 | 평가 스크립트 `make eval`: 검색 상위 k, 규칙 추출, 유형 분류, CASE-3 참조 불일치 | B-05, E-02, E-03 | M | `backend/eval/` | 실제 문서·실제 API로 돌고 결과표를 `eval/results/`에 저장. 비용 표시. CI에서는 돌지 않음 | `make eval`(수동, API 키 필요) |

| E-06 | 평가 정답 세트(`eval/datasets/*.yaml`) 작성·검토. 설계는 10_EVALUATION §2 | B-02, C-04 | M | `backend/eval/datasets/` | 세트 7종이 있고 시연 조항이 포함됨, 검토자 확인 | 사람 검토 |
| E-07 | 평가 러너 확장: 층별 채점, 비용 사전 출력·상한, 직전 대비 비교표(10_EVALUATION §3~4) | E-05, E-06 | L | `backend/eval/` | 채점 로직 단위 테스트(가짜 응답), 실제 실행은 사람 승인 후 1회 | `pytest eval/tests` |

### D. 에이전트 그래프

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| D-01 | 그래프 뼈대: `RunState`, 모든 노드를 빈 함수로, 엣지·병렬 합류·두 `interrupt`, Postgres 체크포인터, `run_steps` 기록 | A-02, E-01 | M | `agent/graph/state.py`, `build.py`, `nodes/__init__.py` | 빈 노드로 처음부터 끝까지 실행. 두 멈춤과 다섯 재개 경로 테스트. 워커 재시작 뒤 재개 | `pytest tests/graph/test_skeleton.py` |
| D-02 | `intake`: 유효판 선택·제외 사유, 공개 실행의 모의 판 제외, 판 충돌, 필수 자료 결측, 고정본(`input_set_id`) | D-01, C-04 | M | `agent/graph/nodes/intake.py` | CASE-1: 기준일 2025-12-31 VL-10 선택·VL-03 제외, 2025-06-30 VL-03 선택, 결측 목록 | `pytest tests/graph/test_intake.py` |
| D-03 | 준비 세 갈래 노드(`index_clauses`, `map_model`, `prep_actuals`): B·E 함수 연결, 갈래 실패 처리, work·reuse | D-02, B-03, B-05, B-06, B-07, B-08, E-02 | M | `agent/graph/nodes/prep.py` | 한 갈래 실패 시 나머지 진행, 해당 자료 의존 항목만 `판단 불가` 예정 | `pytest tests/graph/test_prep.py` |
| D-04 | `resolve_rules`: 자리 집합, 재사용(본문 해시), 사람 수정 규칙, 모의 기본 조건, 검색·재검색, 추출·검증·승격, 커버리지·누락 요청 | D-03, E-03 | L | `agent/graph/nodes/resolve_rules.py`, `agent/tools/rules_memory.py` | 03 4.5 의사코드의 분기마다 테스트(가짜 LLM). 인용이 원문에 없으면 검증 실패 | `pytest tests/graph/test_resolve_rules.py` |
| D-05 | `compare`: 입력 조회(`get_model_cell`, `query_actuals`), `calc`, `judge`, 판정 행·계산 기록(회차별) | D-04, C-05 | M | `agent/graph/nodes/compare.py` | 골든 테스트가 그래프 경유로도 통과 | `make golden && pytest tests/graph/test_compare.py` |
| D-06 | `explain`: 요인 분해·잔차, `원인 미확정` 두 조건, 가설 생성·도구 검증·감사 기록, 해석별 미리 계산, 질문 | D-05, E-04 | M | `agent/graph/nodes/explain.py` | 잔차 10% 초과 표지. 셋 밖 도구 거부. 가설 검증 호출이 `audit_events`에 남음 | `pytest tests/graph/test_explain.py` |
| D-07 | `review_gate`·`human_review`: 검토 필요 네 조건, 결정 요청 생성, 결정별 처리(03 2.3 표), 승인 기록 | D-06 | M | `agent/graph/nodes/review.py` | 다섯 경로, 모의 승인은 `scope=run`, 규칙 반려 시 해당 항목 `판단 불가` | `pytest tests/graph/test_review.py` |
| D-08 | `draft`·`publish_gate`·`publish`: 문단 생성, 코드 검증 3종(D-32로 모의 표기 검사 없음), 재생성 1회, 발행·버전·감사 묶음, 자동 발행 | D-07, E-04 | M | `agent/graph/nodes/draft.py`, `publish.py`, `agent/domain/draft_checks.py` | 숫자 불일치·근거 없음·금지 표현을 각각 막음. 재개로 다시 돌아도 발행 1건. "모두 정상" 고정값은 자동 발행 | `pytest tests/graph/test_publish.py` |

### F. API

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| F-01 | 요청·응답 스키마 전체와 OpenAPI 계약 초안(엔드포인트는 501), 라벨 사전, TS 타입 생성 | S-01 | M | `agent/api/schemas/`, `packages/contracts/openapi.json`, `labels.ko.json` | 05 문서의 P1 엔드포인트가 계약에 모두 있음. `make contracts` 생성물이 커밋됨 | `make contracts-check` |
| F-02 | 사업·문서·업로드 API(P1) | F-01, A-03, A-04 | M | `agent/api/routes/projects.py`, `documents.py`, `uploads.py` | 서명 URL → 등록 → `document.ingest` 작업 생성. 쪽 이미지는 `redistributable`만 | `pytest tests/api/test_documents.py` |
| F-03 | 실행 API(P1): 미리보기, 접수(활성 실행 연결), 상태, 판정표, 판정 상세, 감사 | F-01, D-02 | M | `agent/api/routes/runs.py`, `findings.py`, `audit.py` | 같은 사업·실행 방식·기간 재접수 시 `existing: true`. `steps`에 `stage` | `pytest tests/api/test_runs.py` |
| F-04 | 검토 API(P1): 체크리스트, 결정 제출(route 결정, 잠금, 사유 필수), 보완 후 재개 | F-03, D-07 | M | `agent/api/routes/review.py` | 빈 사유 422, 잠금 시 409, `supplement`는 재개 작업 없음 | `pytest tests/api/test_review.py` |
| F-05 | 보고서·발행 API(P1): 초안 조회·편집·발행, 보고서 목록, 발행본 | F-04, D-08 | S | `agent/api/routes/reports.py` | `waiting_publish` 아닐 때 409, 검증 실패 목록 반환 | `pytest tests/api/test_reports.py` |
| F-06 | P2 엔드포인트 묶음(대시보드, 판 비교, 편집·삭제, 매핑 상세, 경보 정책, 실적, 후속 조치, 다시 실행, 커버리지, 시장 지표) | F-05 | L | 같은 곳 | 05 문서의 P2 모두 | `pytest tests/api` |

### G. 웹 (Next.js)

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| G-01 | 디자인 토큰과 공통 셸(상단 메뉴, 경로 표시, 버튼, 표, 배지, 대화상자), 10_DESIGN_SYSTEM 기준 | S-01 | M | `web/src/components/ui/`, `web/src/styles/` | 1,440px에서 캡처 02와 공통 셸 치수 일치(10 문서 표). 판정 배지 라벨은 `labels.ko.json` | `pnpm --filter web test && pnpm --filter web build` |
| G-02 | API 클라이언트(생성 타입), 로그인, 토큰 보관, 권한별 메뉴, 목 서버 | F-01, G-01 | M | `web/src/lib/api.ts`, `web/src/app/(auth)/` | 목 서버로 로그인·로그아웃·401 처리 | `pnpm --filter web test` |
| G-03 | 사업 목록·개요, 문서 탭(폴더·목록), 업로드(S3 직접 PUT), 문서 상세(조항·국문·쪽 이미지) | G-02 | L | `web/src/app/projects/` | 화면 03·04·06·07·08·09·16. 업로드 진행·실패 표시. 문서 보기에 원문·국문·원문/국문 세 보기, 국문에 "기계 번역" 표시, 번역 중·검사 실패 상태 표시(화면 09) | `pnpm --filter web test` |
| G-04 | 규칙·매핑 목록과 규칙 상세(상태 배지: 재사용·승인 대기·사람 확인·모의) | G-02 | M | `web/src/app/projects/[pid]/rules/` | 화면 13·14·15·17·56. 규칙 상세에 쪽 그림·원문·국문·원문/국문 보기(화면 15) | `pnpm --filter web test` |
| G-05 | 점검 접수(미리보기·제외 판·결측·모의 기본 조건 옵션)와 실행 진행(2초 폴링, 3단계 묶음) | G-02 | M | `web/src/app/runs/new/`, `runs/[rid]/progress/` | 화면 28·29·30·68 | `pnpm --filter web test` |
| G-06 | 판정표(3방향, 집계, 표지)와 판정 상세(근거·계산·원인·해석 미리보기, 회차 전환) | G-05 | L | `web/src/app/runs/[rid]/findings/` | 화면 31·32·39·40·57·65. `모의`·`잠정`·`승인 대기` 표지가 모든 곳에 보임 | `pnpm --filter web test` |
| G-07 | 체크리스트(확인·이견, 메모 필수)와 검토·결정(승인·수정·반려·보완·실행 반려, 사유 필수) | G-06 | M | `web/src/app/runs/[rid]/review/` | 화면 33·34·37·41·42·43·44·59·67. 빈 사유로 제출 불가 | `pnpm --filter web test` |
| G-08 | 초안 확인·편집·발행, 발행본, 보고서 목록, 이력·감사 | G-07 | M | `web/src/app/runs/[rid]/report/`, `reports/`, `history/` | 화면 25·26·35·36·45·46·47·48·49·50·66 | `pnpm --filter web test` |
| G-09 | P2 화면(대시보드, 판 비교, 매핑 상세, 경보 정책, 실적, 후속 조치 등) | G-08, F-06 | L | 해당 경로 | 09 와이어프레임의 나머지 화면 | `pnpm --filter web test` |
| G-10 | 화면 모양을 팀 프로토타입 화면에 맞춘다(D-59). a: 공통 모양(토큰·상단 메뉴·표·배지·탭·버튼·단계), b~: 화면별 배치 | G-09 | L | `frontend/` | 1,440px에서 팀 화면과 같은 모양, 기존 테스트 통과 | `pnpm --filter web test` |
| G-11 | 화면 세부 정리: 화면 제목의 실행 번호, 상태별 "지금 할 일", 판정표 배치, 단위·지표 이름·비교 기호, 원인 요인 표, 가설 낱말(04 기준), 다음 기간 접수. a: 문구·배치, b: 값 표시 | G-10 | M | `frontend/`, `labels.ko.json` | 화면에 영어 코드·단위 없는 비율 값이 없고, 판정·숫자를 화면에서 새로 만들지 않음 | `pnpm --filter web test` |

### H. 배포 (하루 상한, 02 7절)

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| H-01 | AWS 준비 문서와 스크립트: ECR, RDS(pgvector), S3(CORS), EC2(역할, 보안 그룹), SSM 파라미터, GitHub OIDC 역할 | S-01 | M | `infra/aws/README.md`, `infra/aws/*.sh` | 사람이 따라 하면 끝나는 순서. 비밀 값은 문서에 없음 | 리뷰(사람 실행) |
| H-02 | EC2 운영 compose(caddy·api·worker), Caddyfile, bge-m3 내려받기 스크립트 | H-01 | S | `infra/compose.prod.yml`, `infra/Caddyfile`, `infra/ec2/` | `/v1/health`가 HTTPS로 응답 | 배포 후 `curl https://{api}/v1/health` |
| H-03 | 배포 워크플로(main → 이미지 빌드 → ECR → SSM으로 마이그레이션·재시작). Vercel 프로젝트 연결 | H-02 | S | `.github/workflows/deploy-agent.yml` | main 병합 뒤 자동 배포(`automerge`가 GITHUB_TOKEN으로 병합하면 `push`가 안 뜨므로 `workflow_run`으로도 시작). 실패 시 이전 이미지 유지 | Actions 실행 기록 |

### I. 시연 준비

| ID | 작업 | 선행 | 크기 | 산출물 | 완료 기준 | 검증 |
| --- | --- | --- | --- | --- | --- | --- |
| I-01 | 시연 시드: `seed/demo_manifest.yaml`(역할·실제/가상·재배포 가능), `make seed-demo`, AT-13 발췌 | A-03, F-02 | M | `backend/seed/` | 로컬 `dataset/demo`에서 S3로 올리고 문서 등록. Git에 원본 없음 | `make seed-demo SOURCES_DIR=…` |
| I-02 | 시연 전 전체 실행 점검표와 실행: CASE-1~3를 실제 문서·실제 API로 처음부터 발행까지 | D-08, G-08, I-01, E-05 | M | `docs/demo/CHECKLIST.md`, 실행 기록 | 01 6절 기대값과 화면 숫자 일치. 막힌 곳 목록 | 사람 + Verifier 점검 |
| I-03 | 시연 대본 정렬: `시나리오별_사용자_흐름.md`, `DEMO_SCRIPT.md`를 흐름 상세판 방식(승인 대기 1차 판정, 같은 실행 안의 보완 회차, 발행 확인)으로 고친 사본을 `docs/demo/`에 | I-02 | S | `docs/demo/` | 06 5절의 두 문서 차이가 없어짐 | 리뷰 |

## 5. 일정 예시 (3명, 15 작업일)

| 주 | 백엔드 1 | 백엔드 2 | 프론트엔드 |
| --- | --- | --- | --- |
| 1주 | A-01, A-02, A-04, D-01, D-02 | C-01~C-05, B-01, B-02 | F-01(백엔드 1과 협의), G-01, G-02, G-03 |
| 2주 | B-03~B-05, D-03, D-04 | E-01~E-04, B-06~B-08, D-05 | G-04, G-05, G-06 |
| 3주 | D-06~D-08, F-03~F-05 | F-02, E-05, H-01~H-03, I-01 | G-07, G-08 |
| 마지막 | I-02, I-03, 버그 수정 | | P2는 남는 시간에 |

에이전트 오케스트레이션으로 돌릴 때는 Orchestrator가 3절의 의존성 순서대로 Implementer에게 작업을 하나씩 주고, 파일이 겹치지 않는 작업만 동시에 돌린다(08 문서 7절).

## 6. 시작 전 확인할 것

- OQ-01~05 가정이 맞는지(06 7절 승인 요청)
- Anthropic API 키, AWS 계정, 도메인이 준비됐는지(H 트랙과 E-05에 필요)
- GitHub 저장소 접근(`CovLens-Project/covlens`)과 브랜치 보호 규칙
