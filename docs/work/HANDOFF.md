# 세션 인계

마지막 갱신: 2026-12-18 08:45 KST · Orchestrator 세션(클라우드, Opus · High) · main `0b2adef`

## 지금 어디까지

화면 모양을 팀 프로토타입 화면과 같게 맞췄다(G-10, D-59). 필요한 저장 값은 읽기 응답에 실었다(D-60). #144·#145 병합, 기록은 I-51. 이어서 로컬 PC 실제 API 시험 뒤 화면 정리(G-12, #148~#152)와 번역 검사 표기 차이(#156·#157)를 끝냈다. 번역은 통과 1,170, 검사 실패 2(I-52). 남은 단계는 배포(H-02·H-03, AWS 대기)와 시연 대본(I-03, 보류)이다.

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- AWS 사양 결정 카드(int8 임베딩+평가 후 medium 추천 / large 필요할 때만 / medium+스왑)와 AWS 준비 스크립트(infra/aws 01~08) 실행. H-02 전에 필요하다. 로컬 PC에 AWS CLI가 아직 없다.
- 브라우저 탭 아이콘(favicon)을 팀 로고로 바꿀지(물어봄, 답 없음).
- 7회차 평가: 프로젝트 책임자가 말할 때만 돌린다(로컬 PC, 약 45분, `caffeinate`).
- 용어집·번역어 도메인 검토(I-28, I-46). XREF-04·05와 E-06 정답의 원문 확인(`verified: false`). CASE-3 `xref:7.1(e)` 행이 실제 불일치인지 원문 확인.

## 다음에 할 일 (순서대로)

1. AWS 결정과 준비 결과(탄력적 IP, API 주소, 성공 여부)를 받으면 H-02로 간다.
2. **I-03 대본 정리는 보류.** 프로젝트 책임자가 다시 말할 때만 한다. 참고용 실행 ID는 CASE-2 `fdd9c7ae`, CASE-3 `21d09e11`.
3. **H-02·H-03**(AWS 실행 뒤, needs-human).
4. **후속 후보(작은 것)**
   - 메뉴 "검토 업무" 숫자에 발행 전 결정 합치기(결정 요청 합계 API 필요)
   - AT 해지 요청 시점 당일 경계(`at.termination_right_date`의 `>=`)를 계약 7.1(e) 원문으로 확인
   - G-10 남은 차이(I-51): 접수 2 문서 판 선택 전송, 판단 불가로 접수, 시장 가격 행, MID 정지 열, Watchlist 담당, 원인 조사 연결. 긴급·높음·보통 순위와 계약 연도 기간 표기는 정책이 정해지면
   - `review_tally.decisions`는 발행 뒤 남은 요청도 센다(화면은 검토 대기일 때만 띠를 보임)
   - `market_unavailable` 경고를 DB에 저장해 발행본에 싣기(#138에서 뺌)
   - 실적 문서 판이 겹치면 월별 합계가 부풀 수 있음(#139)
   - 종료 대화상자: 409가 나면 상태 재조회로 대화상자가 닫혀 오류가 안 보임(#140)
   - `used_by` 근거(basis) 경로 테스트, 근거 조회 경량화(#142)
   - Watchlist 구조 저장, 날짜형 준수 값 API, FollowUpFinding item_key, 규칙·커버리지 "기록만" 표시
   - `DocumentUpdate` 역할, 번역 재요청 상태, 판 비교 중복, 시드 실패 경로 테스트

## 최근 결정·이슈

- D-59 화면 모양 기준을 팀 프로토타입 화면으로
- D-60 팀 화면에 필요한 저장 값을 읽기 응답에 싣는다(판정·계산·쓰기 불변)
- I-51 해결: G-10 화면 맞추기와 실제 백엔드 연동 시험, G-11 화면 세부(#146·#147)
- D-61 "AI 번역" 표지, 근거 번역 상태는 읽을 때 값 · D-62 가설 문장 코드 낱말을 화면에서 이름으로 · D-63 대시보드 판정 숫자는 자산별 최신 실행만
- I-52 해결: G-12 화면 정리, 번역 검사 표기 차이(#156·#157), 재번역 결과

## 환경 메모

- **Postgres.** 컨테이너 재시작 시 `pg_ctlcluster 16 main start`. 테스트 DB는 `covlens_test_<id>`(+ `CREATE EXTENSION vector`), URL은 `postgresql+psycopg://covlens:covlens@localhost:5432/...`.
- **moto S3.** PATH에 없을 수 있다. `uvx --from 'moto[server]' moto_server -p 9000` 또는 uv 캐시의 `moto_server`를 쓴다. 안 떠 있으면 storage·documents·reports 테스트가 setup 오류를 낸다.
- **worktree.** `/home/claude/wt/<ID>`. 만든 뒤 `uv sync --extra dev`와 `pnpm install --frozen-lockfile`을 한다(`make contracts`에 필요). 지시서는 `/home/claude/briefs/`에 있다.
- **git.** `git fetch origin main` 뒤 `git update-ref refs/remotes/origin/main FETCH_HEAD`를 한다(추적 참조가 낡기 때문). push는 `git -c push.negotiate=true push`로 한다. 하위 에이전트 커밋 꼬리말이 Sonnet으로 나오면 푸시 전 Opus 5.5로 고친다.
- **PC(RC).** 폴더는 로컬 작업 폴더의 `project/`. 평가 DB는 PC Docker postgres에 있다(6회차 `covlens_eval_v6`·`_ext_v6`). RC는 원문 본문을 옮기지 않고, 저장소에 커밋·푸시하지 않는다.

## 주의

- 화면 비교 기준 캡처는 프로젝트 공유 폴더 `design-serin/live-mac/`, 최신 비교 `design-serin/compare-v2/`. 팀 화면의 '모의' 표시와 AI 대화 창은 옮기지 않는다.
- 라벨 사전에 API enum이 아닌 섹션을 더하면 `backend/tests/domain/test_labels_in_sync.py`의 `NON_ENUM_SECTIONS`에도 등록한다(#144에서 CI 실패).

- e2e 테스트(`tests/e2e`, 약 30초)는 moto S3와 테스트 DB가 필요하다. graph 테스트는 실행마다 자기 사업을 쓴다(공유 VL 사업 오염 방지).
- VL 항목 키는 이제 `availability_minimum:availability_pct:vl.margin_to_min`이다(대표 규칙 기준).
- 09 결정은 PR에 섞지 말고 main에 직접 넣는다. 섞이면 `needs-human`이 된다.
- 발행 경로: `publish_gate`와 `publish`는 상태의 `draft_id`가 아니라 같은 input set의 최신 초안을 쓴다(D-42).
- 일반 보완은 재개 작업이 없다. `:resume-after-supplement`가 `review_submitted` 감사 이벤트의 결정 id로 재개한다(D-41).
- `GET /publications/{id}`는 S3 묶음을 읽는다. 테스트에서 storage 오버라이드가 필요하다.
- 평가 holdout(RET-32~40)은 게이트 지표에서 빠진다. 용어집 `aliases`는 검색 확장 전용이다(D-36).
- 이전 인계의 주의(테스트 DB public 스키마 비움, 골든 strict xfail, MSW 모듈 상태, 목 모드 변수, needs-human 경로)는 그대로 유효하다.

- **Elexon.** 클라우드 컨테이너는 Elexon이 계속 막혀 있다(프로젝트가 Built-in 환경). 실제 응답 시험은 사람 PC에서 `backend/scripts/elexon_smoke.py`로 한다.
