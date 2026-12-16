# @covlens/contracts

프론트엔드와 백엔드가 공유하는 계약.

- `openapi.json` — FastAPI가 만든 OpenAPI. **손으로 고치지 않는다.** `make contracts`로 다시 생성하고 커밋한다.
- `src/schema.d.ts` — `openapi.json`에서 생성한 TypeScript 타입(`openapi-typescript`).
- `labels.ko.json` — 판정·표지·상태 코드의 한국어 라벨. 화면과 보고서가 같은 표기를 쓴다. 백엔드 enum과 같은 코드를 가져야 하며 `services/agent/tests/domain/test_labels_in_sync.py`가 검사한다.

CI의 `contracts-check`는 커밋된 `openapi.json`과 코드에서 새로 뽑은 결과가 다르면 실패한다.
