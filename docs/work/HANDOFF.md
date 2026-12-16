# 세션 인계

마지막 갱신: 2026-12-16 15:20 KST · Orchestrator 세션(클라우드, Opus · High) · main `8192387` 뒤 이 커밋

## 지금 어디까지

2단계 묶음 2-f까지 병합됐다: E-05 평가 실행기(#46), G-07 체크리스트·검토 화면(#48), F-02 사업·문서·업로드 API(#47). 그 전 2-e(B-09 #41, E-06 #42, G-06 #45)와 자동 병합 수정(#43)도 병합. 상훈이 RAG 평가 진행 여부를 물어 E-05를 앞당겼다. 실제 검색 평가는 원본·bge-m3가 있는 상훈 PC에서 아직 돌리지 않았다. 다음은 검색 평가 실행과 D-02.

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- 상훈이 쓰던 사본 저장소 `noohsss/covlens`는 지워도 됨
- E-06 정답 세트 원문 확인(항목 모두 `verified: false`, I-38)
- main 브랜치 보호를 켤지(켜면 CLAUDE.md "걸 수 없다" 문구와 문서 직접 푸시 규칙을 같이 고친다)
- B-08용 Elexon 호스트 허용 환경(I-27)
- 라벨 사전 새 문구 확인, 로그인 "시연 코드" 칸 필요 여부, AWS 스크립트 실행(H-01), 용어집 draft 번역어 확정(I-28), 질문 대상·금지 표현 목록 확정(I-32)

## 다음에 할 일 (순서대로)

1. 상훈 PC에서 검색 평가 1회: 평가 DB(이름에 `eval`) + `alembic upgrade head`, `SOURCES_DIR/eval_sources.yaml`(DATA_INVENTORY 기준 작성), `EMBEDDER=bge-m3`·`BGE_M3_PATH`, `make eval LAYER=retrieval`, 이어서 `LAYER=xref`(비용 0). 요약 표는 `docs/reviews/eval_{날짜}.md`로
2. D-02 intake(골든 xfail `select_versions` 2개를 실제 테스트로). D-03은 B-08이 막혀 있어 시장가격을 뺀 범위로 할지 정한다
3. 다음 묶음 후보: F-03 실행 API(D-02 뒤), E-07 평가 러너 확장, G-08 초안·발행 화면, document.ingest 워커 처리기(F-02가 만든 작업을 처리, B-09 번역 연결 포함)
4. 미뤄 둔 지시서 메모
   - F 트랙: 업로드 413(I-17), `alg: none` 회귀(I-24), 계약 빈칸(I-31, I-35, I-38 G-06, I-39 G-07: 요청 표지·revise 입력·잠금 코드·reject 결과), 작업 큐 payload와 `InvalidResume` 재시도 불가 규칙(I-34), `waiting_supplement`는 API가 상태만 갱신(I-34)
   - D-03: 사람 확인 판단은 `clause_refs.mismatch`로(`check_note`에 `resolved_to_enclosing`도 들어감, I-33)
   - E-05/평가: B-05 숫자 갈래 부분 문자열 일치(I-33), 전문 검색 AND 결합 재현율
   - H-02: `JWT_SECRET` 32바이트, SSM·S3 CORS, 실제 bge-m3(I-25), CORS에 Vercel 도메인
   - `make eval` 전: `pricing.py` 단가(I-22), 상훈 PC에 `.env` 생성 후 알림

## 최근 결정·이슈

- D-26: 업로드 등록 때 sha256은 API가 계산, 크기 상한은 라우트에서 413
- D-27: 쪽 그림 키 `pages/{sha256}/{n}.png`
- D-28: 평가 실행기는 저장소 밖 매니페스트와 평가 전용 DB
- I-36: 자동 병합 라벨 경로 해결(#43)
- I-38: 2-e 기록, I-39: 2-f 기록(한국어 질의의 키워드 갈래 약함, 규칙 층 계산 정답 미달, G-07 계약 빈칸)

## 환경 메모

- **Docker 없음.** PostgreSQL 16 + pgvector(apt). 컨테이너 재시작 시 `pg_ctlcluster 16 main start`(covlens/covlens). 새 컨테이너면 `apt-get install -y postgresql-16-pgvector`부터.
  - 작업별 테스트 DB `covlens_test_<id>`: a03 a05 g01 c05 a02 e01 a04 b01 b04 b06 b07 e02 b02 e03 e04 b03 b05 d01 g05 b09 g06 e05 f02 g07. 새 DB는 `CREATE EXTENSION vector`까지
- **로컬 S3.** `uvx --from 'moto[server]' moto_server -p 9000` 백그라운드. `S3_ENDPOINT_URL=http://localhost:9000 AWS_ACCESS_KEY_ID=minioadmin AWS_SECRET_ACCESS_KEY=minioadmin`. CI는 진짜 MinIO.
- **worktree.** `/home/claude/wt/<작업ID>`. 만든 뒤 `uv sync --extra dev`, 프론트는 `pnpm install --frozen-lockfile`.
- **`uv run --extra dev`**로 부른다(그냥 `uv run`은 dev 도구를 지움).
- **지시서.** `/home/claude/briefs/`(컨테이너 디스크). `common.md`는 묶음마다 제목만 바꾼다.
- **git.** 작성자 박상훈(저장소 설정). push는 `git -c push.negotiate=true push`. `origin/main` 추적 참조가 갱신 안 될 때가 있어 `git pull`한 로컬 main을 기준으로.
- **GitHub 권한.** 병합 API와 저장소 설정 변경은 세션에서 막힌다. Verifier 통과 뒤에만 `verified`. #43 이후 라벨이 CI보다 늦어도 병합된다. 병합이 안 되면 automerge 실행 로그의 판정 줄을 본다.
- **네트워크.** Elexon 호스트 403(I-27), `*.vercel.app` 403.
- **Vercel.** 프로젝트 `aia-gent3/covlens`, Root Directory `frontend`, `NEXT_PUBLIC_API_MOCKING=enabled`. `ignoreCommand`는 마지막 배포 커밋(`VERCEL_GIT_PREVIOUS_SHA`)과 비교, 없으면 빌드.

## 주의

- `tests/db`·`tests/api`·`tests/graph`·`tests/worker`는 `TEST_DATABASE_URL`의 `public` 스키마를 비운다. 개발 DB를 가리키지 않는다. 폴더끼리 병렬 실행하면 충돌할 수 있다.
- 골든 strict xfail 4개는 D-02·D-04 구현 때 실패로 바뀐다. 가정한 함수 이름(`graph.nodes.intake.select_versions`, `graph.nodes.resolve_rules.find_cross_reference_findings`)을 실제에 맞추고 xfail을 뗀다. D-01의 노드 파일은 `run(state)`만 있다.
- 프론트 테스트에서 MSW 모의 상태(예: `mocks/runs.ts`)는 모듈 상태라 테스트마다 초기화한다(#36 CI 실패 원인).
- 프론트 목 모드는 `NEXT_PUBLIC_API_BASE_URL`이 비어 있어야 목 주소를 쓴다. 백엔드 연결 때 두 변수를 같이 바꾼다.
- 문서만 바꾸는 커밋은 main 직접 푸시, 코드·설정은 브랜치 + PR. `.github`·`.claude`·`CLAUDE.md`·`infra/`·`09_DECISIONS.md`를 건드린 PR은 needs-human.
