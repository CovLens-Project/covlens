# 세션 인계

마지막 갱신: 2026-12-16 22:25 KST · Orchestrator 세션(클라우드, Opus · High) · main `c83c670`

## 지금 어디까지

검색 품질 5회차(PC, 잠정) 게이트 전부 통과: Recall@8 96.8%, 시연 조항 100%, ko→es 100%, holdout 9/9(`docs/reviews/eval_2026-12-16.md` 5회차, I-46). 남은 실패 RET-30은 #88로 고침(6회차에서 확인). D-02 접수 단계(버전 선택·입력 묶음 고정) #89 병합, CASE-1 버전 선택 xfail 해제.

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- 6회차 평가는 상훈이 말할 때만(맥북 열고 Claude 앱 켠 상태, 약 45분, `caffeinate`)
- 용어집 별칭·draft 번역어 도메인 검토(I-28, I-46)
- XREF-04·05 정답 원문 확인(advisor 진단: 05는 `SC4`), E-06 정답 세트 원문 확인(`verified: false`)
- 기존: 브랜치 보호, B-08 Elexon(I-27), H-01 AWS 스크립트

## 다음에 할 일 (순서대로)

1. F-03 쓰기(접수·미리보기·재개): `graph/intake_plan.plan_intake` 재사용, `runs.reason` 기록.
2. D-04(골든 xfail 2개 남음), 그다음 F-04·F-05(publish 본문 comment·follow_ups → `create_follow_ups`), document.ingest 워커(번역 B-09 연결, 색인은 `patterns_for(role)`). D-03은 B-08 Elexon 막힘.
3. D-02 Verifier 참고 지적: 재시도 시 input_set 고아 행 가능, 실행 대상 항목 칸이 없어 사업 설정 전체 항목 사용, CASE JSON `effective_to`(포함 끝) vs DB `valid_to`(제외 끝) 규약을 문서 등록 때 맞출 것.
4. (상훈 지시 시) PC 6회차: 새 DB `covlens_eval_v6`·`_ext_v6`. 확인할 것 RET-30·RET-34·RET-17·20 순위, holdout 유지, xref 표시 비율, VL-05·VL-17·AT-15 조항.
5. 평가 남은 것: xref 불일치 표시 20~31%, outline 프로필이 본문 수치를 번호로 잡음, AT-15 조항 115→19, AT-06 `Anexo VII` 중복, 짧은 표제어 활용형("해지하는") 미확장.
6. 화면 계약 메모: RunCounts excluded·unevaluated(#62), PublishRequest(#70), follow-up log kind(#74), period_label·자산 달력(#75), rules_label(#77), `{"error"}` 핸들러 통일, timezone·code 검증, model_mapping config_key.

## 최근 결정·이슈

- D-36 용어집 원어 벡터 확장·역할별 조항 프로필·aliases
- I-46 3~5회차와 advisor 진단

## 환경 메모

- **Postgres.** 컨테이너 재시작 시 `pg_ctlcluster 16 main start`. 테스트 DB `covlens_test_<id>`(+ `CREATE EXTENSION vector`), URL은 `postgresql+psycopg://covlens:covlens@localhost:5432/...`.
- **moto S3.** PATH에 없을 수 있다: `uvx --from 'moto[server]' moto_server -p 9000` 또는 uv 캐시의 `moto_server`. 안 떠 있으면 storage·documents 테스트 51건이 setup 오류.
- **worktree** `/home/claude/wt/<ID>`, `uv sync --extra dev`, `pnpm install --frozen-lockfile`. 지시서 `/home/claude/briefs/`(holdout 원본 `briefs/data/holdout_items.yaml`).
- **git.** `git fetch origin main` 뒤 `git update-ref refs/remotes/origin/main FETCH_HEAD`(추적 참조가 낡음). push는 `git -c push.negotiate=true push`. 하위 에이전트 커밋 꼬리말이 Sonnet으로 나오면 푸시 전 Opus 5.5로 고친다.
- **PC(RC).** 폴더 `/Users/noohss/Documents/noohss/project`. 평가 DB는 PC Docker postgres: 3회차 `covlens_eval`·`_ext`, 4회차 `covlens_eval_v4`·`_ext_v4`·`_v4b`, 5회차 `covlens_eval_v5`·`_ext_v5`. 확장 매니페스트 3회차 사본 `dataset/eval_sources.round3.yaml`. RC는 원문 본문을 옮기지 않고 저장소에 커밋·푸시하지 않는다.

## 주의

- 평가 holdout 항목(RET-32~40)은 게이트 지표에서 빠진다. 4회차와 비교할 때 게이트는 31개 기준.
- 용어집 `aliases`는 검색 확장 전용이다. 번역·번역 검사에 쓰면 안 된다(D-36).
- 이전 인계의 주의(테스트 DB public 스키마 비움, 골든 strict xfail, MSW 모듈 상태, 목 모드 변수, needs-human 경로)는 그대로 유효.
