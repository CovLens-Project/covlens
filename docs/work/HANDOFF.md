# 세션 인계

마지막 갱신: 2026-12-17 10:05 KST · Orchestrator 세션(클라우드, Opus · High) · main `83e5557`

## 지금 어디까지

부가 API(F-06)와 부가 화면(G-09)을 끝냈다. 조회 4개 #108(D-46), 규칙·실행 #109(D-48), 문서 관리 #110(D-47), 화면 #111·#113. 시연 자료 시드 I-01도 #112로 병합했다(D-49). 실제 전체 실행(I-02) 점검표는 `docs/demo/CHECKLIST.md`. 남은 것은 로컬 PC에서 시드·실제 실행(I-02), 대본 정리(I-03), 배포(H-02·H-03).

## 진행 중인 작업

없음

## 열린 PR

없음

## 사람에게서 기다리는 것

- **I-02 진행 결정(카드).** 로컬 PC에서 시드와 CASE-1~3 실제 실행. 예상 비용 약 3~6달러(실행당 `LLM_BUDGET_USD_PER_RUN=2`). 프로젝트 책임자가 `.env`의 `ANTHROPIC_API_KEY`를 직접 넣어야 한다.
- 7회차 평가는 프로젝트 책임자가 말할 때만(로컬 PC, 약 45분, `caffeinate`).
- 용어집·번역어 도메인 검토(I-28, I-46), XREF-04·05·E-06 정답 원문 확인(`verified: false`).
- AWS 준비 스크립트 실행과 API 도메인 선택(sslip.io 추천, 미정). H-02 전.

## 다음에 할 일 (순서대로)

1. **I-02(승인 시).** 로컬 PC의 RC에 `docs/demo/CHECKLIST.md` 0~4 순서를 지시. 매니페스트는 로컬 PC `SOURCES_DIR/demo_manifest.yaml`(저장소 밖). AT-13은 D-49(원본 PDF + 사람이 옮긴 발췌 docx 별도 문서). 결과는 `docs/reviews/`, 이슈는 ISSUE_LOG.
2. **I-03 대본 정리**(I-02 뒤).
3. **H-02·H-03**(프로젝트 책임자 AWS 실행 뒤, needs-human).
4. **F-06·G-09 후속**
   - 매핑 상세에 조항 근거·계약 값 칸(계약 `MappingDetail` 확장), 규칙 근거 `page_image_url`·`bbox` 채우기
   - 실적 서버 집계 질의(`bucket=month`, D-48 남은 것)
   - 조항 종류·지표 코드 라벨 절
   - `DocumentUpdate` 역할, `DocumentVersionUpdate` 판 라벨·언어·재배포 여부
   - 번역 재요청 진행 중 상태 칸
   - 판 비교 같은 조항 번호 중복, 판 삭제 경합 창(D-47)
   - 시드 파일 단위 실패 경로 테스트, 오류 출력의 상대 경로·예외 트레이스
   - 목 데이터 영어 조각("mock check …", "Mock clause …") 정리
5. 이전 후속(그대로): `reclaim_stale` 판 상태, 요청 이유 `why` 구조, `compare._clause_evidence` 공개, `market_snapshots` 유니크 제약, 평가 개선 뒤 7회차, 화면 계약 메모(RunCounts excluded 등).

## 최근 결정·이슈

- D-44 규칙 반려 상태, 결정 대상 검사, 새 판 무효화
- D-45 Elexon 경로·나누기·요약·출처
- D-46 P1 조회 "최신" 기준, is_mock 파생
- D-47 문서 판 관리(번역 재요청 작업 `clause.translate`, 삭제 기준)
- D-48 실패한 실행 다시 시도, 실적 조회 확장
- D-49 시연 시드 매니페스트, AT-13 발췌 등록
- I-27 해결(Elexon은 로컬 PC의 RC로 실제 시험)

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
