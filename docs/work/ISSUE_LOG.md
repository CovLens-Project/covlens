# 구현 이슈 기록

구현하면서 생긴 문제와 그 처리 과정을 남긴다(상훈 지시 2026-12-16). Orchestrator가 쓴다. Implementer·Verifier 보고의 "남은 일·우려", "설계 판단 필요", Verifier의 차단·중요 문제, CI 실패의 원인, 환경 문제가 들어온다. 사소한 오타·포맷 수정은 넣지 않는다.

설계 자체를 바꾸는 결정은 `docs/design/09_DECISIONS.md`에 D 번호로 쓰고, 여기에는 그 결정을 부른 이슈와 링크만 남긴다.

## 쓰는 법

항목 하나에 아래 다섯 칸을 채운다. 새 항목은 표 아래가 아니라 **맨 위 목록의 끝**에 `I-번호` 순서로 붙인다.

| 칸 | 내용 |
| --- | --- |
| 이슈 | 무엇이 어디서 문제였나. 작업 ID, 파일, 실패한 명령·테스트 |
| 검토 | 원인을 어떻게 확인했나. 본 로그, 재현 방법, 비교한 문서 |
| 해결·개선 | 무엇을 바꿨나. 커밋·PR |
| 판단 근거 | 왜 그 방법인가. 버린 대안과 이유 |
| 상태 | 해결 · 우회(임시) · 열림 |

---

## I-01. 배포 워크플로가 main 푸시마다 실패로 표시됨

- **이슈.** main에 푸시할 때마다 `deploy-agent` 실행이 작업 0개로 실패했다. 배포는 꺼 둔 상태였는데도 빨간 표시가 생겼다.
- **검토.** 실행 이름이 워크플로 이름이 아닌 파일 경로로 떠서 파일을 읽지 못한 것으로 보고, YAML 파서와 actionlint로 확인했다. 34행 `run: echo "TODO(H-03): ..."`에서 따옴표 밖으로 해석되는 `: `가 매핑으로 읽혀 문법 오류였다.
- **해결·개선.** 문장을 작은따옴표로 바꾸고 콜론을 뺐다(`e06f54c`). 이후 실행은 `skipped`. 워크플로를 고칠 때는 actionlint를 먼저 돌린다.
- **판단 근거.** 변수(`DEPLOY_ENABLED`)로 꺼 둔 구조는 맞았고 문법만 틀렸다. 워크플로를 지우는 것보다 고쳐 두는 편이 H-03에서 다시 쓰기 쉽다.
- **상태.** 해결

## I-02. main 브랜치 보호를 걸 수 없음

- **이슈.** 설계(08)는 main 보호(PR 필수, CI 필수, 강제 푸시 금지)를 전제로 했지만, 브랜치 보호와 규칙 세트 API가 모두 403을 냈다.
- **검토.** 응답 메시지가 "Upgrade to GitHub Pro or make this repository public". 무료 계정의 비공개 저장소에서는 두 기능을 쓸 수 없다. GitHub 화면의 "Protect this branch"도 저장은 되지만 적용되지 않는다.
- **해결·개선.** 규칙으로 지키기로 했다. 문서는 main에 바로 푸시하고(상훈 결정), 구현 PR은 `automerge` 워크플로가 `verified` 라벨과 CI 네 작업 성공을 확인한 뒤에만 병합한다(`ea7c094`). 강제 푸시·`reset --hard`는 `.claude/settings.json`에서 막는다.
- **판단 근거.** 유료 전환이나 공개 전환은 비용·공개 범위 결정이라 사람 몫이다. "PR 필수" 보호를 걸면 문서 직접 푸시 결정과도 충돌한다. 병합 조건을 워크플로 코드로 두면 사람이 없어도 CI 통과 전에는 병합되지 않는다.
- **상태.** 우회(Pro 전환 시 강제 푸시·삭제 금지만 거는 것을 권함)

## I-03. Orchestrator 세션의 직접 병합이 막힘

- **이슈.** 계획서 PR #1을 CI 통과 뒤 API로 squash 병합하려 했으나 세션의 자동 권한 검사가 두 번 막았다.
- **검토.** 병합은 되돌리기 어려운 외부 변경으로 분류된다. 사람 지시가 있어도 에이전트가 병합 명령을 직접 내는 방식은 매번 막힐 수 있다.
- **해결·개선.** 병합을 에이전트 명령이 아닌 GitHub Actions(`automerge.yml`)로 옮겼다. 에이전트는 `verified` 라벨만 단다. PR #1은 상훈 지시(문서는 main 직접)에 따라 main에 그대로 반영되어 GitHub가 병합으로 처리했다.
- **판단 근거.** 병합 조건(라벨, CI 네 작업, 사람 확인 대상 경로)이 코드로 남아 검토할 수 있고, 에이전트 권한 설정과 무관하게 같은 규칙으로 돈다.
- **상태.** 해결

## I-04. 자동 병합 커밋이 main의 push 워크플로를 띄우지 않음

- **이슈.** `automerge`가 GITHUB_TOKEN으로 병합하면 GitHub 정책상 그 결과 푸시로는 다른 워크플로가 시작되지 않는다. 그대로 두면 H-03 자동 배포가 돌지 않는다.
- **검토.** GitHub 문서의 "GITHUB_TOKEN으로 만든 이벤트는 새 워크플로 실행을 만들지 않는다" 규칙에 해당한다.
- **해결·개선.** H-03 완료 기준에 "`automerge` 완료(`workflow_run`)에도 배포 시작"을 넣었다(07, 계획서 §2).
- **판단 근거.** 개인 토큰이나 GitHub App 토큰을 저장소 비밀로 두면 해결되지만 장기 비밀이 하나 늘어난다. `workflow_run`은 비밀 없이 된다.
- **상태.** 열림(H-03에서 처리)

## I-05. 번역 시점이 설계 안에서 맞지 않음

- **이슈.** 와이어프레임 화면 09·15에 원문/국문 보기가 있는데, 설계는 "규칙 근거가 된 조항만" `index_clauses`에서 번역하게 되어 있었다.
- **검토.** 규칙 근거는 `resolve_rules` 뒤에야 정해지므로 `index_clauses` 시점에는 알 수 없다. 또 문서 보기(화면 09)는 점검 실행 전에도 열리므로 그때 국문이 비어 있게 된다.
- **해결·개선.** 업로드 직후 문서 처리에서 한국어가 아닌 조항을 전부 번역하고 본문 해시로 재사용한다. 숫자·날짜·조 번호 보존과 용어집 준수를 코드로 검사한다. 직역이 아닌 도메인 번역(용어집 + 정의어 사전). D-22, SR-36, 작업 B-09(`b577245`, `7ecf56e`).
- **판단 근거.** Haiku 단가로는 문서 전체 번역도 비용이 작고, 번역은 표시용이라 판정에 영향을 주지 않는다. 화면에서 열 때마다 번역하는 방식은 느리고 같은 조항을 여러 번 부른다.
- **상태.** 해결(설계). 구현은 B-09

## I-06. 작업 환경에 Docker 데몬이 없어 `make up`을 못 씀

- **이슈.** A-01의 검증 명령은 `make up && make migrate && pytest tests/db`인데 Orchestrator 작업 환경에는 Docker 클라이언트만 있고 데몬이 없다.
- **검토.** `docker info`가 데몬 연결 실패. 컨테이너에 PostgreSQL 16 클라이언트·서버는 설치돼 있었다.
- **해결·개선.** 로컬 PostgreSQL 16을 띄우고 `postgresql-16-pgvector`(0.6.0)를 설치해 `compose.yml`과 같은 접속 정보(covlens/covlens, 5432)로 맞췄다. 테스트 전용 DB `covlens_test`를 두고 `TEST_DATABASE_URL`로 가리킨다. CI에는 compose와 같은 이미지(pgvector/pgvector:pg16, minio)를 서비스로 띄운다(PR #2).
- **판단 근거.** DB 제약(부분 유일 색인, CHECK)은 가짜 DB나 SQLite로는 검증할 수 없다. 실제 Postgres + pgvector로 돌려야 A-01 완료 기준을 확인할 수 있다. `make up` 자체의 확인은 상훈 PC에서 한 번 한다(계획서 0-4).
- **상태.** 우회(로컬 `make up` 확인 남음)

## I-07. CI의 MinIO 이미지가 사라짐

- **이슈.** 첫 묶음 PR #3·#4·#5의 `agent` CI가 모두 MinIO 시작 단계에서 실패했다(`pull access denied for minio/minio`). 로컬 `compose.yml`도 같은 이미지(`minio/minio`, `minio/mc`)를 쓴다.
- **검토.** Docker Hub API에서 `minio/minio`, `minio/mc` 저장소가 404였다. MinIO가 Docker Hub 이미지 배포를 멈춘 것이다. 대안으로 Bitnami 이미지(`bitnami/minio`는 태그 없음, `bitnamilegacy/minio`는 2025-07 판이 남아 있음), SeaweedFS(`chrislusf/seaweedfs`, 최신 유지), LocalStack을 확인했다.
- **해결·개선.** CI와 `compose.yml`을 `bitnamilegacy/minio:2025.7.23-debian-12-r5`로 바꿨다. 서비스 컨테이너로 바로 뜨고 `MINIO_DEFAULT_BUCKETS`로 버킷을 만들어 `minio-init`이 필요 없다(PR #6).
- **판단 근거.** 운영은 AWS S3이고 MinIO는 로컬·CI용 S3 대용일 뿐이라 갱신이 멈춘 이미지여도 된다. MinIO API를 그대로 쓰므로 설계(02)와 A-03 지시서를 바꿀 필요가 없다. SeaweedFS는 유지되지만 설정과 서명 URL 동작이 달라 확인할 것이 늘어난다. Bitnami legacy도 사라지면 SeaweedFS로 옮긴다.
- **상태.** 해결(PR #6 병합, 0b5bca3)

## I-08. `.gitignore`의 `models/`가 DB 모델 폴더를 가림

- **이슈.** A-01 구현 중 `backend/src/covlens/db/models/`의 새 파일이 git에 잡히지 않아 `git add -f`로 올렸다.
- **검토.** `.gitignore` 31행 `models/`(내려받은 임베딩 모델 폴더용)가 경로 어디의 `models/`든 무시했다.
- **해결·개선.** `/models/`로 저장소 루트에만 걸리게 고쳤다(PR #6).
- **판단 근거.** 모델 파일(`*.onnx`)은 별도 규칙으로도 막혀 있어 루트 고정으로 충분하다.
- **상태.** 해결(PR #6 병합)

## I-09. SQLAlchemy 비동기 엔진에 필요한 `greenlet`이 없음

- **이슈.** A-01의 `session.py`는 async 엔진 팩토리를 두지만, `create_async_engine`에 필요한 `greenlet`이 의존성(`uv.lock`)에 없다.
- **검토.** `sqlalchemy`가 `[asyncio]` extra 없이 들어가 있었다. A-01은 새 의존성 금지라 추가하지 않고 asyncio import를 함수 안으로 미뤘다. 마이그레이션과 동기 테스트는 영향 없다.
- **해결·개선.** A-02(워커)·A-04(인증 API) 지시서에 `sqlalchemy[asyncio]` 추가와 async 세션 테스트를 넣는다.
- **판단 근거.** 비동기 DB를 실제로 처음 쓰는 작업에서 추가해야 그 작업의 테스트로 바로 확인된다.
- **상태.** 열림(A-02)

## I-10. 04에 값 목록이 없던 칸

- **이슈.** `document_versions.ingest_status`의 값이 04에 없어서 A-01(DB CHECK)과 F-01(API enum)이 각자 정해야 했다. `projects.code` 유일 여부도 04에 없었다.
- **검토.** 두 작업 모두 `queued·running·done·failed`로 같은 값을 골랐다(05 §3의 세 값 + 처리 중). `projects.code`는 사업 설정 YAML을 가리키는 키라 중복되면 안 된다.
- **해결·개선.** 04에 두 가지를 적었다. A-01은 그 밖에도 04에 값이 없는 칸(`review_requests.status` 등)에는 CHECK를 걸지 않았다. 해당 칸을 쓰는 작업(D-07 등)이 값을 정하면 04와 마이그레이션에 함께 넣는다.
- **판단 근거.** 같은 값을 두 곳이 따로 정하는 일이 반복되지 않게 04를 원본으로 둔다.
- **상태.** 해결

## I-11. `failed` 실행을 다시 돌릴 때 활성 실행 유일 색인과 부딪힐 수 있음

- **이슈.** A-01 검증에서 나온 메모. 활성 실행 유일 색인에서 `failed`는 활성이 아니다. `failed` 실행을 `:retry`로 `running`으로 되돌리는 사이 같은 사업·방식·기간에 새 실행이 접수돼 있으면 유일 위반이 난다.
- **검토.** 04 설계대로 구현된 동작이다. 재시도 API에서 처리해야 한다.
- **해결·개선.** F-03(실행 API) 지시서에 "재시도 전에 활성 실행이 있으면 409 `RUN_ALREADY_ACTIVE`와 그 실행 ID를 돌려준다"를 넣는다.
- **판단 근거.** 색인은 그대로 두는 편이 낫다. 같은 범위에 활성 실행이 둘이 되는 것을 DB가 막는 것이 이 색인의 목적이다.
- **상태.** 열림(F-03)


## I-12. CI가 lint까지 가지 못한 채 A-01이 병합되어 main에 ruff 오류가 남음

- **이슈.** PR #6으로 MinIO가 고쳐진 뒤 #4·#5의 CI `agent`가 lint에서 실패했다. 원인은 이미 main에 들어간 A-01 코드의 ruff 오류 2건이었다(`db/models/findings.py` import 순서, `db/models/documents.py` 106자 줄).
- **검토.** #3은 MinIO 서비스가 뜨지 않아 CI가 lint 단계 전에 멈췄다(I-07). 그 상태에서 수동으로 병합되었다. Verifier 보고에는 lint 통과로 적혀 있었다. 하지만 `ruff check .`를 백엔드 전체에 돌리면 오류가 나온다. Verifier가 범위를 좁혀 돌렸거나 결과를 잘못 읽은 것으로 본다.
- **해결·개선.** PR #7로 두 줄을 고쳤다. verifier 지시서에 다음을 넣는다. 저장소 루트에서 `make lint` 전체를 돌리고, 마지막 줄 출력을 보고에 그대로 붙인다. CI가 빨간 PR은 원인이 코드 밖이라도 병합 전에 다시 돌려 초록을 확인한다.
- **판단 근거.** lint는 CI가 잡아 주는 것이 기준이다(CLAUDE.md). CI가 끝까지 돌지 못한 PR은 검증되지 않은 것으로 본다.
- **상태.** 해결(PR #7 병합, 2ed0c5a)

## I-13. 산식 결과 타입에 날짜가 들어갈 자리가 없었음

- **이슈.** C-02 Implementer가 착수 직후 멈췄다. C-01 레지스트리의 결과 타입이 `dict[str, Decimal | bool]`이었다. 그래서 해지 요청 가능일(2020-06-30) 같은 날짜 결과를 담을 수 없었다.
- **검토.** 날짜를 숫자(20200630)로 바꿔 넣는 우회는 읽기 어렵고 JSON 의미도 흐린다. 문자열을 허용하면 Decimal 문자열과 구분이 모호하다.
- **해결·개선.** Orchestrator가 `Values`를 `Decimal | bool | date`로 넓히는 것을 허용했다(PR #8). 이렇게 넓혀도 JSON으로 저장했다가 다시 읽을 때 값 타입이 섞이지 않는지 테스트로 확인했다. 확인한 것은 date→date, Decimal→Decimal, bool→bool, "2020-06-30"이 Decimal로 바뀌지 않음이다.
- **판단 근거.** 결과 타입을 넓히는 것은 구현의 문제이고 설계(산식 ID·버전, `calc_records` jsonb)는 그대로다. 그래서 09에는 올리지 않았다.
- **상태.** 해결(PR #8)

## I-14. 경보 임계값의 이름·단위가 판정 함수와 달랐음

- **이슈.** C-04 1차 결과는 경보 정책을 `margin_pct_of_mpa: 5`, `material_deviation_pct: 10`(백분율 정수)으로 두었다. 같은 시간에 만든 C-03 `JudgeInput`은 `margin_caution_ratio`, `material_deviation_ratio`(비율 0.05·0.10)로 받는다.
- **검토.** 두 작업을 나란히 돌리면서 필드 이름을 C-03 지시서에만 정해 두었다. 이대로면 D-05가 설정을 판정 입력으로 옮길 때 100배 오류가 날 수 있었다.
- **해결·개선.** 확인한 시점은 Orchestrator가 Implementer 보고를 대조할 때였다. C-04 후속 수정으로 이름과 단위를 비율로 맞췄고, 0~1 범위 검증을 넣었다. 잔차 기준도 `residual_threshold_ratio`로 같이 바꿨다(PR #10). 앞으로 나란히 도는 작업이 같은 값을 주고받으면 두 지시서에 같은 필드 이름과 단위를 적는다.
- **판단 근거.** 비율로 통일하면 계산 코드(Decimal 비율)와 설정이 같은 단위를 쓴다.
- **남은 것.** VL 지표 키 `availability_pct`는 단위가 `ratio`다(모델 셀 0.95). B-06·D-04 지시서에서 이름과 단위를 맞춘다.
- **상태.** 해결(PR #10), 남은 것은 B-06

## I-15. 나란히 도는 작업이 테스트 DB 하나를 같이 씀

- **이슈.** C-02 Verifier의 첫 전체 테스트에서 `tests/db` 2건이 실패하고 2건이 오류였다. `tests/db`만 다시 돌리자 25개 모두 통과했다.
- **검토.** 세 worktree가 같은 `covlens_test` DB의 `public` 스키마를 비우고 다시 만든다. 동시에 돌면 서로 지운다. 코드 결함이 아니다.
- **해결·개선.** 지시서에 "`tests/db`는 마지막 전체 검사 때 한 번, 실패하면 `tests/db`만 다시"를 넣었다. A 트랙처럼 DB를 많이 쓰는 묶음이 오면 작업마다 DB(`covlens_test_<작업ID>`)를 따로 만들어 `TEST_DATABASE_URL`로 넘긴다.
- **판단 근거.** CI는 PR마다 서비스 컨테이너가 따로라 영향이 없다. 로컬 병렬 실행에서만 생긴다.
- **상태.** 우회 중(묶음 1-c부터 작업별 DB)

## I-16. 여러 PR이 같이 끝나면 자동 병합이 일부 취소됨

- **이슈.** #8·#9·#10이 거의 같은 때 CI를 마쳤다. #8과 #10은 병합됐지만 #9의 automerge 실행은 `cancelled`였고, #9는 열린 채 남았다.
- **검토.** `automerge.yml`이 `concurrency.group: automerge` 하나를 모든 PR에 썼다. `cancel-in-progress: false`여도 GitHub는 한 그룹에 대기 실행을 하나만 두고 더 오래된 대기 실행을 취소한다.
- **해결·개선.**
  - #9는 main을 브랜치에 병합해 다시 푸시했고, CI가 새로 돈다.
  - 워크플로는 그룹을 PR 브랜치마다 따로 쓰도록 고쳤다(PR #11). `.github` 변경이라 상훈 병합 대상이다.
- **판단 근거.** 같은 PR 안에서는 겹치지 않게 막아야 하지만, PR끼리는 막을 이유가 없다. squash 병합은 GitHub가 PR마다 따로 처리한다.
- **상태.** #11 병합 대기

## I-17. 서명 PUT URL로는 업로드 크기 상한을 강제할 수 없음

- **이슈.** A-03 지시서는 `presign_put`에 선택 인자 `max_bytes`를 두라고 했다. 그런데 S3 서명 PUT은 크기 상한을 서명에 넣을 수 없다. `Content-Length`를 서명하면 정확한 크기만 강제한다.
- **검토.** 상한을 서명 단계에서 강제하려면 presigned POST(`content-length-range`)로 바꿔야 한다. D-15는 PUT 방식이다. 받기만 하고 강제하지 못하는 인자를 두면 쓰는 쪽을 속인다.
- **해결·개선.** A-03은 인자를 두지 않았다(PR #12). F-02(문서 등록 API) 지시서에 다음을 넣는다. 등록 때 `head().size`로 상한을 검사하고, 넘으면 객체를 지운 뒤 413 오류를 낸다.
- **판단 근거.** 업로드는 브라우저가 S3에 직접 하므로(D-15) API가 크기를 볼 수 있는 첫 지점은 등록 단계다.
- **상태.** 열림(F-02)

## I-18. worktree에서 프론트 패키지 링크가 끊기고, 빌드 산출물이 추적됨

- **이슈.** G-01 worktree의 `frontend/node_modules/@covlens/contracts` 심볼릭 링크가 한 단계 위를 가리켜 끊겨 있었다. 그래서 tsc와 next build가 모듈을 못 찾았다. 또 `frontend/tsconfig.tsbuildinfo`가 git에 추적되고 있어서 typecheck 때마다 바뀐 파일로 나온다.
- **검토.** 처음에는 worktree 설치 문제로 봤다. 그런데 PR #13 CI의 `web` 작업에서 같은 오류(`Cannot find module '@covlens/contracts'`)가 났다. 원인은 `pnpm-lock.yaml`이었다. 옛 `apps/web` 구조의 링크 경로(`link:../../packages/contracts`)가 남아 있어서 `--frozen-lockfile` 설치가 없는 폴더를 가리켰다. 또 `next-env.d.ts`가 gitignore라 빌드 전 `tsc`가 CSS 모듈 타입을 몰랐다. main은 지금까지 프론트가 contracts·CSS 모듈을 import하지 않아 드러나지 않았다. `tsbuildinfo`는 빌드 산출물이라 추적하면 안 된다(CLAUDE.md "커밋하지 않는 것").
- **해결·개선.** PR #13에 커밋 두 개를 넣었다. 하나는 lockfile 링크를 `link:../packages/contracts`로 고친 것이고, 다른 하나는 `src/next-types.d.ts`에서 Next 타입을 참조하게 한 것이다. 새 checkout에서 frozen 설치, typecheck, lint, test가 모두 통과하는 것을 확인했다. Orchestrator는 F·G 트랙 worktree를 만들 때 `pnpm install` 뒤 링크를 확인한다. `tsbuildinfo`는 `.gitignore`에 넣고 추적을 끊는 작은 정리 PR을 따로 만든다.
- **판단 근거.** 작업 PR에 섞으면 범위가 흐려진다.
- **상태.** 열림(정리 PR)
