# 세션 인계

마지막 갱신: 2026-12-16 12:40 KST · Orchestrator 세션(클라우드, Opus · High) · main `f183907`

## 지금 어디까지

1단계 묶음 1-a(A-01·C-01·F-01)와 1-b(C-02·C-03·C-04)는 main에 병합됐다. main 기준 백엔드 테스트 174개가 통과하고 골든 xfail은 없다. 묶음 1-c(A-03·A-05·G-01)는 구현과 Verifier 검증을 마쳤다. 지금은 PR #12·#13·#14의 CI와 자동 병합을 기다린다.

## 진행 중인 작업

| 작업 | 브랜치 · worktree | 상태 | 다음 행동 |
| --- | --- | --- | --- |
| A-03 | feat/A-03-s3-storage · /home/claude/wt/A-03 | 검증 통과, PR #12 | CI 통과 → automerge. 병합 뒤 worktree 정리 |
| A-05 | feat/A-05-settings-logging · /home/claude/wt/A-05 | 재검증 통과(마스킹 보강 97afd8b), PR #14 | 위와 같음 |
| G-01 | feat/G-01-design-shell · /home/claude/wt/G-01 | 검증 통과, PR #13 | 위와 같음 |

## 열린 PR

| PR | 작업 | 라벨 | 기다리는 것 |
| --- | --- | --- | --- |
| #11 | automerge concurrency를 PR별로(I-16) | needs-human | 상훈 병합(`.github` 변경) |
| #12 | A-03 | verified | CI 초록 → automerge |
| #13 | G-01 | verified | CI 초록 → automerge |
| #14 | A-05 | verified | CI 초록 → automerge |

#11이 병합되기 전에는 여러 PR이 같이 CI를 마치면 automerge 실행이 취소될 수 있다(I-16). 그런 PR은 main을 브랜치에 병합해 다시 푸시하면 CI가 다시 돌고 병합된다.

## 사람에게서 기다리는 것

- PR #11 병합
- F-01 라벨 사전(`labels.ko.json`)의 새 한국어 문구 확인. C-03의 `reason_code` 절과 G-01의 `nav`·`shell` 절도 같이 봐 주시면 좋다
- 0단계 남은 것: Vercel 연결, 로컬 `make up` 한 번, AWS·도메인 준비 여부

## 다음에 할 일 (순서대로)

1. #12·#13·#14 병합 확인 → STATUS `done`, worktree 정리(`git worktree remove`)
2. 정리 PR(chore): `frontend/tsconfig.tsbuildinfo`를 `.gitignore`에 넣고 추적 해제(I-18)
3. 묶음 1-d: C-05(골든 하네스), A-02(워커), E-01. **A-02 지시서에 `sqlalchemy[asyncio]` 추가와 async 세션 테스트를 넣는다(I-09)**
4. 묶음 1-e: A-04, G-02, H-01. G-02는 메뉴 href 확정, `page.tsx` 중첩 `<main>`과 한국어 문구 정리(G-01 Verifier 참고)
5. F-02 지시서에 업로드 크기 검사를 넣는다. 등록 때 `head().size`로 보고, 넘으면 삭제 + 413(I-17). F-03 지시서에는 재시도 409를 넣는다(I-11)

## 최근 결정·이슈

- D-23: 시연 경보 정책 값(VL 여유 5%, 중요 괴리 10%, 모의 정책), 정책 버전 = `alert_policy` 절 해시, `judge(JudgeInput)` 입력 모양
- I-12: CI가 lint까지 못 간 채 A-01이 수동 병합됨 → PR #7. Verifier는 전체 검사 결과 줄을 붙인다
- I-13: 산식 결과 타입에 date 추가(C-02)
- I-14: 경보 임계값 이름·단위를 비율로 통일(C-04 ↔ C-03)
- I-15: 병렬 작업이 테스트 DB를 공유 → 작업별 DB `covlens_test_<id>`
- I-16: automerge 실행 취소 → PR #11
- I-17: 서명 PUT은 크기 상한 불가 → F-02에서 검사
- I-18: worktree 프론트 링크 끊김, `tsbuildinfo` 추적

## 환경 메모

- **Docker 없음.** PostgreSQL 16 + pgvector 0.6.0을 apt로 설치했다. 컨테이너가 재시작되면 꺼지므로 `pg_ctlcluster 16 main start`로 다시 켠다(사용자 covlens/covlens SUPERUSER).
  - DB: `covlens`, `covlens_test`, 작업별 `covlens_test_<id>`
  - 컨테이너가 새로 뜨면 `apt-get install -y postgresql-16-pgvector`부터 다시 한다.
- **로컬 S3.** MinIO 다운로드가 막혀 있어서 `uvx --from 'moto[server]' moto_server -p 9000`을 백그라운드로 띄워 대신한다. 테스트 환경 변수는 `S3_ENDPOINT_URL=http://localhost:9000`, `AWS_ACCESS_KEY_ID=minioadmin`, `AWS_SECRET_ACCESS_KEY=minioadmin`이다. CI는 진짜 MinIO다.
- **worktree.** `/home/claude/wt/<작업ID>`에 둔다. 만든 뒤 `uv sync --extra dev`, F·G 트랙은 `pnpm install`까지 하고 `frontend/node_modules/@covlens/contracts` 링크를 확인한다(I-18).
- **지시서.** `/home/claude/briefs/`에 있다. 컨테이너 디스크라 사라질 수 있다. 양식은 `.claude/skills/orchestrate/TASK_BRIEF_TEMPLATE.md`.
- **git 작성자.** 박상훈 `133759257+noohsss@users.noreply.github.com`(저장소 설정). push는 `git -c push.negotiate=true push`.
- **병합.** GitHub 병합 API 직접 호출은 막힌다(I-03). Verifier 통과 뒤에만 `verified` 라벨을 단다. Verifier를 거치지 않은 PR에 라벨을 달려고 하면 auto mode가 막는다. 그런 PR은 상훈에게 병합을 요청한다.
- **`.env`.** 아직 없다. 2단계 첫 `make eval` 전에 Claude가 상훈 PC 로컬 폴더에 만들고 알린다.

## 주의

- `tests/db`는 `TEST_DATABASE_URL`의 `public` 스키마를 비운다. 개발 DB(`covlens`)를 가리키게 하지 않는다.
- 나란히 도는 작업이 같은 값을 주고받으면 두 지시서에 같은 필드 이름과 단위를 적는다(I-14).
- Implementer 커밋 꼬리말의 모델 이름(Opus·Sonnet)이 섞일 수 있다. 문제 아님.
- 문서만 바꾸는 커밋은 main 직접 푸시, 코드·설정은 브랜치 + PR(상훈 규칙). `.github`·`.claude`·`CLAUDE.md`·`infra/`·`09_DECISIONS.md`를 건드린 PR은 needs-human이다.
