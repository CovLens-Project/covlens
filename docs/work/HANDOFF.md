# 세션 인계

마지막 갱신: 2026-12-17 17:45 KST · Orchestrator 세션(클라우드, Opus · High) · main `63a71a5`

## 지금 어디까지

I-02(실제 문서·실제 API 전체 실행)를 끝냈다. 4회차까지 판정이 01 §6과 일치했다. 화면 대조에서 나온 표시 문제(I-49)는 #129~#135로 고쳤다. 마지막 확인 실행 2개(`fdd9c7ae`, `21d09e11`)의 판정과 숫자도 같았다. 기록은 `docs/reviews/i02_2026-12-17.md` §6~§9에 있다. 누적 비용은 2.60달러다. 남은 단계는 배포(H-02·H-03)다. 대본 정리(I-03)는 보류다.

## 진행 중인 작업

| 작업 | 브랜치 · worktree | 상태 | 다음 행동 |
| --- | --- | --- | --- |
| G-08 COD 지연 표기 | fix/G-08-cod-delay-display · /home/claude/wt/G08D | verified, 자동 병합 대기 | 병합되면 worktree 정리 |
| D-08 초안 입력 쉼표 | fix/D-08-draft-number-grouping · /home/claude/wt/D08N | verified, 자동 병합 대기 | 병합되면 worktree와 DB `covlens_test_d08n` 정리 |

## 열린 PR

| PR | 작업 | 라벨 | 기다리는 것 |
| --- | --- | --- | --- |
| #134 | G-08 COD 지연 표기 통일 | verified | CI 뒤 자동 병합 |
| #135 | D-08 초안 입력 쉼표·소수점 꼬리 | verified | CI 뒤 자동 병합 |

## 사람에게서 기다리는 것

- 7회차 평가: 프로젝트 책임자가 말할 때만 돌린다(로컬 PC, 약 45분, `caffeinate`).
- 용어집·번역어 도메인 검토(I-28, I-46). XREF-04·05와 E-06 정답의 원문 확인(`verified: false`). CASE-3 `xref:7.1(e)` 행이 실제 불일치인지 원문 확인.
- AWS 준비 스크립트 실행과 API 도메인 선택. H-02 전에 필요하다.

## 다음에 할 일 (순서대로)

1. #134·#135 병합을 확인하고 worktree를 정리한다.
2. **I-03 대본 정리는 보류.** 프로젝트 책임자가 하지 말라고 했다(12-17 17:37). 다시 말할 때만 한다. 참고용 시연 실행 ID는 CASE-2 `fdd9c7ae`, CASE-3 `21d09e11`.
3. **H-02·H-03**(프로젝트 책임자의 AWS 실행 뒤, needs-human).
4. **I-02 후속 후보**
   - 발행 대기 실행 종료 API(`7c46fe62`가 waiting_publish로 남음)
   - Watchlist 구조 저장(D-xx 제안)
   - 발행본 시장 요약 블록
   - 날짜형 준수 값을 API가 직접 준다
   - 가설 숫자 코드 검증
   - FollowUpFinding item_key
   - 규칙·커버리지 "기록만" 표시
   - 03 §2.3·05 §2.5 표 갱신
   - compose env_file
   - `lib/format.ts`의 `"${value} ${unit}"` 함수가 한국어 단위를 띄운다(쓰는 곳 확인)
5. **F-06·G-09 후속**: 이전 인계와 같다. 매핑 상세 근거 칸, 실적 서버 집계, `DocumentUpdate` 역할, 번역 재요청 상태, 판 비교 중복, 시드 실패 경로 테스트, 목 데이터 영어 조각.

## 최근 결정·이슈

- D-50~D-56: I-02 수정. 실제 COD 출처(D-50), 잠금 갱신·번역 묶음(D-51), 재계산 행 삭제·기준·기한(D-52), 재개 재시도·초안 잘림(D-53), 판정 무관 유형은 기록만(D-54), 요청 없는 확인·거절 뒤 재계산(D-55), COD 부속 항목·형제 조항 교차참조 행(D-56)
- I-48 해결: I-02 실행·판정
- I-49 해결: 화면 대조 표시 문제(#129~#135)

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
