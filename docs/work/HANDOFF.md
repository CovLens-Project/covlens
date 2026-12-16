# 세션 인계

마지막 갱신: 2026-12-16 13:10 KST · Orchestrator 세션(클라우드, Opus · High) · main `30e7d5a`

## 지금 어디까지

1단계 묶음 1-a~1-e가 끝났다. 남은 것은 H-01(PR #20, infra라 상훈 병합)뿐이다. 관문 1 중 코드로 확인할 수 있는 것은 통과했다(13:05 확인): `make golden` 16 passed·4 xfailed(4건은 D-02·D-04 대기), 빈 DB에서 마이그레이션 성공(표 39개), 계약 재추출이 커밋본과 같음. Vercel 미리보기는 0단계 Vercel 연결이 안 돼 확인하지 못했다.

## 진행 중인 작업

| 작업 | 브랜치 · worktree | 상태 | 다음 행동 |
| --- | --- | --- | --- |
| H-01 | `docs/H-01-aws-setup` · `/home/claude/wt/H-01` | Verifier 통과, CI 통과 | 상훈 병합 뒤 worktree 정리, STATUS done |

## 열린 PR

| PR | 작업 | 라벨 | 기다리는 것 |
| --- | --- | --- | --- |
| #20 | H-01 AWS 준비 문서·스크립트 | verified, needs-human | 상훈 병합(`infra/` 변경) |

## 사람에게서 기다리는 것

- PR #20 병합
- 라벨 사전(`labels.ko.json`) 새 문구 확인: `reason_code`, `nav`, `shell`, F-01 문구, G-02의 `auth`·`auth_error`
- 0단계 남은 것: Vercel 연결(관문 1의 미리보기 확인), 로컬 `make up` 한 번, AWS 계정·도메인 준비 여부(H-01 스크립트 실행은 사람)
- 로그인 캡처 01의 "시연 코드" 칸: API에 없어 만들지 않음. 필요하면 알려 달라고 함

## 다음에 할 일 (순서대로)

1. 정리 PR(chore, 작업 ID 없음): `frontend/tsconfig.tsbuildinfo`를 `.gitignore`에 넣고 추적 해제(I-18), Makefile의 `uv run`을 `uv run --extra dev`로(I-24). Verifier를 거쳐 `verified`
2. 2단계 묶음 2-a: B-01 텍스트 추출, B-04 임베더, B-06 엑셀 읽기(`IMPLEMENTATION_PLAN.md` §4). 지시서는 `common.md`의 분기 커밋만 바꾸고 새로 쓴다
3. 2-b부터: B-07·B-08·E-02. B-08은 Elexon 경로를 공식 문서로 확인
4. 미뤄 둔 지시서 메모
   - F-02: 업로드 크기는 등록 때 `head().size`로 검사, 넘으면 삭제 + 413(I-17). 재시도 409는 F-03(I-11). `alg: none` 토큰 거부 회귀 테스트 한 줄(I-24)
   - D-01: 워커 슬롯 DB 오류 처리와 회수된 작업 no-op 경고(I-21), `llm_calls` 기록을 async로 바꿀지(I-22)
   - H-02: `JWT_SECRET` 32바이트 이상 검사(I-24), SSM 경로 읽기와 S3 CORS 헤더는 첫 실행으로 확인(PR #20 설명)
   - 2단계 `make eval` 전: `pricing.py` 단가 확인(I-22), 상훈 PC에 `.env` 생성 후 알림

## 최근 결정·이슈

- D-24: 구조화 출력은 `beta.messages.create` + 직접 Pydantic 검증(E-01)
- I-09 해결(A-02의 `sqlalchemy[asyncio]`), I-16 해결(#11 병합)
- I-19: 승인 문서를 뺀 CASE-2 재실행의 사유는 4개(MATERIAL_DEVIATION 포함)
- I-20: E-01 지시서가 D-12와 반대로 예산 초과를 막게 함 → 경고만으로 고침
- I-21: 워커 슬롯이 DB 일시 오류에 조용히 줄어듦(D-01에서)
- I-22: E-01 동기 기록·단가 가정
- I-23: G-02 지시서가 05 §1 역할 위계를 빠뜨림 → 검토자 메뉴 6개로 고침
- I-24: A-04 뒤 확인할 것(JWT 비밀 길이, `uv run --extra dev`, alg none 테스트, tests/api가 DB 필요)

## 환경 메모

- **Docker 없음.** PostgreSQL 16 + pgvector를 apt로 설치했다. 컨테이너가 재시작되면 `pg_ctlcluster 16 main start`(사용자 covlens/covlens). 새 컨테이너면 `apt-get install -y postgresql-16-pgvector`부터.
  - DB: `covlens`, `covlens_test`, 작업별 `covlens_test_<id>`(이미 있는 것: a03 a05 g01 c05 a02 e01 a04)
- **로컬 S3.** `uvx --from 'moto[server]' moto_server -p 9000`을 백그라운드로 띄운다. 환경 변수 `S3_ENDPOINT_URL=http://localhost:9000 AWS_ACCESS_KEY_ID=minioadmin AWS_SECRET_ACCESS_KEY=minioadmin`. CI는 진짜 MinIO.
- **worktree.** `/home/claude/wt/<작업ID>`. 만든 뒤 `uv sync --extra dev`, 프론트 작업은 `pnpm install`과 `frontend/node_modules/@covlens/contracts` 링크 확인(`../../../packages/contracts`).
- **`uv run`.** `--extra dev` 없이 부르면 dev 도구가 빠진다(I-24). `uv run --extra dev ...`로 부른다.
- **지시서.** `/home/claude/briefs/`(컨테이너 디스크라 사라질 수 있음). 양식은 `.claude/skills/orchestrate/TASK_BRIEF_TEMPLATE.md`. 권한·예산처럼 여러 문서에 걸친 규칙은 05 §1과 09를 대조해 적는다(I-20, I-23).
- **git.** 작성자 박상훈 `133759257+noohsss@users.noreply.github.com`(저장소 설정). push는 `git -c push.negotiate=true push`.
- **병합.** 병합 API 직접 호출은 막힌다. Verifier 통과 뒤에만 `verified` 라벨. automerge가 PR별 concurrency라 여러 PR이 같이 끝나도 된다.
- **`.env`.** 아직 없다. 2단계 첫 `make eval` 전에 상훈 PC 로컬 폴더에 만들고 알린다.

## 주의

- `tests/db`와 이제 `tests/api`도 `TEST_DATABASE_URL`의 `public` 스키마를 비운다. 개발 DB(`covlens`)를 가리키게 하지 않는다.
- 골든의 strict xfail 4개는 D-02·D-04가 구현되면 실패로 바뀐다. 그때 가정한 함수 이름(`graph.nodes.intake.select_versions` 등)을 실제 API에 맞춰 xfail을 뗀다.
- typecheck·build 뒤 `frontend/tsconfig.tsbuildinfo`가 바뀌면 `git checkout --`로 되돌린다(정리 PR 전까지).
- 문서만 바꾸는 커밋은 main 직접 푸시, 코드·설정은 브랜치 + PR. `.github`·`.claude`·`CLAUDE.md`·`infra/`·`09_DECISIONS.md`를 건드린 PR은 needs-human.
