# 세션 인계

마지막 갱신: 2026-12-16 20:15 KST · Orchestrator 세션(클라우드, Opus · High) · main `7a4b57f`

## 지금 어디까지

검색 품질 개선 4차까지 병합. 4회차 평가(PC, 잠정): Recall@8 93.5%(기준 90 통과), xref 제안 대상 10.1(l) 통과, 재색인 재현 31/31 일치. 시연 조항 95.7%·ko→es 80%는 RET-16 한 건으로 미달 → 상훈이 A안(용어집 국문 별칭) 선택, 별칭 전에 만든 검증 질의(RET-32~40, holdout)와 별칭을 병합(#86, #87). **5회차는 상훈이 "실험은 아직 하지 말자"고 해 보류.** 화면 계약 API는 F-02 자산(#73), F-03 조회(#76)·이력·감사(#81), F-06 대시보드(#78)·후속 조치(#80) 병합.

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- 5회차 평가 시작 지시(맥북을 열고 Claude 앱이 켜진 상태여야 함. 약 45분, 뚜껑을 닫으면 잠자기로 멈춤)
- 용어집 별칭·draft 번역어 도메인 검토(I-28, I-46)
- XREF-04·05 정답이 틀렸다는 advisor 진단(05는 `SC4`가 맞다는 것)을 원문으로 확인(I-46)
- E-06 정답 세트 원문 확인(`verified: false`), 기존 항목(이전 인계 참고): 브랜치 보호, B-08 Elexon(I-27), H-01 AWS 스크립트

## 다음에 할 일 (순서대로)

1. (상훈 지시 시) PC 5회차: main 받기 → (a) 기존·(b) 확장 매니페스트 새 DB(`covlens_eval_v5`, `_ext_v5`)에 색인·`make eval LAYER=retrieval`·`LAYER=xref`, `caffeinate`로 감싸기. 보고는 4회차와 나란히 + `ref_recall_at_8_holdout`(별칭 전 작성 질의) 따로. PC 매니페스트에 `AT-06` 키가 있어야 holdout이 매핑된다. 결과는 `docs/reviews/eval_2026-12-16.md`에 5회차로, I-46 갱신.
2. 평가 남은 것: xref 불일치 표시 20~31%(정상 참조 정답 늘린 뒤 `_MIN_SHARED_KEYWORDS` 조정), 참고 문서 outline 프로필이 본문 수치(`93.4`, `14.7`)를 번호로 잡음, AT-15 조항 115→19 확인, 참고 문서의 문서 간 참조를 "깨짐"이 아닌 별도 상태로, AT-06 `Anexo VII` 선언부 중복(P2). 정의 조항에서 별칭 자동 생성(B안)은 문서가 늘어날 때.
3. D-02 intake(골든 xfail `select_versions`), 이어서 F-03 쓰기(runs.reason 기록), F-04·F-05(publish 본문 comment·follow_ups → `create_follow_ups`), document.ingest 워커(번역 B-09 연결, 색인은 `patterns_for(role)` 사용).
4. 화면 계약 메모: RunCounts excluded·unevaluated(#62), PublishRequest(#70), follow-up log kind 노출(#74), period_label·자산 달력(#75, D-35), rules_label 화면 라벨(#77), 일반 예외 핸들러 `{"error"}` 통일, timezone·code 입력 검증, model_mapping config_key 전환.

## 최근 결정·이슈

- D-33 키워드 OR·엄격 채점, D-34 자산 등록, D-35 점검 달력·대시보드·후속 조치, D-36 용어집 원어 벡터 확장·역할별 조항 프로필
- I-44 2회차, I-45 자동 병합 경합(#71 재시도), I-46 3·4회차와 advisor 진단

## 환경 메모

- **Postgres.** 컨테이너 재시작 시 `pg_ctlcluster 16 main start`. 테스트 DB `covlens_test_<id>`(+ `CREATE EXTENSION vector`), URL은 `postgresql+psycopg://covlens:covlens@localhost:5432/...`.
- **moto S3.** PATH에 없을 수 있다: `uvx --from 'moto[server]' moto_server -p 9000` 또는 uv 캐시의 `moto_server`. 안 떠 있으면 storage·documents 테스트 51건이 setup 오류.
- **worktree** `/home/claude/wt/<ID>`, `uv sync --extra dev`, `pnpm install --frozen-lockfile`. 지시서 `/home/claude/briefs/`(holdout 원본 `briefs/data/holdout_items.yaml`).
- **git.** `git fetch origin main` 뒤 `git update-ref refs/remotes/origin/main FETCH_HEAD`(추적 참조가 낡음). push는 `git -c push.negotiate=true push`. 하위 에이전트 커밋 꼬리말이 Sonnet으로 나오면 푸시 전 Opus 5.5로 고친다.
- **PC(RC).** 폴더 `/Users/noohss/Documents/noohss/project`. 평가 DB는 PC Docker postgres: 3회차 `covlens_eval`·`_ext`, 4회차 `covlens_eval_v4`·`_ext_v4`·`_v4b`. 확장 매니페스트 3회차 사본 `dataset/eval_sources.round3.yaml`. RC는 원문 본문을 옮기지 않고 저장소에 커밋·푸시하지 않는다.

## 주의

- 평가 holdout 항목(RET-32~40)은 게이트 지표에서 빠진다. 4회차와 비교할 때 게이트는 31개 기준.
- 용어집 `aliases`는 검색 확장 전용이다. 번역·번역 검사에 쓰면 안 된다(D-36).
- 이전 인계의 주의(테스트 DB public 스키마 비움, 골든 strict xfail, MSW 모듈 상태, 목 모드 변수, needs-human 경로)는 그대로 유효.
