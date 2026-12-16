# 세션 인계

마지막 갱신: 2026-12-16 14:40 KST · Orchestrator 세션(클라우드, Opus · High) · main `b51256a` 뒤 이 커밋

## 지금 어디까지

2단계 묶음 2-c(B-02·E-03·E-04·G-04, PR #29~#31·#33)와 2-d(B-05 #35, G-05 #36, B-03 #37, D-01 #38)가 병합됐다. 그래프 뼈대(D-01)가 들어가 3단계 노드 작업(D-02~)을 시작할 수 있다. Vercel은 `CovLens-Project/covlens`에 연결됐고 Production 배포가 성공했다(목 모드, #34로 첫 배포 건너뛰기 수정). 다음은 묶음 2-e.

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- Vercel Production 화면 확인(이 세션은 vercel.app 접속이 막혀 있어 직접 못 봄). 상훈이 쓰던 사본 저장소 `noohsss/covlens`는 지워도 됨
- 자동 병합의 라벨 이벤트 경로가 `startup_failure`(I-36). 저장소·조직 Actions 설정 확인 또는 `.github` 수정(needs-human)
- main 브랜치 보호를 켤지(켜면 CLAUDE.md "걸 수 없다" 문구와 문서 직접 푸시 규칙을 같이 고친다)
- B-08용 Elexon 호스트 허용 환경(I-27)
- 라벨 사전 새 문구 확인, 로그인 "시연 코드" 칸 필요 여부, AWS 스크립트 실행(H-01), 용어집 draft 번역어 확정(I-28), 질문 대상·금지 표현 목록 확정(I-32)

## 다음에 할 일 (순서대로)

1. 묶음 2-e: B-09 조항 국문 번역(D-22), E-06 평가 정답 세트(초안 Implementer, 확인 사람), G-06 판정표·판정 상세 화면(`IMPLEMENTATION_PLAN.md` §4, G 작업은 한 칸씩 당겨짐)
   - B-09: B-03의 `build_definitions`로 정의어 사전을 프롬프트에 넣는다. E-02의 `llm/translation_check.py`·`glossary.py` 재사용
2. 3단계 노드 준비: D-02 intake(골든 xfail `select_versions` 2개를 실제 테스트로 바꿈). D-03은 B-08이 막혀 있어 `prep_actuals`의 시장가격 부분을 뺀 범위로 할지 정한다
3. 2-f: E-05 `make eval`, F-02 문서·업로드 API, G-07 체크리스트·검토 화면
4. 미뤄 둔 지시서 메모
   - F 트랙: 업로드 413(I-17), `alg: none` 회귀(I-24), 계약 빈칸(I-31, I-35), 작업 큐 payload와 `InvalidResume` 재시도 불가 규칙(I-34), `waiting_supplement`는 API가 상태만 갱신(I-34)
   - D-03: 사람 확인 판단은 `clause_refs.mismatch`로(`check_note`에 `resolved_to_enclosing`도 들어감, I-33)
   - E-05/평가: B-05 숫자 갈래 부분 문자열 일치(I-33), 전문 검색 AND 결합 재현율
   - H-02: `JWT_SECRET` 32바이트, SSM·S3 CORS, 실제 bge-m3(I-25), CORS에 Vercel 도메인
   - `make eval` 전: `pricing.py` 단가(I-22), 상훈 PC에 `.env` 생성 후 알림

## 최근 결정·이슈

- I-30: 조항 하위 표 CASCADE(해결, 마이그레이션 0002)
- I-21: 워커 슬롯 DB 오류 재시도·상한(해결, D-01)
- I-32: E-04 질문 대상·금지 표현은 도메인 확인 필요
- I-33: 2-d Verifier 지적(B-03 하위 항 대체, D-01 `retry_on`) 해결, B-05 숫자 일치는 평가 때
- I-34: D-01 해석(waiting_supplement, 큐 payload, 재개 재시도)
- I-35: G-05 계약 빈칸
- I-36: 자동 병합 라벨 경로 `startup_failure`. CI가 라벨보다 먼저 끝난 PR은 CI 재실행(`POST actions/runs/{id}/rerun`)으로 병합

## 환경 메모

- **Docker 없음.** PostgreSQL 16 + pgvector(apt). 컨테이너 재시작 시 `pg_ctlcluster 16 main start`(covlens/covlens). 새 컨테이너면 `apt-get install -y postgresql-16-pgvector`부터.
  - 작업별 테스트 DB `covlens_test_<id>`: a03 a05 g01 c05 a02 e01 a04 b01 b04 b06 b07 e02 b02 e03 e04 b03 b05 d01 g05. 새 DB는 `CREATE EXTENSION vector`까지
- **로컬 S3.** `uvx --from 'moto[server]' moto_server -p 9000` 백그라운드. `S3_ENDPOINT_URL=http://localhost:9000 AWS_ACCESS_KEY_ID=minioadmin AWS_SECRET_ACCESS_KEY=minioadmin`. CI는 진짜 MinIO.
- **worktree.** `/home/claude/wt/<작업ID>`. 만든 뒤 `uv sync --extra dev`, 프론트는 `pnpm install --frozen-lockfile`.
- **`uv run --extra dev`**로 부른다(그냥 `uv run`은 dev 도구를 지움).
- **지시서.** `/home/claude/briefs/`(컨테이너 디스크). `common.md`는 묶음마다 제목만 바꾼다.
- **git.** 작성자 박상훈(저장소 설정). push는 `git -c push.negotiate=true push`. `origin/main` 추적 참조가 갱신 안 될 때가 있어 `git pull`한 로컬 main을 기준으로.
- **GitHub 권한.** 병합 API와 저장소 설정 변경은 세션에서 막힌다. Verifier 통과 뒤에만 `verified`. 라벨은 PR을 연 직후(CI가 끝나기 전) 다는 것이 안전하다(I-36).
- **네트워크.** Elexon 호스트 403(I-27), `*.vercel.app` 403.
- **Vercel.** 프로젝트 `aia-gent3/covlens`, Root Directory `frontend`, `NEXT_PUBLIC_API_MOCKING=enabled`. `ignoreCommand`는 마지막 배포 커밋(`VERCEL_GIT_PREVIOUS_SHA`)과 비교, 없으면 빌드.

## 주의

- `tests/db`·`tests/api`·`tests/graph`·`tests/worker`는 `TEST_DATABASE_URL`의 `public` 스키마를 비운다. 개발 DB를 가리키지 않는다. 폴더끼리 병렬 실행하면 충돌할 수 있다.
- 골든 strict xfail 4개는 D-02·D-04 구현 때 실패로 바뀐다. 가정한 함수 이름(`graph.nodes.intake.select_versions`, `graph.nodes.resolve_rules.find_cross_reference_findings`)을 실제에 맞추고 xfail을 뗀다. D-01의 노드 파일은 `run(state)`만 있다.
- 프론트 테스트에서 MSW 모의 상태(예: `mocks/runs.ts`)는 모듈 상태라 테스트마다 초기화한다(#36 CI 실패 원인).
- 프론트 목 모드는 `NEXT_PUBLIC_API_BASE_URL`이 비어 있어야 목 주소를 쓴다. 백엔드 연결 때 두 변수를 같이 바꾼다.
- 문서만 바꾸는 커밋은 main 직접 푸시, 코드·설정은 브랜치 + PR. `.github`·`.claude`·`CLAUDE.md`·`infra/`·`09_DECISIONS.md`를 건드린 PR은 needs-human.
