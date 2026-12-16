# 세션 인계

마지막 갱신: 2026-12-17 01:55 KST · Orchestrator 세션(클라우드, Opus · High) · main `3958f69`

## 지금 어디까지

3단계 임계 경로 D-02~D-08 그래프 노드가 모두 병합됐다(#89, #91~#96). 검토·보고서 API F-03 쓰기·F-04·F-05도 병합됐다(#90, #97, #98). 이제 그래프 처음부터 발행까지 API로 진행할 수 있다. 검색 평가 6회차(PC, 잠정)에서 질의 31개와 holdout 9개가 모두 8위 안에 들었다(R@8 100%, `docs/reviews/eval_2026-12-16.md`).

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- 7회차 평가는 상훈이 말할 때만 돌린다(맥북 열고 Claude 앱 켠 상태, 약 45분, `caffeinate`). 활용형·xref 비율·참고 문서 번호 오인식을 고친 뒤에 돌린다.
- 용어집 별칭·draft 번역어 도메인 검토(I-28, I-46)
- XREF-04·05 정답 원문 확인(advisor 진단: 05는 `SC4`), E-06 정답 세트 원문 확인(`verified: false`)
- 기존: 브랜치 보호, B-08 Elexon(I-27), AWS 준비 스크립트 실행 여부 확인(H-02 전)

## 다음에 할 일 (순서대로)

1. **관문 3 확인 테스트.** 가짜 LLM으로 CASE-1~3가 `run.start`부터 발행까지 돈다. 두 멈춤(human_review, publish_gate)을 API(F-04 결정 → F-05 발행)로 넘긴다. 다섯 재개 경로를 확인한다. 막히는 곳은 해당 작업에 수정 PR을 낸다.
2. **G-08 초안·발행 화면.** PUT 요청 `{sections:[{key, sentences:[{text, evidence_ids}]}]}`, 문제 코드 라벨 `draft_issue`(labels.ko.json), 오류 409 `RUN_NOT_WAITING_PUBLISH`·`DRAFT_HAS_ISSUES`(details.issues). 검토 화면(G-07)은 F-04 실제 응답 모양과 오류 코드(D-41)에 맞춘다.
3. H-02 운영 compose(infra/라 needs-human), H-03 배포 워크플로.
4. document.ingest 워커(번역 B-09 연결, 색인은 `patterns_for(role)`), I-01 시연 시드.
5. 후속 묶음
   - D-39: `RuleStatus.REJECTED` 마이그레이션, `RULE_REJECTED` 사유 코드
   - D-41: 결정 대상 행 존재 확인 422, `compare._clause_evidence`를 공개 이름으로, 새 판 등록 시 `waiting_review` 무효화(03 §2.3, `waiting_supplement`는 예외), 오류 코드 라벨
   - D-42: `publications.review_comment` 칸 검토, 후속 조치 스냅숏 판정 이름·원인 메모(F-06)
   - D-03: check_xref LLM 연결, 실제 COD 출처, 재분류·재번역
   - `clause_labels.confidence` 타입
   - 매핑 승인 뒤 재계산
   - explain의 LLM 호출을 트랜잭션 밖으로
6. 평가 개선: 짧은 표제어 활용형("해지하는"), xref 불일치 표시 20~31%, VL-05·VL-17 수치 번호 오인식, AT-15 조항 감소, AT-06 `Anexo VII` 중복. 고친 뒤 PC 7회차(새 DB `covlens_eval_v7`·`_ext_v7`).
7. 화면 계약 메모: RunCounts excluded·unevaluated(#62), follow-up log kind(#74), period_label·자산 달력(#75), rules_label(#77), `{"error"}` 핸들러 통일, timezone·code 검증, model_mapping config_key.

## 최근 결정·이슈

- D-37 판정 행 하나에 산식 묶음, 승인 없는 정전 청구는 판단 불가
- D-38 해석별 결과 미리 계산
- D-39 검토 게이트 상태 계약, 결정 처리 방식
- D-40 초안 검증 재사용, 발행 방어
- D-41 검토 API 제출 검증, 보완 대기 기록(`review_submitted` 감사 이벤트)
- D-42 초안 편집은 새 버전, 발행은 최신 버전과 `ResumePayload.publish_request`
- I-46 평가 3~6회차와 advisor 진단

## 환경 메모

- **Postgres.** 컨테이너 재시작 시 `pg_ctlcluster 16 main start`. 테스트 DB는 `covlens_test_<id>`(+ `CREATE EXTENSION vector`), URL은 `postgresql+psycopg://covlens:covlens@localhost:5432/...`.
- **moto S3.** PATH에 없을 수 있다. `uvx --from 'moto[server]' moto_server -p 9000` 또는 uv 캐시의 `moto_server`를 쓴다. 안 떠 있으면 storage·documents·reports 테스트가 setup 오류를 낸다.
- **worktree.** `/home/claude/wt/<ID>`. 만든 뒤 `uv sync --extra dev`와 `pnpm install --frozen-lockfile`을 한다(`make contracts`에 필요). 지시서는 `/home/claude/briefs/`에 있다.
- **git.** `git fetch origin main` 뒤 `git update-ref refs/remotes/origin/main FETCH_HEAD`를 한다(추적 참조가 낡기 때문). push는 `git -c push.negotiate=true push`로 한다. 하위 에이전트 커밋 꼬리말이 Sonnet으로 나오면 푸시 전 Opus 5.5로 고친다.
- **PC(RC).** 폴더는 `/Users/noohss/Documents/noohss/project`. 평가 DB는 PC Docker postgres에 있다(6회차 `covlens_eval_v6`·`_ext_v6`). RC는 원문 본문을 옮기지 않고, 저장소에 커밋·푸시하지 않는다.

## 주의

- 09 결정은 PR에 섞지 말고 main에 직접 넣는다. 섞이면 `needs-human`이 된다.
- 발행 경로: `publish_gate`와 `publish`는 상태의 `draft_id`가 아니라 같은 input set의 최신 초안을 쓴다(D-42).
- 일반 보완은 재개 작업이 없다. `:resume-after-supplement`가 `review_submitted` 감사 이벤트의 결정 id로 재개한다(D-41).
- `GET /publications/{id}`는 S3 묶음을 읽는다. 테스트에서 storage 오버라이드가 필요하다.
- 평가 holdout(RET-32~40)은 게이트 지표에서 빠진다. 용어집 `aliases`는 검색 확장 전용이다(D-36).
- 이전 인계의 주의(테스트 DB public 스키마 비움, 골든 strict xfail, MSW 모듈 상태, 목 모드 변수, needs-human 경로)는 그대로 유효하다.
