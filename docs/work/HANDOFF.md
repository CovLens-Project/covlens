# 세션 인계

마지막 갱신: 2026-12-16 13:50 KST · Orchestrator 세션(클라우드, Opus · High) · main `d4044d5`

## 지금 어디까지

2단계 묶음 2-a(B-01·B-04·B-06, PR #22~#24)와 2-b(B-07·E-02·G-03, PR #25~#27)가 병합됐다. B-08(Elexon)은 이 작업 환경에서 Elexon 호스트가 막혀 뒤로 미뤘다(I-27). 상훈 요청으로 Vercel 연동을 준비 중이다. 저장소는 상훈이 공개로 바꿨고(I-29), 배포 화면용 목 서버 모드 PR #28이 자동 병합을 기다린다(D-25).

## 진행 중인 작업

| 작업 | 브랜치 · worktree | 상태 | 다음 행동 |
| --- | --- | --- | --- |
| 목 모드(작업 ID 없음) | `chore/web-preview-mocks` · `/home/claude/wt/web-preview` | Verifier 통과, `verified` | 병합 뒤 worktree 정리, 상훈에게 Vercel 연결 안내 |

## 열린 PR

| PR | 작업 | 라벨 | 기다리는 것 |
| --- | --- | --- | --- |
| #28 | 브라우저 목 서버 모드, `frontend/vercel.json` | verified | CI 뒤 자동 병합 |

## 사람에게서 기다리는 것

- Vercel 프로젝트 연결: vercel.com/new에서 저장소 가져오기, Root Directory `frontend`, 환경 변수 `NEXT_PUBLIC_API_MOCKING=enabled`(#28 병합 뒤)
- main 브랜치 보호를 켤지(공개 저장소라 이제 가능). 켜면 CLAUDE.md "걸 수 없다" 문구와 문서 직접 푸시 규칙을 같이 고쳐야 한다
- B-08용 Elexon 호스트 허용 환경(프로젝트 설정의 네트워크)
- 라벨 사전 새 문구 확인, 로그인 "시연 코드" 칸 필요 여부, AWS 스크립트 실행(H-01), 용어집 draft 번역어 확정(I-28)

## 다음에 할 일 (순서대로)

1. #28 병합 확인 → worktree 정리 → 상훈에게 Vercel 연결 순서 다시 짧게
2. 묶음 2-c: B-02 조항 분할, E-03 규칙 추출 프롬프트, E-04 원인·초안 프롬프트, 화면은 G-04 규칙 화면(`IMPLEMENTATION_PLAN.md` §4, 2-e·2-f의 G는 한 칸씩 밀림)
   - B-02는 B-01의 `TextBlock.lines` 단서(글자 크기·굵기·bbox)로 제목을 찾고 DOCX 머리글은 뺀다(I-26)
3. 2-d: B-03, B-05, D-01(임계 경로). D-01 지시서에 I-21·I-22 반영
4. 미뤄 둔 지시서 메모
   - F-02: 업로드 크기 검사·413(I-17), `alg: none` 회귀 테스트(I-24), 쪽 이미지 `bboxes` 단위 확정(G-03은 0~1 비율로 가정), 폴더 목록 API 필요 여부(G-03은 문서 목록에서 계산)
   - H-02: `JWT_SECRET` 32바이트(I-24), SSM·S3 CORS 확인, 실제 bge-m3로 B-04 실모델 테스트(I-25), CORS에 Vercel 도메인
   - B-07 후속: 모의 원본 CSV 열 이름이 추정값. D-02/D-05 연결 때 실제 파일과 맞춘다
   - `make eval` 전: `pricing.py` 단가(I-22), 상훈 PC에 `.env` 생성 후 알림

## 최근 결정·이슈

- D-25: 백엔드 연결 전 배포 화면은 브라우저 목 서버(`NEXT_PUBLIC_API_MOCKING`)
- I-25: B-04 분할 토크나이저 512 잘림 → 분리(해결)
- I-26: B-01 줄 단서·DOCX 표 보강(해결)
- I-27: Elexon 호스트 차단으로 B-08 연기(열림)
- I-28: E-02 용어집 draft 강제·출처 오류·약어 오탐(해결, draft 확정은 사람)
- I-29: Vercel Hobby 조직 비공개 저장소 불가 → 저장소 공개(진행 중)

## 환경 메모

- **Docker 없음.** PostgreSQL 16 + pgvector(apt). 컨테이너 재시작 시 `pg_ctlcluster 16 main start`(covlens/covlens). 새 컨테이너면 `apt-get install -y postgresql-16-pgvector`부터.
  - 작업별 테스트 DB `covlens_test_<id>`: a03 a05 g01 c05 a02 e01 a04 b01 b04 b06 b07 e02
- **로컬 S3.** `uvx --from 'moto[server]' moto_server -p 9000` 백그라운드. `S3_ENDPOINT_URL=http://localhost:9000 AWS_ACCESS_KEY_ID=minioadmin AWS_SECRET_ACCESS_KEY=minioadmin`. CI는 진짜 MinIO.
- **worktree.** `/home/claude/wt/<작업ID>`. 만든 뒤 `uv sync --extra dev`, 프론트는 `pnpm install --frozen-lockfile`.
- **`uv run --extra dev`**로 부른다(그냥 `uv run`은 dev 도구를 지움).
- **지시서.** `/home/claude/briefs/`(컨테이너 디스크). `common.md`는 묶음마다 제목만 바꾼다. 여러 문서에 걸친 규칙은 05 §1·09와 대조(I-20, I-23).
- **git.** 작성자 박상훈(저장소 설정). push는 `git -c push.negotiate=true push`. `origin/main` 추적 참조가 갱신 안 될 때가 있어 `git pull`한 로컬 main을 기준으로.
- **GitHub 권한.** 병합 API와 저장소 설정 변경은 세션에서 막힌다(사람이 함). Verifier 통과 뒤에만 `verified`.
- **네트워크.** Elexon 호스트 403(I-27).

## 주의

- `tests/db`·`tests/api`는 `TEST_DATABASE_URL`의 `public` 스키마를 비운다. 개발 DB를 가리키지 않는다.
- 골든 strict xfail 4개는 D-02·D-04 구현 때 실패로 바뀐다. 가정한 함수 이름을 실제에 맞추고 xfail을 뗀다.
- 프론트 목 모드는 `NEXT_PUBLIC_API_BASE_URL`이 비어 있어야 목 주소를 쓴다. 백엔드 연결 때 두 변수를 같이 바꾼다.
- 문서만 바꾸는 커밋은 main 직접 푸시, 코드·설정은 브랜치 + PR. `.github`·`.claude`·`CLAUDE.md`·`infra/`·`09_DECISIONS.md`를 건드린 PR은 needs-human.
