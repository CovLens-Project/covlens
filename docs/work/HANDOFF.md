# 세션 인계

마지막 갱신: 2026-12-17 19:00 KST · Orchestrator 세션(클라우드, Opus · High) · main `d0d71a8`

## 지금 어디까지

I-02 뒤 후속 개선(배포·대본 제외)을 끝냈다(I-50). #136~#143 병합: 발행 없이 종료(D-57), 로컬 compose `.env`, 발행본 시장 요약, 실적 월별 집계·표(D-58), 매핑을 쓰는 규칙(서버·화면). 남은 단계는 배포(H-02·H-03, AWS 대기)와 시연 대본(I-03, 보류)이다.

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- AWS 사양 결정 카드(int8 임베딩+평가 후 medium 추천 / large 필요할 때만 / medium+스왑)와 AWS 준비 스크립트(infra/aws 01~08) 실행. H-02 전에 필요하다. 로컬 PC에 AWS CLI가 아직 없다.
- 7회차 평가: 프로젝트 책임자가 말할 때만 돌린다(로컬 PC, 약 45분, `caffeinate`).
- 용어집·번역어 도메인 검토(I-28, I-46). XREF-04·05와 E-06 정답의 원문 확인(`verified: false`). CASE-3 `xref:7.1(e)` 행이 실제 불일치인지 원문 확인.

## 다음에 할 일 (순서대로)

1. AWS 결정과 준비 결과(탄력적 IP, API 주소, 성공 여부)를 받으면 H-02로 간다.
2. **I-03 대본 정리는 보류.** 프로젝트 책임자가 다시 말할 때만 한다. 참고용 실행 ID는 CASE-2 `fdd9c7ae`, CASE-3 `21d09e11`.
3. **H-02·H-03**(AWS 실행 뒤, needs-human).
4. **후속 후보(작은 것)**
   - `market_unavailable` 경고를 DB에 저장해 발행본에 싣기(#138에서 뺌)
   - 실적 문서 판이 겹치면 월별 합계가 부풀 수 있음(#139)
   - 종료 대화상자: 409가 나면 상태 재조회로 대화상자가 닫혀 오류가 안 보임(#140)
   - `used_by` 근거(basis) 경로 테스트, 근거 조회 경량화(#142)
   - 로그인 화면 목 모드 안내(`mock_mode` 라벨의 시험 계정 표시)를 둘지 프로젝트 책임자에게 확인
   - Watchlist 구조 저장(D-xx 제안), 날짜형 준수 값 API, FollowUpFinding item_key, 규칙·커버리지 "기록만" 표시
   - `DocumentUpdate` 역할, 번역 재요청 상태, 판 비교 중복, 시드 실패 경로 테스트

## 최근 결정·이슈

- D-57 발행 대기·보완 대기 실행을 그래프 재개 없이 끝냄(`:reject`)
- D-58 실적 월별 합계·평균은 서버가 냄(`bucket=month`)
- I-50 해결: I-02 뒤 후속 개선(#136~#143)
- Elexon을 쓰는 이유는 `docs/planning/03_DATA_PLAN.md`에 적었다

## 환경 메모

- **Postgres.** 컨테이너 재시작 시 `pg_ctlcluster 16 main start`. 테스트 DB는 `covlens_test_<id>`(+ `CREATE EXTENSION vector`), URL은 `postgresql+psycopg://covlens:covlens@localhost:5432/...`.
- **moto S3.** PATH에 없을 수 있다. `uvx --from 'moto[server]' moto_server -p 9000` 또는 uv 캐시의 `moto_server`를 쓴다. 안 떠 있으면 storage·documents·reports 테스트가 setup 오류를 낸다.
- **worktree.** `/home/claude/wt/<ID>`. 만든 뒤 `uv sync --extra dev`와 `pnpm install --frozen-lockfile`을 한다(`make contracts`에 필요). 지시서는 `/home/claude/briefs/`에 있다.
- **git.** `git fetch origin main` 뒤 `git update-ref refs/remotes/origin/main FETCH_HEAD`를 한다(추적 참조가 낡기 때문). push는 `git -c push.negotiate=true push`로 한다. 하위 에이전트 커밋 꼬리말이 Sonnet으로 나오면 푸시 전 Opus 5.5로 고친다.
- **PC(RC).** 폴더는 로컬 작업 폴더의 `project/`. 평가 DB는 PC Docker postgres에 있다(6회차 `covlens_eval_v6`·`_ext_v6`). RC는 원문 본문을 옮기지 않고, 저장소에 커밋·푸시하지 않는다.

## 주의

- e2e 테스트(`tests/e2e`, 약 30초)는 moto S3와 테스트 DB가 필요하다. graph 테스트는 실행마다 자기 사업을 쓴다(공유 VL 사업 오염 방지).
- VL 항목 키는 이제 `availability_minimum:availability_pct:vl.margin_to_min`이다(대표 규칙 기준).
- 09 결정은 PR에 섞지 말고 main에 직접 넣는다. 섞이면 `needs-human`이 된다.
- 발행 경로: `publish_gate`와 `publish`는 상태의 `draft_id`가 아니라 같은 input set의 최신 초안을 쓴다(D-42).
- 일반 보완은 재개 작업이 없다. `:resume-after-supplement`가 `review_submitted` 감사 이벤트의 결정 id로 재개한다(D-41).
- `GET /publications/{id}`는 S3 묶음을 읽는다. 테스트에서 storage 오버라이드가 필요하다.
- 평가 holdout(RET-32~40)은 게이트 지표에서 빠진다. 용어집 `aliases`는 검색 확장 전용이다(D-36).
- 이전 인계의 주의(테스트 DB public 스키마 비움, 골든 strict xfail, MSW 모듈 상태, 목 모드 변수, needs-human 경로)는 그대로 유효하다.

- **Elexon.** 클라우드 컨테이너는 Elexon이 계속 막혀 있다(프로젝트가 Built-in 환경). 실제 응답 시험은 사람 PC에서 `backend/scripts/elexon_smoke.py`로 한다.
