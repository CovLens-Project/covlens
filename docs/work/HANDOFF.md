# 세션 인계

마지막 갱신: 2026-12-17 08:05 KST · Orchestrator 세션(클라우드, Opus · High) · main `b2f0ef7`

## 지금 어디까지

관문 3을 확인했다. 가짜 LLM으로 CASE-1~3가 API·작업 큐·실제 노드를 거쳐 처음부터 발행까지 돈다(`backend/tests/e2e/`, #99). 두 멈춤, 다섯 재개 경로, 자동 발행, 다음 기간 규칙 재사용도 확인했다. 이때 드러난 설계 빈틈 4건(I-47)은 D-43으로 정하고 #101·#102로 고쳤다. e2e xfail은 0개다. 화면 G-08(초안 편집·발행본·감사)도 #100으로 병합됐다. 이어서 document.ingest 처리기(#103, 등록하면 색인·번역까지 처리)와 검토 화면 후속(#104, 누락 유형 승인·교차참조 불일치 카드), 규칙 반려 상태(#106)와 결정 대상 검사·새 판 무효화(#105, D-44), Elexon 시장가 어댑터(#107, D-45, I-27 해결)를 병합했다. 배포 자동화(H-02·H-03)는 아직이다.

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- 7회차 평가는 상훈이 말할 때만 돌린다(맥북 열고 Claude 앱 켠 상태, 약 45분, `caffeinate`). 활용형·xref 비율·참고 문서 번호 오인식을 고친 뒤에 돌린다.
- 용어집 별칭·draft 번역어 도메인 검토(I-28, I-46)
- XREF-04·05 정답 원문 확인(advisor 진단: 05는 `SC4`), E-06 정답 세트 원문 확인(`verified: false`)
- 기존: 브랜치 보호, AWS 준비 스크립트 실행(12-17 아직 안 함, H-02 전)

## 다음에 할 일 (순서대로)

1. **등록 경로 남은 것.** I-01 시연 시드, 실제 COD 입력 경로(API, I-47 남은 것). 처리기 후속: `reclaim_stale`로 실패한 판이 `running`에 남는 문제(D-44 후보), 실패 표시가 예외를 내면 원래 예외 보존, `test_ingest_handler`의 fixture를 conftest로.
2. **요청 이유 구조.** `resolve_rules`가 모호성 설명(LLM 문장)을 `why`에 그대로 넣는다. `why`는 코드로 두고 설명은 impact로 옮길지 검토.
3. **H-02 운영 compose, H-03 배포 워크플로.** `infra/`라 needs-human이다. AWS 준비 스크립트를 실행했는지 상훈에게 확인한다.
4. **I-47·D-39~D-42 후속**
   - 평가 `_payload_for`에 `expected_formula`를 넘기고, eval RULE-03을 정리한다.
   - 골든 `slot_key`를 정리한다.
   - `cell:` 근거 방어
   - 교차참조 요청을 닫는 e2e
   - `compare._clause_evidence` 공개
   - 오류 코드 라벨 정리
   - `publications.review_comment`
   - 후속 조치 스냅숏 보강
   - check_xref 결과 캐시
   - 매핑 철회 개념
5. **평가 개선 뒤 PC 7회차.** 개선 대상은 활용형("해지하는"), xref 불일치 표시 20~31%, VL-05·VL-17 수치 번호 오인식, AT-15 조항 감소, AT-06 `Anexo VII` 중복이다. 7회차는 VL 자리가 둘로 바뀐 것까지 반영해서 돌린다.
6. **I-02.** CASE-1~3를 실제 문서와 실제 API로 돌린다(상훈 PC, API 키 필요).
7. **화면 계약 메모**
   - RunCounts의 excluded·unevaluated(#62)
   - follow-up log kind(#74)
   - period_label·자산 달력(#75)
   - rules_label(#77)
   - `{"error"}` 핸들러 통일
   - timezone·code 검증
   - model_mapping config_key

## 최근 결정·이슈

- D-37 판정 행 하나에 산식 묶음, 승인 없는 정전 청구는 판단 불가
- D-38 해석별 결과 미리 계산
- D-39 검토 게이트 상태 계약, 결정 처리 방식
- D-40 초안 검증 재사용, 발행 방어
- D-41 검토 API 제출 검증, 보완 대기 기록(`review_submitted` 감사 이벤트)
- D-42 초안 편집은 새 버전, 발행은 최신 버전과 `ResumePayload.publish_request`
- D-43 제안 매핑으로 1차 판정, VL 규칙 셋(최소·목표·모델 가정), 교차참조 확인, 누락 유형은 커버리지
- I-46 평가 3~6회차와 advisor 진단
- I-47 관문 3 테스트가 찾은 빈틈 4건(해결)

## 환경 메모

- **Postgres.** 컨테이너 재시작 시 `pg_ctlcluster 16 main start`. 테스트 DB는 `covlens_test_<id>`(+ `CREATE EXTENSION vector`), URL은 `postgresql+psycopg://covlens:covlens@localhost:5432/...`.
- **moto S3.** PATH에 없을 수 있다. `uvx --from 'moto[server]' moto_server -p 9000` 또는 uv 캐시의 `moto_server`를 쓴다. 안 떠 있으면 storage·documents·reports 테스트가 setup 오류를 낸다.
- **worktree.** `/home/claude/wt/<ID>`. 만든 뒤 `uv sync --extra dev`와 `pnpm install --frozen-lockfile`을 한다(`make contracts`에 필요). 지시서는 `/home/claude/briefs/`에 있다.
- **git.** `git fetch origin main` 뒤 `git update-ref refs/remotes/origin/main FETCH_HEAD`를 한다(추적 참조가 낡기 때문). push는 `git -c push.negotiate=true push`로 한다. 하위 에이전트 커밋 꼬리말이 Sonnet으로 나오면 푸시 전 Opus 5.5로 고친다.
- **PC(RC).** 폴더는 `/Users/noohss/Documents/noohss/project`. 평가 DB는 PC Docker postgres에 있다(6회차 `covlens_eval_v6`·`_ext_v6`). RC는 원문 본문을 옮기지 않고, 저장소에 커밋·푸시하지 않는다.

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
