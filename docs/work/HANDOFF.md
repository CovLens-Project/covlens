# 세션 인계

마지막 갱신: 2026-12-16 12:05 KST · Orchestrator 세션(클라우드, Opus · High) · main 기준 `621b59c` 이후 문서 커밋

## 지금 어디까지

1단계 첫 묶음(1-a: A-01, C-01, F-01) 구현과 Verifier 검증이 모두 "통과"로 끝났다. PR #3·#4·#5에 `verified` 라벨을 달았지만 CI `agent` 작업이 MinIO 이미지 문제(I-07)로 실패해서 아직 병합되지 않았다. 수리 PR #6이 사람 병합을 기다린다.

## 진행 중인 작업

| 작업 | 브랜치 · worktree | 상태 | 다음 행동 |
| --- | --- | --- | --- |
| A-01 | feat/A-01-db-models · /home/claude/wt/A-01 | 검증 통과, PR #3 | PR #6 병합 뒤 main을 브랜치에 병합해 푸시 → CI 재실행 → automerge |
| C-01 | feat/C-01-vl-formulas · /home/claude/wt/C-01 | 검증 통과, PR #4 | 위와 같음 |
| F-01 | feat/F-01-api-contract · /home/claude/wt/F-01 | 검증 통과, PR #5 | 위와 같음 |

## 열린 PR

| PR | 작업 | 라벨 | 기다리는 것 |
| --- | --- | --- | --- |
| #3 | A-01 | verified | CI 초록(PR #6 뒤) |
| #4 | C-01 | verified | CI 초록(PR #6 뒤) |
| #5 | F-01 | verified | CI 초록(PR #6 뒤) |
| #6 | CI MinIO 이미지 교체, `.gitignore` 수정 | needs-human | 상훈 병합(`.github/` 변경) |

## 사람에게서 기다리는 것

- PR #6 병합(`.github/` 변경이라 사람 병합 규칙)
- F-01 라벨 사전(`packages/contracts/labels.ko.json`)의 새 한국어 문구 확인(기획 문서에 대응 문구가 없던 것들)
- 0단계 남은 것: Vercel 연결, 로컬 `make up` 한 번, AWS·도메인 준비 여부

## 다음에 할 일 (순서대로)

1. PR #6 병합 확인 → 각 worktree에서 `git merge main` 후 푸시 → PR #3·#4·#5 CI 통과 → automerge 병합 확인 → STATUS `done`, worktree 정리
2. 묶음 1-b: `/orchestrate C-02 C-03 C-04` (계획서 §4). C-02는 골든 CASE-3의 xfail을 지운다
3. 묶음 1-c: A-03, A-05, G-01. A-03은 CI의 MinIO(버킷 `covlens-test`)를 쓴다
4. 묶음 1-d: C-05, A-02, E-01. **A-02 지시서에 `sqlalchemy[asyncio]` 추가와 async 세션 테스트를 넣는다(I-09)**
5. 묶음 1-e: A-04, G-02, H-01. F-03 지시서에는 I-11(재시도 시 409)을 넣는다

## 최근 결정·이슈

- I-07 MinIO 이미지 사라짐 → bitnamilegacy/minio (PR #6)
- I-08 `.gitignore` `models/`가 db/models를 가림 → `/models/` (PR #6)
- I-09 `greenlet` 없음 → A-02에서 `sqlalchemy[asyncio]`
- I-10 `ingest_status` 값, `projects.code` 유일을 04에 반영
- I-11 failed 재시도와 활성 실행 유일 색인 → F-03에서 409
- 04: `ingest_status(queued·running·done·failed)`, `projects.code` 유일 추가

## 환경 메모

- 클라우드 Orchestrator 컨테이너: Docker 데몬 없음. PostgreSQL 16 + pgvector 0.6.0을 apt로 설치해 `pg_ctlcluster 16 main start`로 띄운다(사용자 covlens/covlens SUPERUSER, DB `covlens`, `covlens_test`). 컨테이너가 새로 뜨면 `apt-get install -y postgresql-16-pgvector`부터 다시 한다.
- worktree: `/home/claude/wt/<작업ID>`(작업마다 `uv sync --extra dev`, F 트랙은 `pnpm install`). 지시서 사본: `/home/claude/briefs/`(컨테이너 디스크라 사라질 수 있음. 양식은 `.claude/skills/orchestrate/TASK_BRIEF_TEMPLATE.md`)
- git 작성자: 박상훈 `133759257+noohsss@users.noreply.github.com`(저장소 설정). push는 `git -c push.negotiate=true push`
- 이 세션에서 GitHub 병합 API 직접 호출은 막힌다(I-03). 병합은 `verified` 라벨 + automerge 워크플로로만
- `.env`는 아직 없음. 2단계 첫 `make eval` 전에 Claude가 상훈 PC 로컬 폴더에 만들고 알린다

## 주의

- `tests/db`는 실제 Postgres가 필요하고 `TEST_DATABASE_URL`의 `public` 스키마를 비운다. 개발 DB(`covlens`)를 가리키게 하지 않는다
- Implementer는 커밋 꼬리말을 세션 모델 이름(Sonnet 5.5)으로 쓸 수 있다. 문제 아님
- 문서만 바꾸는 커밋은 main 직접 푸시, 코드·설정은 브랜치 + PR(상훈 규칙)
