# 시연 자료 시드 (`make seed-demo`)

원본 파일은 저장소에 없다. 원본이 있는 로컬 PC에서 아래 순서로 돌린다.

1. 원본 폴더(`SOURCES_DIR`) 안에 `demo_manifest.yaml`을 만든다. 형식은 `demo_manifest.example.yaml`을 따른다. 파일마다 코드, 사업, 상대 경로, 폴더, 역할, 언어, 판 라벨, 실제/가상(`is_mock`), 재배포 가능 여부(`redistributable`)를 적는다. 운영 실적은 기간과 단위도 적는다.
2. `.env`에 `SEED_OPERATOR_*`, `SEED_REVIEWER_*`, S3 값이 있는지 확인한다(`.env.example` 참고).
3. `make up`, 이어서 `make migrate`.
4. 먼저 검사만: `cd backend && uv run python -m covlens.db.seed_demo $SOURCES_DIR --dry-run`. 형식이 틀리면 줄 번호와 이유가 나오고 아무것도 쓰지 않는다.
5. `make seed-demo SOURCES_DIR=/원본/폴더`. 사업·사용자가 없으면 먼저 만들고, 파일을 S3에 올리고 문서를 등록하고 `document.ingest` 작업을 쌓는다. 끝에 사업별 등록·건너뜀·실패 수가 나온다. 다시 돌려도 같은 해시는 건너뛴다.
6. 워커가 처리하는지 본다: 문서 목록(화면 또는 `GET /projects/{pid}/documents`)에서 판의 `ingest_status`가 `queued`에서 `done`으로 바뀌어야 한다. `failed`면 문서 상세의 `ingest_failures`를 본다.

스캔 PDF(AT-13)는 그대로 등록한다. 글자층이 없으면 워커가 `text_extractable=false`("원문 확인 필요")로 표시한다. 사람이 옮겨 적은 발췌 텍스트를 함께 넣는 방법은 아직 설계되지 않았다(보고 참고).
