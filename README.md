# CovLens

다국어 계약·약정 모니터링 AI 에이전트. 계약·인가 원문, 재무모델, 운영 실적을 3방향으로 대조해 약정마다 정상·주의·위반 의심·판단 불가를 판정하고, 근거 조항과 계산 과정을 붙여 사람 검토를 거친 뒤 내부 결과물로 발행한다.

## 무엇을 하나

- **판 선택:** 계약·인가가 개정돼도 점검 기준일에 맞는 판을 골라 쓴다.
- **조항 추출·규칙화:** 영어·스페인어 원문을 조항으로 나누고, 약정을 계산 가능한 규칙(지표, 비교 방식, 기준값, 근거 조항)으로 추출한다. 처음 보는 규칙은 검토자가 승인하고, 승인된 규칙은 다음 점검에서 재사용한다.
- **3방향 대조:** 재무모델 셀과 운영 실적을 규칙에 맞춰 산식 코드로 계산하고, 결정표로 판정한다. 판정과 숫자는 LLM이 아니라 코드가 낸다.
- **원인 분석·보고:** 원인 가설, 사업자 질문지, 근거가 달린 보고서 초안을 만들고 검토자가 확인한 뒤 발행한다.
- **자료가 없으면 추측하지 않는다:** 산식·기준·근거 자료·승인 문서가 없으면 "판단 불가"와 빠진 자료를 알려 준다.

시연 시나리오는 두 가지다. Viking Link(영국 해저 송전선) 인가 조건의 최소 가용률, AT Solar(멕시코 태양광) 모델계약의 상업운전일(COD).

## 구성

| 영역 | 기술 | 배포 |
| --- | --- | --- |
| `frontend` | Next.js, TypeScript | Vercel |
| `backend` | Python 3.12, FastAPI(api) + LangGraph(worker), 같은 Docker 이미지 | AWS EC2 (Docker, GitHub Actions) |
| DB | PostgreSQL 16 + pgvector | AWS RDS |
| 파일 | 비공개 버킷, 브라우저에서 서명 URL로 직접 업로드 | AWS S3 |
| LLM | Claude Haiku 5.5 기본, Sonnet 5.5 승격. 호출은 모두 `covlens.llm.call()`을 거쳐 기록 | |
| 임베딩 | 로컬 bge-m3(ONNX). 원문이 외부 임베딩 API로 나가지 않음 | |
| 검색 | 벡터 + 전문 검색 하이브리드(RRF), 문서 판·기준일 필터 | |
| 외부 API | Elexon Insights API 하나(영국 시장 참고 가격) | |

에이전트 그래프:

```text
intake ─┬─ index_clauses ─┐
        ├─ map_model ─────┼─ resolve_rules ─ compare ─ explain ─ review_gate ─ human_review ─ draft ─ publish_gate ─ publish
        └─ prep_actuals ──┘        ▲                                              │ (규칙 수정·자료 보완·반려)
                                   └──────────────────────────────────────────────┘
```

자세한 설계는 `docs/design/03_AGENT_GRAPH.md`.

## 시작하기

필요한 것: Docker, [uv](https://docs.astral.sh/uv/), Node 22 + pnpm 10.

```bash
cp .env.example .env          # SEED_* 계정 값을 채운다
make install
make up                       # postgres(pgvector), minio, api(:8000), worker
make migrate
make seed                     # 운영역·검토자 계정과 두 사업
pnpm --filter web dev         # 화면 :3000
make test
```

LLM·임베딩은 기본이 가짜(`LLM_BACKEND=fake`, `EMBEDDER=fake`)라 API 키 없이 테스트와 로컬 실행이 된다. 실제 실행은 자기 `.env`에만 키를 넣고 `LLM_BACKEND=anthropic`, `EMBEDDER=bge-m3`, `BGE_M3_PATH`를 설정한다. 키를 커밋하지 않는다.

시연 자료는 저장소 밖에 있다(아래 "데이터"). 자료 폴더에 매니페스트(`demo_manifest.yaml`)를 두고 `make seed-demo SOURCES_DIR=<폴더>`로 올린다. 형식은 `backend/seed/demo_manifest.example.yaml`.

## 명령

| 명령 | 내용 |
| --- | --- |
| `make lint` | ruff, mypy, eslint, tsc |
| `make test` | pytest + vitest (가짜 LLM·임베더, 외부 호출 없음) |
| `make golden` | CASE-1~3 정답 사례 테스트 |
| `make contracts` | API 변경 뒤 OpenAPI와 TS 타입 다시 생성 |
| `make eval` | 검색·추출 평가(실제 API, 비용 발생, 수동) |

## 문서

| 위치 | 내용 |
| --- | --- |
| `docs/planning/` | 기획 문서(PRD, 도메인 명세, 에이전트 흐름, 화면 등)와 `screens/` 캡처 |
| `docs/design/` | 설계 문서 00~10. 시작은 `00_DOC_SET_PLAN.md`, 판단 근거는 `09_DECISIONS.md`, 평가 설계는 `10_EVALUATION.md` |
| `docs/reviews/` | 설계 리뷰, 검색 평가 회차별 결과, 실제 API 전체 실행 기록 |
| `docs/work/` | 작업 상태(`STATUS.md`), 이슈 기록(`ISSUE_LOG.md`), 인계(`HANDOFF.md`) |
| `.claude/` | 구현·검증 에이전트 정의, `/orchestrate` skill |
| `CLAUDE.md` | 에이전트·개발자 공통 안내 |

## 데이터

원본 자료(공개 원문 파일, 가상 사업자 자료)는 이 저장소에 없다. 재배포 조건이 문서마다 달라서다(`docs/design/01_REQUIREMENTS.md` C-04). 공개 원문은 Ofgem(영국, Open Government Licence v3.0)과 CENACE(멕시코) 공식 사이트에서 받았고, 공개되지 않는 사업자 자료(재무모델, 운영 실적, 승인 문서 등)는 원문 구조에 맞춰 만든 가상 자료로 대신했다. 출처·수집일·라이선스·전처리 방법과 재배포 가능한 자료 묶음은 공모전 제출 자료(zip)에 따로 있다.
