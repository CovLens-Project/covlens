# services/agent 규칙 (Python 백엔드)

루트 `CLAUDE.md`의 공통 규칙에 더해 적용한다. 설계: `docs/design/02~04`.

- Python 3.12, 타입 힌트 필수. `mypy --strict`가 통과해야 한다(`src/`).
- 데이터 경계(API 입출력, LLM 출력, 규칙, 상태)는 Pydantic v2 모델. dict를 돌려 쓰지 않는다.
- **레이어 방향**: `api`·`worker` → `graph` → `tools`·`ingest`·`search`·`llm` → `domain`·`db`·`storage`. 아래 레이어가 위를 import 하지 않는다.
- **`domain/`은 순수하다.** DB·네트워크·LLM·파일 접근·현재 시각을 쓰지 않는다. 입력이 같으면 출력이 같아야 한다(Q-02). 산식과 결정표가 여기에 있다.
- 그래프 노드(`graph/nodes/`)는 얇게 쓴다: 입력을 읽고 → 도구·도메인 함수를 부르고 → 결과를 DB에 쓰고 → 상태에는 ID만 돌려준다. 계산·검증 로직은 노드 안에 두지 않는다.
- 노드는 멱등이다. 멱등 키는 `(run_id, input_set_id, node)`(03 §1). 같은 회차에서 다시 돌면 덮어쓰고 중복 행을 만들지 않는다.
- 동기/비동기: API와 워커는 async, `domain`·`ingest`는 동기 순수 함수. 동기 CPU 작업이 이벤트 루프를 막지 않게 `anyio.to_thread`로 부른다.
- DB: SQLAlchemy 2.0 스타일, 세션은 요청·작업 단위. 스키마 변경은 Alembic 마이그레이션으로만. 모델·칸 이름은 `docs/design/04_DATA_MODEL.md`를 따른다.
- 테스트: pytest. 단위 → `tests/domain` 등 소스 구조를 따른다. 외부 호출 금지(가짜 LLM, 가짜 임베더, MinIO/테스트 DB). 새 규칙·판정·계산은 기대값을 먼저 테스트로 쓴다. 골든 값은 `tests/golden`에만 두고 바꿀 때는 근거(데이터셋 CASE JSON)를 PR에 적는다.
- 프롬프트는 `llm/prompts/{task}.md` 파일. 코드 안 문자열로 두지 않는다. 출력 스키마는 `llm/schemas.py`.
