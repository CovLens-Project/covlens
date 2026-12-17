# CovLens 저장소 안내 (에이전트·개발자 공통)

CovLens는 다국어 계약·약정 모니터링 AI 에이전트다. 계약·인가 원문, 재무모델, 운영 실적을 3방향으로 대조해 4단계 판정(정상·주의·위반 의심·판단 불가)을 내고, 사람 검토를 거쳐 내부 결과물로 발행한다. 설계는 2026-12-16에 승인됐고 **구현 단계**다. 진행 순서는 `docs/work/IMPLEMENTATION_PLAN.md`, 상태는 `docs/work/STATUS.md`.

## 먼저 읽을 것

1. `docs/design/00_DOC_SET_PLAN.md` — 문서 지도
2. `docs/design/09_DECISIONS.md` — 설계 판단 근거. 설계와 다르게 하고 싶으면 여기부터
3. 맡은 작업의 ID(예: `D-04`)가 나오는 `docs/design/07_WORK_BREAKDOWN.md` 항목과 그 항목이 가리키는 설계 문서 절
4. 기획 원본: `docs/planning/` (판정 정책은 `02_DOMAIN_SPEC.md`, 노드별 처리는 `04_AGENT_WORKFLOW.md`)

문서끼리 다르면 우선순위는 `docs/planning/04`(에이전트 흐름) > `docs/design` > 코드 주석이다. 기획서 방향(3단계 Agent, 3방향 대조, 4단계 판정, 사람 검토, Haiku 기본·Sonnet 승격, 로컬 임베딩, 하이브리드 RAG)은 바꾸지 않는다.

## 저장소 구조

```text
frontend/               Next.js 화면 (Vercel)
backend/         Python 3.12 백엔드: api(FastAPI) + worker(LangGraph), 같은 이미지
  src/covlens/{api,worker,graph,tools,ingest,domain,llm,db,storage,search}
  tests/{domain,golden,fixtures,...}
packages/contracts/     OpenAPI 계약, 생성된 TS 타입, 한국어 라벨 사전
infra/                  운영 compose, Caddyfile, AWS 준비 문서
docs/planning/          기획 문서 01~10과 screens/ 화면 캡처
docs/design/            설계 문서(00~10)    docs/work/ 작업 상태    docs/reviews/ 리뷰 기록
.claude/                에이전트 정의(agents/), /orchestrate skill(skills/), 권한(settings.json)
```

## 명령

```bash
make install     # 의존성 (uv, pnpm)
make lint        # ruff, mypy, eslint, tsc
make test        # pytest + vitest (가짜 LLM·가짜 임베더, 외부 호출 없음)
make golden      # CASE-1~3 기대값 테스트
make contracts   # API 변경 뒤 OpenAPI와 TS 타입 다시 생성
make up          # 로컬 postgres + minio + api + worker
```

작업을 끝내기 전에 `make lint`와 `make test`가 통과해야 한다. 실패하면 실패한 것만 다시 돌려 고치고, 전체를 반복해서 돌리지 않는다.

## 절대 규칙

1. **판정과 숫자는 코드가 낸다.** 계산은 `calc`(산식 ID + 버전), 판정은 결정표 순수 함수. LLM이 낸 숫자를 판정·보고서에 그대로 쓰지 않는다.
2. **원본 자료를 저장소에 넣지 않는다.** `dataset/`, `sources/`, `_LOCAL_ONLY`, `*.onnx`는 `.gitignore`에 있고 올리지 않는다. 테스트 고정값은 `backend/tests/fixtures/`의 작은 모의 파일과 CASE JSON만 쓴다.
3. **실행 흐름은 하나다(D-32).** 사람이 승인한 규칙·매핑은 모두 장기 메모리(`long_term`)에 쌓인다. 자료 출처(`is_mock`, `mock` 열, `MOCK_` 파일명)는 데이터로만 기록하고 흐름·검색·판정을 나누는 데 쓰지 않는다.
4. **비밀 값을 커밋하지 않는다.** `.env`, API 키, 토큰은 저장소·로그·테스트 출력에 나오면 안 된다. 예시는 `.env.example`만.
5. **LLM 호출은 `covlens.llm.call()`만 거친다.** 노드 코드가 SDK나 모델 이름을 직접 다루지 않는다. 호출은 모두 `llm_calls`에 기록한다.
6. **외부 API는 Elexon Insights 하나.** Nord Pool, CENACE SW-PML은 쓰지 않는다.
7. **구현 중 설계와 다른 판단을 하면** `docs/design/09_DECISIONS.md`에 항목을 추가하고 PR 설명에 적는다. 말없이 설계를 바꾸지 않는다.

## 코딩 규칙 (공통)

도구가 잡아 주는 것(포맷, import 순서)은 규칙에 적지 않는다. `make fmt`와 `make lint`가 기준이다. 언어별 규칙은 `backend/CLAUDE.md`, `frontend/CLAUDE.md`에 있다(해당 폴더에서 작업하면 자동으로 읽힌다).

- 코드의 식별자·주석·커밋은 영어, 사용자에게 보이는 문구와 설계 문서는 한국어. 사용자 문구는 코드에 박지 않고 `packages/contracts/labels.ko.json`(화면·보고서 공용)에서 가져온다.
- 주석은 "왜"만 쓴다. 무엇을 하는지는 이름으로 드러낸다. 설계 근거가 있으면 문서 번호를 붙인다(`# 03 §4.6`).
- 에러를 삼키지 않는다. 처리할 수 없으면 올려 보낸다. 외부 호출(LLM, S3, Elexon)만 재시도하고 횟수를 정해 둔다.
- 날짜는 ISO 8601, 시각은 UTC. 시간대 변환은 `ingest`의 정규화 한 곳에서만 한다.
- 비밀 값, 원문 전체, 모델 값 전체를 로그에 남기지 않는다. 로그에는 ID와 해시를 남긴다.

### API 계약

- 엔드포인트·요청·응답을 바꾸면 `make contracts`로 `packages/contracts/openapi.json`과 TS 타입을 다시 생성해 같은 PR에 넣는다. CI가 차이를 잡는다.
- 판정·표지·상태는 영어 코드로 주고받고 한국어는 화면이 입힌다.
- 오류는 `{"error": {"code", "message", "details"}}` 형식 하나.

### 보안

- 원본 파일 다운로드 API를 만들지 않는다. 근거는 발췌, 재배포 가능 문서의 쪽 이미지(짧은 서명 URL)만.
- 업로드는 서명 URL로 브라우저 → S3 직접. 파일이 API를 거치지 않는다.
- 권한 검사는 `require_role` 의존성 하나로 한다. 라우트마다 직접 쓰지 않는다.
- CORS 허용 출처는 설정값만. `*` 금지.

## 커밋·브랜치·PR 규칙

### 브랜치

- `main`은 항상 배포 가능한 상태다.
- **구현 작업**(코드·테스트·설정)은 작업 브랜치에서 하고 PR로만 합친다.
- **문서만 바꾸는 커밋**(`docs/`, `*.md`)은 브랜치 없이 main에 바로 푸시한다(프로젝트 책임자 결정 2026-12-16).
- 무료 비공개 저장소라 GitHub 브랜치 보호를 걸 수 없다. 이 규칙은 에이전트가 지킨다.
- 브랜치 이름: `{type}/{작업ID}-{짧은-설명}` 예) `feat/D-04-resolve-rules`, `fix/B-02-clause-pattern`, `docs/design-decisions`, `chore/ci-cache`.
- 구현 작업 하나 = 브랜치 하나 = PR 하나. 작업 ID는 `docs/design/07_WORK_BREAKDOWN.md`의 것이다.

### 커밋 메시지 (Conventional Commits)

```text
<type>(<scope>): <작업ID> <영어 요약, 명령형, 소문자 시작, 마침표 없음>

<본문: 왜 이렇게 했는지. 무엇은 diff가 말한다. 72자 줄바꿈>

<꼬리말: Refs, BREAKING CHANGE 등>
```

- `type`: `feat` 기능, `fix` 버그, `test` 테스트만, `refactor` 동작 불변 정리, `docs` 문서, `chore` 도구·설정·의존성, `ci` 워크플로, `perf` 성능.
- `scope`: `graph`, `api`, `worker`, `domain`, `ingest`, `search`, `llm`, `db`, `storage`, `tools`, `web`, `contracts`, `infra`, `design`, `deps` 중 하나.
- 제목은 72자 이하. 작업 ID가 없는 일(CI 수정 등)은 ID를 생략한다.
- 한 커밋은 한 가지 변경. 테스트와 그 테스트가 검사하는 코드는 같은 커밋에 둔다. 포맷만 바꾸는 커밋은 따로 만든다.
- 이미 푸시한 커밋은 고쳐 쓰지 않는다(force push 금지, 개인 브랜치에서 PR 열기 전까지는 예외).
- 예)
  - `feat(domain): C-03 add verdict decision table`
  - `fix(ingest): B-02 accept cláusula10.1(k) without space`
  - `docs(design): add D-22 decision on retry policy`
- 에이전트가 만든 커밋 꼬리말: 세션이 안내한 `Co-Authored-By`와 `Claude-Session` 줄을 그대로 둔다.

### 커밋하지 않는 것

`.env`와 모든 비밀 값, `dataset/`·`sources/`·`_LOCAL_ONLY` 원본, `*.onnx` 모델, `eval/results/`, 빌드 산출물. 커밋 전에 `git status`로 확인한다. 실수로 올렸으면 즉시 알리고(키는 폐기) 이력에서 지운다.

### Pull Request

- 제목은 커밋 제목과 같은 형식(`feat(graph): D-04 add resolve_rules node`).
- 설명은 `.github/pull_request_template.md`를 채운다: 작업 ID, 한 일, 완료 기준 확인표(07 문서의 항목 그대로), 검증 명령과 결과, 설계와 다르게 한 것(없으면 "없음"), 스크린샷(화면 변경 시).
- CI(`lint`, `test`, `contracts-check`)가 모두 통과해야 한다.
- 구현 PR은 Verifier가 통과시키면 Orchestrator가 `verified` 라벨을 달고, `.github/workflows/automerge.yml`이 CI 네 작업 성공을 확인해 squash 병합한다. 설계 변경(`09_DECISIONS.md`), `.claude/`·`.github/`·`CLAUDE.md`, `infra/`를 건드린 PR은 워크플로가 `needs-human` 라벨을 달고 멈추며 사람이 병합한다(조건은 `/orchestrate` skill의 "자동 병합"). 병합은 squash로 하고 제목이 그대로 `main` 커밋이 된다.
- 변경이 400줄을 넘으면 나눌 수 있는지 먼저 본다.

### 이슈 라벨

`track:A`~`track:I`(07 문서 트랙), `blocked`, `needs-decision`(설계 판단 필요), `demo`(시연 장면에 영향). PR 병합용: `verified`(Verifier 통과, 자동 병합 시작), `needs-human`(사람이 병합), `hold`(자동 병합 멈춤).

## 세션 인계

작업은 여러 세션에 걸친다. 현재 상태와 다음 할 일은 `docs/work/HANDOFF.md`에 있고, 세션이 시작되거나 요약된 직후 훅(`.claude/settings.json`의 `SessionStart`)이 그 내용을 보여 준다. 이어받을 때는 `/resume`, 넘길 때는 `/handoff`(묶음이 끝날 때마다, 세션을 끝내기 전). HANDOFF는 쓴 시점의 사진이므로 이어받으면 git·PR 상태와 먼저 대조한다.

## 오케스트레이션

Orchestrator(Opus · High) · Implementer(Sonnet · Medium) · Verifier(Sonnet · Medium) 구성이다. Orchestrator 절차와 지시서 양식은 `/orchestrate` skill(`.claude/skills/orchestrate/`), 역할 정의는 `.claude/agents/`. Orchestrator는 메인 세션(Opus · High)에서 사람이 `/orchestrate <작업ID>`로 시작한다. Implementer·Verifier는 이 파일과 맡은 폴더의 CLAUDE.md만 따르면 된다.

## 하지 말 것

- 작업 범위 밖 파일을 "정리"하지 않는다. 필요해 보이면 Orchestrator에게 알린다.
- 테스트를 건너뛰거나 지우거나 느슨하게 고쳐서 통과시키지 않는다.
- 설계에 없는 의존성·서비스(Redis, Celery 등)를 추가하지 않는다. 필요하면 먼저 `09_DECISIONS.md`에 제안한다.
- 한 PR에 여러 작업 ID를 섞지 않는다.

## 이슈 기록

구현 중 막힌 것, 예상과 다른 동작, 설계와 어긋난 것은 숨기지 않고 보고에 적는다. Orchestrator가 `docs/work/ISSUE_LOG.md`에 이슈 · 검토 · 해결·개선 · 판단 근거로 남긴다.
