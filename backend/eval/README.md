# 평가 실행기 (E-05)

설계는 `docs/design/10_EVALUATION.md`. 정답 세트는 `datasets/`(E-06). 실행은 `backend/`에서 한다.

```bash
make eval LAYER=retrieval          # 검색만. 모델 호출 없음, 비용 0
make eval LAYER=xref               # 교차참조(7.1(d)→10.1(k)). 코드만, 비용 0
make eval LAYER=labels             # 조항 유형 분류. LLM 호출, 비용 사전 출력과 확인
make eval LAYER=rules              # 규칙 추출. LLM 호출, 비용 사전 출력과 확인
make eval                          # 전체
cd backend && uv run --extra dev python -m eval.run --layer all --yes --limit 5
```

## 준비

1. **평가 전용 DB**를 만든다. 이름에 `eval`이 들어가야 하고 개발 DB와 달라야 한다(안전장치). 만든 뒤 `alembic upgrade head`를 그 DB에 한 번 돌린다.
2. 환경변수: `EVAL_DATABASE_URL`, `SOURCES_DIR`, `EVAL_BUDGET_USD`(기본 10). `.env.example` 참고.
3. `SOURCES_DIR/eval_sources.yaml`에 원본 파일 목록을 쓴다. 형식은 `eval_sources.example.yaml`. 실제 경로와 파일은 저장소에 넣지 않는다.
4. 실제 평가는 `EMBEDDER=bge-m3`, `BGE_M3_PATH`, `LLM_BACKEND=anthropic`, `ANTHROPIC_API_KEY`가 있어야 의미가 있다. 가짜 임베더·가짜 LLM으로 돌면 결과 첫머리에 그렇게 적힌다.

## 흐름

매니페스트 → 색인(텍스트 추출, 조항 분리, 청크·임베딩; 같은 파일 해시·임베더면 건너뜀) → 정답 참조를 조항 ID로 매핑 → (LLM 층이면 예상 호출 수·토큰·비용 출력과 확인) → 층별 실행 → `eval/results/{UTC 날짜시각}/`에 `retrieval.json` 등, `run.json`, `summary.md`.

- 매니페스트에 없는 자료나 못 찾은 조항은 "자료 없음"/"매핑 실패" 목록으로 남고 점수 분모에서는 빠진다(조용히 빠지지 않는다). 정답 세트나 매니페스트를 고칠 단서다.
- `verified: false` 항목만으로 낸 점수는 `잠정`, 모의 자료가 섞이면 `모의 포함`으로 표시한다.
- `EVAL_BUDGET_USD`에 닿으면 그 시점에 멈추고 못 돌린 항목을 표시한다. 실제 사용량은 `llm_calls`(`node = eval-{시각}`)에서 합산한다.
- `eval/results/`는 커밋하지 않는다. 점수 요약 표만 `docs/reviews/eval_{날짜}.md`로 옮긴다.

## 채점 규칙 메모

- Recall@8: `match: any`는 기대 조항 중 하나, `all`은 모두 상위 8에 있어야 맞다. 판을 적지 않은 참조는 여러 판의 같은 번호를 모두 인정한다.
- 판 범위(D-31): 질의에 `as_of`가 있으면 기준일 필터, 없고 `scope`가 있으면 그 판만, 둘 다 없으면 사업 전체를 검색한다. 주 지표는 이 결과로 낸다. 표의 "참고 지표"(기준값 없음)는 같은 질의를 판 범위 없이 돌린 Recall@8·정확 일치 1위(이전 회차와 비교용)와 실제·모의 질의별 Recall@8이다. 판 범위가 없던 이전 회차 값은 `recall_at_8`이 아니라 `ref_recall_at_8_unscoped`와 비교한다.
- MRR: 상위 8 안에서 처음 나온 기대 조항의 순위 역수(없으면 0).
- 필터 정확도: 검색 SQL 필터와 별개로 결과의 사업·판 유효 기간·모의 여부를 매니페스트 기준으로 다시 확인한다.
- 구성 비교: hybrid가 vector·keyword 단독 중 하나보다 낮지 않으면 통과(10 §3.1 문구 그대로). 둘 다보다 높은지는 표의 세 값으로 본다.
- 규칙 추출은 정답 근거 조항만 근거 묶음으로 준다(검색 오류와 분리). 기준값은 숫자가 같거나 `%` 표기를 비율로 바꾼 값과 같으면 맞다.
- 층별 정밀 채점(혼동 행렬 확장, 환각 규칙, 원인 분석·초안·E2E)은 E-07.
