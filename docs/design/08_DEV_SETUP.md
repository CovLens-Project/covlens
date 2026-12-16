# 08. 개발 환경과 저장소 골격

작성 2026-12-16 · 5단계 산출물(Sonnet 5.5 · Medium). 저장소 골격은 `covlens/` 루트(로컬 `Documents/noohss/project/covlens`, GitHub `CovLens-Project/covlens`)에 있다. 기능은 구현하지 않았다. 골격이 있는 것과 없는 것을 4절에 적었다.

## 1. 저장소 구조

```text
covlens/
  CLAUDE.md                  에이전트·개발자 공통 안내 (읽을 순서, 명령, 절대 규칙)
  README.md  Makefile  compose.yml  .env.example  pnpm-workspace.yaml
  .claude/
    agents/{implementer,verifier}.md     구현·검증 서브에이전트 (Sonnet · Medium)
    skills/orchestrate/                  /orchestrate skill: Orchestrator(Opus · High) 절차(SKILL.md), 지시서 양식
    settings.json                        .env·원본 자료 읽기 금지, 위험한 git·rm 명령 금지
  .github/
    workflows/ci.yml                     agent, contracts, web, secrets-and-data 네 작업
    workflows/deploy-agent.yml           EC2 배포(H-03에서 완성, 변수로 꺼 둠)
    workflows/automerge.yml              `verified` 라벨 + CI 통과 시 구현 PR squash 병합
    pull_request_template.md
  frontend/                  Next.js (App Router, TypeScript strict)
  backend/            Python 3.12, uv, hatchling
    src/covlens/{api,worker,graph,tools,ingest,domain,llm,db,storage,search}
    tests/{domain,golden,fixtures/cases}     CASE-1~3 JSON 고정값 포함
    Dockerfile  migrations/
  packages/contracts/        openapi.json, 생성된 TS 타입, labels.ko.json
  infra/                     운영 배포 구성 (H 트랙에서 채움)
  docs/
    planning/                기획 문서 01~10, screens/ 화면 캡처
    design/                  설계 문서 00~10
    work/STATUS.md           작업 상태 (Orchestrator가 갱신)
    reviews/                 리뷰 기록
```

## 2. 공통 타입과 계약

- **Python enum** (`backend/src/covlens/domain/types.py`): `Verdict`, `Flag`, `RunMode`, `RunStatus`, `StepStatus`, `RuleStatus`, `ApprovalScope`, `DecisionAction`, `ResumeRoute`, `DocumentRole`, `EvidenceKind`, `JobKind`, `Role`. 값은 04·05의 영어 코드다.
- **한국어 라벨** (`packages/contracts/labels.ko.json`): 판정·표지·상태. 백엔드 보고서와 화면이 같은 표기를 쓴다. `tests/domain/test_labels_in_sync.py`가 enum과 라벨의 코드가 같은지 검사한다.
- **API 계약**: FastAPI → `packages/contracts/openapi.json` → `openapi-typescript`로 `src/schema.d.ts`. `make contracts`로 다시 생성하고, CI의 `contracts` 작업이 코드와 커밋된 계약의 차이를 잡는다. 지금은 `/v1/health` 하나만 있다. F-01이 05 문서의 P1 엔드포인트를 계약에 채운다.
- **설정**: `covlens/settings.py`(Pydantic Settings). 비밀 값은 환경 변수로만 받는다.

## 3. 개발 환경

필요한 것: Docker, [uv](https://docs.astral.sh/uv/), Node 22, pnpm 10.

```bash
cp .env.example .env
make install            # uv sync --extra dev, pnpm install
make up                 # postgres(pgvector), minio, api :8000, worker
pnpm --filter web dev   # 화면 :3000
make lint && make test
```

| 항목 | 로컬 | 운영 |
| --- | --- | --- |
| DB | `pgvector/pgvector:pg16` 컨테이너 | RDS PostgreSQL 16 (vector 확장) |
| 파일 | MinIO(`covlens-dev` 버킷) | S3 |
| LLM | `LLM_BACKEND=fake`(기본, 키 불필요) | `anthropic` (SSM 비밀 값) |
| 임베딩 | `EMBEDDER=fake` | `bge-m3` (`BGE_M3_PATH`, 모델 파일은 EC2 디스크) |

실제 bge-m3·실제 Claude 호출은 `make eval`과 시연 점검(I-02)에서만 쓴다. 테스트와 CI는 가짜만 쓴다.

### CI (`.github/workflows/ci.yml`)

| 작업 | 내용 |
| --- | --- |
| `agent` | ruff(검사·포맷), mypy strict, pytest, 골든 테스트 |
| `contracts` | OpenAPI를 새로 뽑아 커밋된 것과 비교 |
| `web` | TS 타입 재생성 후 차이 검사, tsc, eslint, vitest, next build |
| `secrets-and-data` | 추적 파일에 `dataset/`, `sources/`, `_LOCAL_ONLY`, `.onnx`, `.env`가 없는지 |

### 저장소 설정 (GitHub에서 한 번)

- `main` 브랜치 보호: PR 필수, CI 네 작업 통과 필수, force push 금지, squash 병합만. 무료 비공개 저장소라 GitHub 설정으로는 걸 수 없어(12-16 확인) 규칙으로 지킨다(`docs/work/IMPLEMENTATION_PLAN.md` §2). 구현 PR은 Verifier 통과 뒤 `verified` 라벨을 달면 `automerge` 워크플로가 CI를 확인하고 병합한다. 문서만 바꾸는 커밋은 main에 바로 푸시한다
- 시크릿·변수: 배포는 H 트랙에서 설정(`DEPLOY_ENABLED`, `AWS_ROLE_ARN`, `AWS_REGION`). 그 전까지 배포 워크플로는 실행되지 않는다.
- Vercel: 프로젝트 루트 `frontend`, 환경 변수 `NEXT_PUBLIC_API_BASE_URL`

## 4. 확인한 것과 못 한 것

| 항목 | 상태 |
| --- | --- |
| `uv sync`, `ruff check`·`format --check`, `mypy --strict`, `pytest` (6 통과, 골든 xfail 2건) | **확인함** |
| `make contracts`(OpenAPI 생성 → TS 타입 생성), `pnpm typecheck`, `eslint`, `next build`, 계약 차이 검사 | **확인함** |
| `compose.yml` 문법(`docker compose config`) | **확인함** |
| `docker compose up`, Dockerfile 빌드 | **확인 못 함** (이 작업 환경에는 Docker 클라이언트만 있고 데몬이 없다). 첫 `make up`에서 확인하고 고친다 |
| GitHub Actions 워크플로 실행 | **확인 못 함** (저장소에 올린 뒤 첫 PR에서 확인) |
| `.claude/agents`의 `effort` 줄 | Claude Code 버전에 따라 무시될 수 있다. 무시되면 세션 기본값을 확인한다 |
| Elexon System Prices 경로 | 확인 못 함. 이 작업 환경에서 Elexon 호스트에 접속할 수 없다. B-08이 공식 문서로 확인한다 |

골든 테스트의 xfail 두 건은 의도다. C-01, C-02가 구현되면 `strict=True`라서 XPASS가 실패로 잡히고, 그때 xfail 표시를 지운다.

## 5. 에이전트 지침

저장소 루트 `CLAUDE.md`가 모든 에이전트가 처음 읽는 파일이다. 세부 규칙은 다음 문서에 있다.

| 문서 | 내용 |
| --- | --- |
| `CLAUDE.md`(루트) | 읽을 순서, 명령, 절대 규칙, 공통 코딩 규칙, 보안, 커밋·브랜치·PR 규칙. 세션이 자동으로 읽는다 |
| `backend/CLAUDE.md`, `frontend/CLAUDE.md` | 해당 폴더에서 작업할 때 자동으로 읽히는 Python·TypeScript 규칙 |
| `.claude/skills/orchestrate/SKILL.md` | `/orchestrate` skill. 세 역할, 한 작업의 흐름, 병렬 규칙, 사람에게 묻는 것, 개입 지점 |
| `.claude/skills/orchestrate/TASK_BRIEF_TEMPLATE.md` | Orchestrator가 Implementer에게 주는 지시서 양식(skill 폴더에 함께 둠) |
| `.claude/agents/*.md` | Implementer·Verifier 정의와 보고 형식 |
| `.claude/skills/handoff/`, `.claude/skills/resume/` | 세션 인계: `/handoff`가 `docs/work/HANDOFF.md`를 다시 쓰고, `/resume`이 새 세션에서 그것을 실제 상태와 대조해 이어받는다. `SessionStart` 훅이 시작·요약 직후 HANDOFF를 보여 준다 |

### 왜 이렇게 나눴나

| 종류 | 위치 | 쓰임 |
| --- | --- | --- |
| 늘 지킬 규칙 | `CLAUDE.md`(루트·폴더별) | 세션이 자동으로 읽는다. 코딩·커밋 규칙, 금지 사항 |
| 역할 | `.claude/agents/` | 모델·노력·도구를 파일에 고정. Verifier는 Edit·Write가 없다 |
| 반복 절차 | `.claude/skills/orchestrate/` | 사람이 `/orchestrate`로 부를 때만 실행(`disable-model-invocation`). 절차와 양식을 한 폴더에 묶음 |
| 강제 | `.claude/settings.json`, CI | 지침이 아니라 장치로 막는다. 비밀·원본 자료 읽기, 위험한 git·rm 명령, 커밋 검사 |

### 오케스트레이션 시작 방법

```bash
claude --model opus        # Orchestrator 세션. 세션 안에서 /effort high
> /orchestrate C-01 C-02 C-03 C-04
```

Orchestrator는 `docs/work/STATUS.md`에서 선행이 끝난 작업을 확인하고, 지시서를 만들어 `implementer`에게 주고, 끝나면 `verifier`에게 독립 검증을 맡기고, 통과하면 PR을 연다. 병합은 사람이 한다.

처음 병렬로 돌릴 수 있는 작업(파일이 겹치지 않음): C-01~C-04, A-01, A-03, A-05, E-01은 A-01 뒤, F-01, G-01, H-01. 파일을 공유하는 `pyproject.toml`·`openapi.json`·`09_DECISIONS.md`는 한 번에 한 작업만 바꾼다.

## 6. 첫 푸시

`CovLens-Project/covlens`에 `initial commit` 하나로 올린다. 올리기 전 확인:

- 추적 대상에 원본 자료·비밀 값·모델 파일이 없는지(`secrets-and-data` 검사와 같은 규칙을 로컬에서 먼저 돌린다)
- `docs/`(기획 문서의 캡처 77장 포함 약 9MB)가 함께 올라간다
- 커밋 꼬리말: 세션이 안내한 `Co-Authored-By`, `Claude-Session`
