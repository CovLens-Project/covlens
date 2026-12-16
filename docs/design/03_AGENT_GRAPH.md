# 03. 에이전트 그래프 설계

작성 2026-12-16 · 2단계 산출물, 3단계 리뷰 반영. 노드가 "무엇을" 하는지는 [docs/planning/04_AGENT_WORKFLOW.md](../planning/04_AGENT_WORKFLOW.md)(흐름 상세판 정리본)가 원본이다. 이 문서는 그것을 LangGraph 코드로 옮기는 방법(상태, 노드 경계, 엣지, 도구 인터페이스, LLM 호출 규약)을 정한다. 판정 결정표는 [docs/planning/02_DOMAIN_SPEC.md](../planning/02_DOMAIN_SPEC.md)가 원본이다. 링크는 저장소 구조(`docs/design/`, `docs/planning/`) 기준이다.

## 1. 설계 원칙

1. **상태에는 참조만 둔다.** 조항 원문, 판정표 행, 계산 기록은 DB에 쓰고 상태에는 ID 목록과 요약 수만 둔다. 체크포인트가 작아지고, 화면은 DB만 읽으면 된다.
2. **결정적 노드와 LLM 노드를 나눈다.** `compare`는 LLM을 쓰지 않는 순수 계산이다. 같은 규칙 버전·입력 고정본·경보 정책 버전이면 같은 판정이 나온다(Q-02).
3. **노드는 멱등이다.** 멱등 키는 `(run_id, input_set_id, node)`다. 재개나 재시도로 같은 노드가 같은 회차에서 다시 돌면 이전 쓰기를 덮어쓴다. 자료 보완으로 회차가 바뀌면 새 행을 쓰고 이전 회차 행은 남는다.
4. **그래프는 사업을 모른다.** 사업별 차이는 `domain/projects/*.yaml` 설정과 산식 레지스트리에만 있다. 공개 원문 접수와 모의 시연도 같은 그래프다. 실행 방식은 `RunState.mode` 속성이다(01 7절 5).
5. **기획서의 3단계 에이전트를 드러낸다.** 노드마다 단계 번호를 붙여 진행 화면이 "① 조항 추출·규칙화 → ② 분기 약정 판정 → ③ 위반 원인 분석·보고"(기획서 2·4쪽)로 묶어 보여준다.

## 2. 그래프 구조

```text
START
  └─ intake ─┬─ index_clauses ─┐
             ├─ map_model ─────┼─ resolve_rules ─ compare ─┬─ explain ─┐
             └─ prep_actuals ──┘                           └───────────┴─ review_gate
review_gate ─┬─ (검토 불필요) ───────────────────────────── draft ─ publish_gate ─ publish ─ END
             └─ (검토 필요) human_review [interrupt ①]
                    ├─ approve ─────────────── draft ─ publish_gate [interrupt ②] ─ publish ─ END
                    ├─ revise_rules ────────── resolve_rules   (규칙 수정, 해석 선택)
                    ├─ supplement ──────────── intake          (보완 자료 등록 뒤에만 재개)
                    └─ reject_run ──────────── END             (실행 반려)
```

| 노드 | 단계 | 04 문서 단계 | LLM | 주요 쓰기 |
| --- | --- | --- | --- | --- |
| `intake` | 1 | 01 접수 1~8 | 없음 | `run_inputs`, `run_input_exclusions`, `runs.missing` |
| `index_clauses` | 1 | 2a 조항 색인 | Haiku(유형 분류, 참조 내용 확인, 국문) | `clauses`, `clause_chunks`, `clause_refs`, `clause_labels` |
| `map_model` | 1 | 2b 모델 셀 매핑 | Haiku(매핑 제안) | `model_cells`, `cell_mappings` |
| `prep_actuals` | 1 | 2c 실적 정규화·시장가격 | 없음 | `actual_series`, `outage_events`, `market_snapshots` |
| `resolve_rules` | 1 | 03 규칙 확정 1~10 | Haiku → Sonnet | `rule_versions`, `coverage_reports`, `review_requests` |
| `compare` | 2 | 04 대조·판정 1~7 | 없음 | `findings`, `calc_records` |
| `explain` | 3 | 05 원인 분석 1~9 | Haiku, Sonnet(해석 비교) | `explanations`, `hypotheses`, `questions`, `interpretation_results` |
| `review_gate` | 3 | 사람 검토 1 | 없음 | 검토 필요 판단 |
| `human_review` | 3 | 사람 검토 2~6 | 없음 | `review_requests`, `review_decisions`, `approvals` |
| `draft` | 3 | 06 초안 1~5 | Haiku | `report_drafts`, `watchlist_proposals` |
| `publish_gate` | 3 | 06 발행 확인 6 | 없음 | 발행 대기 |
| `publish` | 3 | 06 저장·감사·인계 7~9 | 없음 | `publications`, `audit_events` |

노드 이름 `index_clauses`, `map_model`, `prep_actuals`는 흐름 상세판 02 "동시 실행 방식"의 이름을 그대로 쓴다.

### 2.1 병렬 준비와 합류

흐름 상세판처럼 `intake`에서 일반 엣지 세 개로 갈라지고, `resolve_rules`가 세 갈래를 모두 기다리는 다중 입력 엣지(`add_edge(["index_clauses", "map_model", "prep_actuals"], "resolve_rules")`)로 합류한다. 갈래는 상태의 서로 다른 칸(`prep.clauses`, `prep.model`, `prep.actuals`)만 쓰고, `warnings`는 리스트 합치기(reducer)로 이어 붙인다. `Send`는 `index_clauses` 안에서 문서별로 나눠 처리할 때만 쓴다.

갈래 내부 재시도는 노드의 `RetryPolicy(max_attempts=3)`로 하고, 끝내 실패한 갈래는 예외 대신 `status="failed"`와 사유를 상태에 남긴다. 그래야 다른 갈래와 03이 계속 진행하고, 그 자료에 기대는 규칙만 `판단 불가`가 된다(SR-10).

`index_clauses`와 업로드 직후 처리(`document.ingest` 작업)는 같은 함수를 부른다. 해시가 같은 파일은 재사용으로 바로 끝나고, `run_steps.summary`에 새로 처리한 건수(work)와 재사용 건수(reuse)를 남긴다(SR-06). 조항 유형 분류(LLM)는 실행 안에서만 한다.

### 2.2 검토 필요 판단 (`review_gate`)

흐름 상세판 사람 검토 1단계의 네 조건 가운데 하나라도 맞으면 검토가 필요하다(SR-23).

- 이번 실행에서 쓴 규칙·매핑 가운데 `신규(승인 대기)`가 있다.
- 판정이 `정상`이 아닌 항목이 있다.
- `사람 확인` 표지가 있다.
- 사업의 `projects.auto_publish`가 꺼져 있다.

시연 사업은 `auto_publish` 기본값을 꺼 둔다. 자동 발행 분기(AC-10)는 테스트 고정값의 "모두 정상, 사전 승인 규칙만" 사례로 검수한다. 모의 실행의 실행 한정 승인(`run_approved`)은 이 판단에서 사전 승인으로 치지 않는다. 장기 메모리에 없는 규칙이기 때문이다. 첫 점검에는 사전 승인 규칙이 없으므로 항상 첫 조건에 걸린다.

### 2.3 사람 검토와 재개 (`human_review`)

`human_review`는 결정 요청을 `review_requests`에 쓴 다음 `interrupt({"review_request_ids": [...]})`를 호출한다. 결정 요청은 규칙, 매핑, 해석 선택, 판 충돌, 누락 유형만 다룬다. 판정 확인은 체크리스트(`checklist_items`)로 받는다. 체크리스트를 모두 확인해야 결정을 제출할 수 있다(SR-33).

```python
class ResumePayload(BaseModel):
    route: Literal["approve", "revise_rules", "supplement", "reject_run", "publish"]
    decision_ids: list[UUID]          # review_decisions 행. 사유는 DB에 있다
    reviewer_id: UUID
```

`route`는 `api`가 결정 내용을 보고 정한다. 우선순위는 `reject_run` > `supplement` > `revise_rules` > `approve`다.

| 결정 | 처리 | 경로 |
| --- | --- | --- |
| 규칙·매핑 승인 | `approvals`에 승인자, 근거 조항 해시, 시각과 함께 쓴다. 모의 실행은 `scope="run"` | 모두 승인이면 `approve` |
| 규칙 수정 | 결정 payload로 새 `rule_version`(작성자: 사람, `status="human_revised"`)을 만든다. `resolve_rules`는 이 자리를 추출 없이 통과하고 `compare`부터 다시 계산한다 | `revise_rules` |
| 해석 선택 | 고른 해석을 새 `rule_version`(작성자: 사람)으로 만들고 승인 기록을 남긴다. 해석이 다른 항목의 입력을 바꿀 수 있으므로(CASE-2의 OUT-2025-03 제외 여부가 가용률을 바꿈) `compare`부터 다시 계산한다. `interpretation_results`는 검토 화면의 미리보기로만 쓴다 | `revise_rules` |
| 규칙·매핑 반려 | 그 규칙에 기대는 항목을 `판단 불가`(사유: 규칙 반려)로 두고 나머지는 계속한다 | `approve`로 진행 가능 |
| 판 충돌 결정 | 고른 판을 기록하고 01에서 다시 고정한다 | `supplement`(자료 등록 없이 바로 재개) |
| 자료 보완 요청 | 실행을 `waiting_supplement`로 두고 재개 작업을 넣지 않는다. 보완 자료를 등록한 뒤 `:resume-after-supplement`가 재개한다 | `supplement` |
| 실행 반려 | 발행 없이 종료, 상태 `rejected`, 사유는 감사 이력에 | `reject_run` |

자료 보완으로 01에 돌아가면 `intake`가 새 `input_set_id`로 고정본을 만들고 이전 고정본과 연결한다. 판정·계산·원인 행은 `input_set_id`별로 남으므로 보완 전후를 비교할 수 있다(SR-35, 01 6절의 80.96% 재실행).

검토 대기 중(`waiting_review`)에 그 실행이 쓰는 문서에 새 판이 등록되면 실행을 `invalidated`로 바꾸고, 새로 접수할 때 `parent_run_id`로 연결한다. `waiting_supplement` 상태의 보완 등록은 이 규칙의 예외다.

### 2.4 발행 확인 (`publish_gate`)

흐름 상세판 06 단계 6 "자동 발행 정책이 꺼져 있으면 담당자가 확인"을 두 번째 멈춤으로 구현한다. `review_gate`에서 검토가 필요 없다고 판단된 실행은 그대로 지나가 자동 발행한다. 그 밖에는 `interrupt({"draft_id": …})`로 멈추고, 검토자가 초안을 읽고 고친 뒤(화면 35·36) `POST /runs/{id}:publish`를 부르면 `route="publish"`로 재개한다. 초안 검증에 실패한 문장은 이 멈춤에서 사람이 편집한다. 실행 상태는 `waiting_publish`다.

## 3. 상태 스키마

```python
class PrepResult(TypedDict):
    status: Literal["ok", "partial", "failed"]
    reason: str | None
    work: int                          # 새로 처리한 건수
    reuse: int                         # 재사용 건수

class RunState(TypedDict):
    run_id: str
    project_id: str
    mode: Literal["public", "mock"]
    apply_mock_defaults: bool          # 모의 시연의 '모의 기본 조건 적용' 옵션
    reference_date: str                # ISO 날짜
    period: dict                       # start, end, tz
    input_set_id: str                  # 현재 회차의 고정본 묶음
    missing: list[str]                 # 결측 자료 키
    prep: dict[str, PrepResult]        # "clauses", "model", "actuals"
    rule_version_ids: list[str]
    finding_ids: list[str]
    needs_explain: bool
    explanation_ids: list[str]
    review: dict | None                # 요청 ID, 결정 ID, route
    draft_id: str | None
    publication_id: str | None
    warnings: Annotated[list[dict], operator.add]
```

체크포인트에는 이 상태만 저장된다. 판정표·조항 같은 큰 데이터는 DB 행이다. LLM 비용은 상태에 두지 않고 `llm_calls` 합계로 구한다.

## 4. 노드 세부 설계

### 4.1 `intake`

- 승인 규칙 수 확인: `rules_memory.count(project)`로 장기 메모리의 승인 규칙 수를 실행 요약에 남긴다(흐름 상세판 01 단계 8).
- 유효판 선택: `document_versions`에서 `valid_from ≤ 기준일 < valid_to`인 판을 고른다. 고르지 않은 판과 사유는 `run_input_exclusions`에 남긴다(SR-03, CASE-1의 VL-03 제외). 공개 원문 접수(`mode="public"`)는 `is_mock` 판을 고르지 않는다.
- 판 충돌: 유효판이 둘 이상이면 `warnings`에 `version_conflict`를 넣고 그 문서를 쓰는 항목을 `판단 불가` + `사람 확인`으로 예정한다. `human_review`에서 판을 고르게 한다. 접수 화면(화면 29)이 실행 전에 같은 계산을 미리 보여 주므로 대부분은 실행 전에 정리된다.
- 필수 자료 표는 사업 설정 `required_inputs[항목]`이다. 결측은 `missing`에 넣고 실행은 계속한다(SR-04).
- 고정은 `run_inputs`에 문서 판 ID, 역할, SHA-256, S3 키를 쓰는 것으로 끝난다(02 4.3).

### 4.2 `index_clauses` (2a)

| 단계 | 구현 |
| --- | --- |
| 텍스트 추출 | PDF: PyMuPDF(쪽·좌표 보존). DOCX: python-docx. 글자가 거의 없는 쪽은 `text_extractable=false`, "원문 확인 필요" 표지. OCR은 MVP 범위 밖(C-07). AT-13은 사람이 옮겨 적은 발췌를 시드한다 |
| 조항 분할 | 조·항 번호 정규식(영어 `Clause 7.1(d)`, `Condition 3`, `SC4`, 스페인어 `Cláusula`, `cláusula10.1(k)`처럼 띄어쓰기 없는 표기 포함, `Artículo`, `Anexo III`) + 들여쓰기·글꼴 단서. 사업 설정에 문서별 패턴을 둔다. 조항마다 본문 해시(`text_hash`)를 저장한다 |
| 판 비교 | 같은 문서의 이전 판과 조 번호·본문 해시로 비교해 추가·삭제·수정을 표시한다(흐름 상세판 2a 단계 5, 화면 10) |
| 정의어 | 정의 절의 따옴표 용어를 사전으로 만든다 |
| 교차참조 연결 | 본문 참조(`Clause 10.1(k)`)를 `clause_refs`로 연결한다. 대상이 없으면 `broken=true` |
| 참조 내용 확인 | 대상이 있으면 두 가지로 내용 일치를 본다. (a) 코드: 같은 대상(예: 같은 벌칙)을 가리키는 다른 참조와 어긋나는지. CASE-3에서 7.1(d)는 10.1(k)를 가리키고 Anexo III는 같은 벌칙을 10.1(l)로 인용한다. (b) Haiku `check_xref`: 참조 문장이 기대하는 내용과 대상 조항 본문이 맞는지. 어긋나면 `mismatch=true`, `suggested_target`을 남기고 그 참조에 기대는 규칙은 `사람 확인` |
| 유형 분류 | Haiku, 조항 20개씩 묶어 분류. 라벨은 공통 유형 목록(`domain/clause_types.yaml`, 11종 + 해당 없음) 하나에서 고른다 |
| 국문 | 한국어가 아닌 문서는 조항을 20개씩 묶어 Haiku `translate_clauses`로 국문을 만든다. 직역이 아니라 프로젝트 금융·에너지 계약 실무 용어와 문체로 옮긴다: 용어집(`domain/glossary.ko.yaml`의 공통·사업별 용어)과 그 문서의 정의어 사전을 프롬프트에 넣고, 용어집 용어는 정해진 번역어를 쓰며 처음 나올 때 원어를 병기한다(예: Availability → 가용률(Availability), Long-stop Date → 최종 기한(Long-stop Date)). 본문 해시로 `clause_translations`를 찾아 이미 있으면 다시 번역하지 않는다. 코드 검사(원문의 숫자·백분율·날짜·통화 금액·조 번호가 번역문에 모두 있음, 원문의 용어집 용어가 정해진 번역어로 옮겨짐)에 실패하면 그 조항만 한 번 다시 만들고, 또 실패하면 `check_failed`로 두고 화면은 원문만 보여 준다. 번역 실패는 문서 처리 실패가 아니다. 국문은 화면 표시용이며 규칙 추출·판정·초안 검증에 쓰지 않는다(화면 9·15, 09 D-22) |
| 임베딩 | bge-m3, 조항이 길면 512토큰 단위로 나눠 `clause_chunks`에 저장 |

### 4.3 `map_model` (2b)

openpyxl로 값과 수식을 함께 읽는다(`data_only=False`, `True` 두 번). `.xlsm`도 같은 방식으로 읽고 매크로는 실행하지 않는다. 표준 지표 사전(사업 설정)과 행 라벨을 비교해 후보를 만들고, 승인 매핑이 있으면 재사용한다. 없으면 Haiku가 행 라벨 목록만 보고 매핑을 제안하고, 결과는 `cell_mappings.status="proposed"`다. 정의 일치 확인은 수식 참조를 한 단계 따라가 단위·기간 축을 비교하는 코드 검사이고, 차이는 `cell_mappings.definition_note`에 남긴다. 무결성 검사는 단위·빈 칸만 하고 경고는 `warnings`에 넣는다. 모델 버전 비교(흐름 상세판 2b 단계 6)는 MVP 범위 밖이다. 공개 규제 모델(VL-12)은 역할이 `regulatory_model`이라 사업자 모델 매핑에 쓰지 않고 산식 근거로만 쓴다.

### 4.4 `prep_actuals` (2c)

pandas로 시간대를 UTC로 통일하고 단위를 MWh·일로 맞춘다. 정전 기록과 문서를 정전 ID로 짝짓는다. 문서 역할이 `approval`이면 승인 문서, `notice`면 통지 문서다. 정전 차감은 `approval` 문서가 짝지어진 정전만 한다(기획서 8쪽 "Ofgem 서면 지정 허용 정전만 차감". CASE-2의 OUT-2025-02는 승인, OUT-2025-03은 통지뿐). AT Solar의 계약 COD는 역할이 `signed_terms`인 체결 요약(JSON)에서 읽고, 실제 COD는 운전 개시 확인서에서 읽는다. Viking Link이고 사업 설정 `market_indicators`가 있으면 `fetch_market_prices`를 부른다. 실패하면 `warnings`에 `market_unavailable`을 넣고 끝낸다(SR-16).

### 4.5 `resolve_rules` (03)

```text
slots = 자리 틀(사업 설정) ∪ 이번 문서에서 찾은 유형 ∪ 늘 뽑는 유형(해지 사유, 기한이익상실 사유, 보고 의무·기한, 법 변경 조항, 치유 기간)
for slot in slots:
    if slot에 이번 실행의 사람 수정 규칙이 있음: use(it); continue
    approved = rules_memory.get(slot)                      # 근거 조항 본문 해시가 같으면 재사용
    if approved: use(approved, status="reused"); continue
    if mode == "mock" and apply_mock_defaults and slot in mock_defaults:
        use(mock_defaults[slot], status="run_approved"); continue
    bundle = search_clauses(slot.query, filters) + 정의·교차참조 문맥 + 같은 자리의 직전 반려·수정 사유
    if bundle 비었음: bundle = keyword_search(slot)          # 키워드만으로 재검색
    if bundle 비었음: missing_slot(slot, "근거 없음"); continue  # 판단 불가
    draft = llm.extract_rule(bundle, model=haiku)
    ok = validate(draft)                                   # 스키마, 인용 위치, 기준값 숫자, 산식 ID
    if not ok: draft = llm.extract_rule(bundle, haiku, feedback=errors); ok = validate(draft)
    if not ok or draft.ambiguous or conflict(bundle):
        draft = llm.extract_rule(bundle, model=sonnet); ok = validate(draft)
    if ok and not draft.ambiguous and not depends_on_mismatched_ref(draft):
        save(draft, status="pending_approval")
    else:
        save(draft.interpretations, status="needs_human")
report = coverage_report(전수 추출 목록, 저장된 규칙, 자리 틀 판 번호)
for 누락 유형 in report.missing: 재검색 → 그래도 없으면 review_requests(kind="missing_type")
```

- `conflict(bundle)`: 근거 묶음 안에 같은 지표의 기준값이 서로 다른 문서에서 둘 이상 나오면 참이다.
- `validate`는 코드다. 인용 문구가 `get_clause(근거 ID)`의 원문에 그대로 있는지, 기준값 숫자가 인용 문구 안에 있는지, 산식 ID가 레지스트리에 있는지 확인한다.
- 재사용·재승인은 문서 판이 아니라 근거 조항의 본문 해시로 판단한다. 판이 바뀌어도 조항 본문이 같으면 재사용한다(CASE-1 "가용률 조항(SC4)은 두 판이 동일"). 본문이 바뀌면 승인을 `revoked_reason="basis_changed"`로 바꾸고 다시 추출한다.
- `mock_defaults`의 값은 `run_approved`로 저장하고 장기 메모리에 들어가지 않는다(SR-24, C-05).

### 4.6 `compare` (04)

판정 함수는 순수 함수다.

```python
def judge(rule: RuleVersion, inputs: ResolvedInputs, policy: AlertPolicy, ctx: RunContext) -> Finding:
    # 02_DOMAIN_SPEC 결정표를 위에서부터 적용
```

- 계산은 `calc(formula_id, inputs)`만 한다. 산식은 `domain/formulas/`의 Python 함수로, ID와 버전을 가진다(예: `vl.availability.v1`, `vl.margin_to_min.v1`, `at.cod_delay_days.v1`).
- 판정 행(`findings`)에는 판정, 사유 코드 목록(`reason_codes`), 표지(`human_check`, `pending_approval`, `provisional`, `mock`), 정합성·준수·괴리 결과, 계산 기록 ID, 근거 목록, 경보 정책 버전이 들어간다.
- `주의`의 사유는 여럿일 수 있다(CASE-2: 모델 반영 불일치 `MODEL_MISMATCH`, 목표 미달 `BELOW_TARGET`).
- 기준일이 평가 기간 끝보다 앞이면 `provisional`(잠정) 표지를 붙인다(CASE-2 "주의(잠정)").
- CASE-1~3 기대값(01 6절)은 `compare`와 `calc`만으로 재현돼야 한다. 골든 테스트는 규칙 고정값 + 모의 입력으로 이 노드만 돌린다.

### 4.7 `explain` (05)

대상은 `위반 의심`, 중요 괴리를 포함한 `주의`, `사람 확인` 항목이다. 요인 트리와 원인 사전은 사업 설정이다.

- 분해와 잔차는 `calc`. 잔차 비율은 `|잔차| / |모델 가정값 − 실적값|`이다.
- `원인 미확정` 표지(`explanations.unexplained`)는 두 경우에 붙는다. 잔차 비율이 10%를 넘을 때, 그리고 지지된 가설이 하나도 없을 때(근거 없는 가설만 있음). 이때 확인 질문을 늘린다(SR-21, AC-05).
- 가설은 Haiku가 쓴다. 각 가설에 `check: {tool, args}`를 붙이게 하되, 고를 수 있는 도구는 `query_actuals`, `search_clauses`, `get_clause` 셋으로 한정하고 인자는 스키마로 검증한다. 코드가 그 도구를 실제로 호출해 결과로 지지·반박·근거 없음·불확실을 정하고, 호출을 감사 이력에 남긴다.
- 해석 비교는 Sonnet이 두 해석을 정리하고, 해석별 결과는 `calc`로 미리 계산해 `interpretation_results`에 둔다(검토 화면 미리보기용).

### 4.8 `draft`, `publish_gate`, `publish` (06)

`draft`는 판정·원인·결정 행만 입력으로 받아 문단을 만든다. 출력 형식은 `[{sentence, evidence_ids[]}]`이다. 코드 검증은 다음을 막는다(SR-25).

- `evidence_ids`가 비었거나 이번 실행에 없는 근거. 근거는 종류(조항, 문서, 모델 칸, 실적 행, 계산 기록)를 가진다(05 1절).
- 문장 본문에서 코드가 직접 뽑은 숫자·날짜가 `calc_records` 결과나 규칙 기준값과 다름(허용 오차는 표시 자리수).
- 금지 표현 사전(`위반 확정`, `계약 위반이다` 등)
- 모의 실행인데 문단·표에 `모의` 표기가 빠짐

한 번 다시 생성하고, 남은 문제는 `publish_gate`의 초안 편집(화면 36)에서 사람이 고친다. `publish`는 검증 통과를 확인하고 `publications(run_id, version)`을 쓴다. 유일 키라서 재개로 다시 돌아도 중복 발행되지 않는다. 발행본 묶음(판정표, 보고서, Watchlist 제안, 질의서 초안, 감사 이력 요약)은 S3에 버전으로 저장한다.

## 5. 도구 인터페이스

도구는 그래프 노드가 직접 부르는 Python 함수다. 호출 순서는 노드가 정한다. 모델이 도구와 인자를 지정하는 곳은 원인 분석의 가설 검증 한 곳이고, 그때도 실행은 코드가 한다(4.7). 이렇게 한 이유는 두 가지다. 판정 경로가 재현돼야 하고(Q-02), 자유 도구 호출 루프는 2~3주 일정에서 검증하기 어렵다. 기획서 6쪽 도구 표의 "호출 조건"과 흐름 상세판 도구 표의 "부르는 노드"가 이미 노드 단위로 도구를 정하고 있으므로 기획 방향과 맞는다. 도구 7종의 이름과 역할은 기획서 그대로다.

| 도구 | 시그니처(요약) | 반환 | 부르는 노드 |
| --- | --- | --- | --- |
| `search_clauses` | `(query, project_id, filters: ClauseFilter, k=8) -> list[ClauseHit]` | 조항 ID, 근거 ID, 점수, 발췌 | 03, 05 |
| `get_clause` | `(evidence_id) -> Clause` 또는 `(document_version_id, clause_no) -> Clause` | 원문, 문서 판, 쪽, 위치, 언어 | 2a(교차참조), 03, 05 |
| `get_model_cell` | `(input_set_id, metric) -> CellValue` | 값, 단위, 시트·칸 주소, 모델 판, 매핑 상태 | 04, 05 |
| `query_actuals` | `(input_set_id, metric, period) -> ActualValue` | 값, 단위, 출처 행, 결측 여부 | 04, 05 |
| `calc` | `(formula_id, inputs) -> CalcResult` | 결과, 산식 버전, 입력 사본, 중간값 | 04, 05 |
| `rules_memory` | `count(project)`, `get(slot)`, `approve(target, reviewer, scope)` | 승인 규칙·매핑, 상태 | 01, 03, 사람 승인 후 |
| `fetch_market_prices` | `(indicator: Literal["MID", "SYSTEM_PRICE"], period) -> MarketSnapshot` | 스냅샷 ID, S3 키, 요약 통계 | 2c |

`get_model_cell`은 기획서의 "모델 판·셀" 대신 지표 이름을 받는다. 매핑을 거쳐 칸을 찾는 것이 매핑 승인 구조와 맞기 때문이다. 결과에는 모델 판과 칸 주소가 함께 나온다.

`fetch_market_prices`는 Elexon Insights(`https://data.elexon.co.uk/bmrs/api/v1`) 어댑터 하나다. MID는 `datasets/MID`를 쓴다. System Prices의 정확한 경로와 응답 형식은 구현 첫 작업에서 공식 API 문서로 확인한다(이 작업 환경에서는 Elexon 호스트에 접속할 수 없어 확인하지 못했다). 응답은 받은 그대로 S3에 저장하고, 출처 표기(BMRS 라이선스)를 스냅샷에 남긴다.

### 5.1 메모리 대응

| 기획서 6쪽 Memory | 설계 |
| --- | --- |
| 단기: 그래프 상태·체크포인트 | `RunState` + LangGraph `AsyncPostgresSaver` |
| 장기: 승인 규칙·매핑 | `approvals`(scope `long_term`)와 그것이 가리키는 `rule_versions`·`cell_mappings` |
| 장기: 판정·검토 이력 | `findings`, `review_decisions`, `checklist_items`, `audit_events` |
| 장기: 검토 피드백 | 결정 사유와 체크리스트 메모. 같은 자리를 다시 추출할 때 직전 반려·수정 사유를 근거 묶음에 붙인다(4.5) |

## 6. LLM 호출 규약

모든 호출은 `covlens.llm.call(task, payload) -> Pydantic 모델` 하나를 거친다. 노드 코드는 모델 이름이나 SDK를 직접 다루지 않는다.

| 작업(`task`) | 모델 | effort | 출력 스키마 |
| --- | --- | --- | --- |
| `classify_clauses` | Haiku 5.5 | low | `ClauseLabels` |
| `check_xref` | Haiku 5.5 | low | `XrefCheck` |
| `translate_clauses` | Haiku 5.5 | low | `ClauseTranslations` |
| `propose_mapping` | Haiku 5.5 | low | `MappingProposals` |
| `extract_rule` | Haiku 5.5 | medium | `RuleDraft` |
| `extract_rule_escalated` | Sonnet 5.5 | high | `RuleDraft` |
| `compare_interpretations` | Sonnet 5.5 | high | `InterpretationSet` |
| `hypotheses` | Haiku 5.5 | medium | `HypothesisSet` |
| `questions` | Haiku 5.5 | low | `QuestionSet` |
| `draft_paragraphs` | Haiku 5.5 | medium | `DraftParagraphs` |

- **구조화 출력.** SDK의 `client.messages.parse()`에 Pydantic 모델을 넘겨 검증된 객체로 받는다(정확한 인자 이름은 구현 때 SDK 문서로 확인). 응답 형식을 강제 `tool_choice`로 받지 않는다(Sonnet 5.5는 강제 `tool_choice`가 400을 낸다).
- **effort.** 위 표는 시작값이다. Haiku 5.5의 기본 effort는 medium이라 명시적으로 넣는다. 평가 세트(CASE 조항)로 low/medium을 비교해 조정한다.
- **사고(thinking).** 기본값(adaptive)을 둔다. 끄는 옵션은 쓰지 않는다.
- **프롬프트 캐싱.** 시스템 프롬프트와 고정 문맥(조항 유형 정의, 자리 틀)을 앞에 두고 캐시 지점을 건다. 실행마다 바뀌는 근거 묶음은 그 뒤에 둔다. `usage.cache_read_input_tokens`를 `llm_calls`에 기록해 캐시가 실제로 맞는지 본다.
- **거절과 오류.** 응답의 `stop_reason`을 먼저 본다. `refusal`이면 그 작업을 실패로 보고 승격 경로(Haiku → Sonnet → 사람 확인)를 탄다. Sonnet 호출에는 서버 측 대체 모델 옵션(`fallbacks: "default"`, 베타 헤더 `server-side-fallback-2026-07-01`)을 켠다. 이때 응답 모델이 바뀔 수 있으므로 `llm_calls.model`에는 실제 응답 모델을 적는다. Haiku 5.5에는 이 옵션이 없다. 429·5xx는 SDK 재시도(최대 3회)에 맡긴다.
- **프롬프트 관리.** 프롬프트는 `llm/prompts/{task}.md`에 두고 파일 해시를 프롬프트 버전으로 `llm_calls`에 남긴다.
- **언어.** 입력 조항은 원문 언어(영어·스페인어) 그대로 보내고, 출력의 설명 문장은 한국어, 인용은 원문으로 받는다(C-06).

## 7. 테스트 전략

| 층 | 대상 | 방법 |
| --- | --- | --- |
| 단위 | `calc` 산식, 결정표, 조항 분할 정규식, 유효판 선택, 참조 내용 확인(코드 쪽), 초안 숫자 검증 | pytest, 고정값 |
| 골든 | CASE-1~3 기대값 | 규칙 고정값 + 모의 입력으로 `intake`→`compare` 실행. LLM 없음. CI 필수 |
| 그래프 | 분기·멈춤·재개·멱등 발행 | 가짜 LLM(고정 응답) + 테스트 DB. `human_review`의 다섯 경로, `publish_gate`, 자동 발행 분기(모두 정상 고정값) |
| 평가 | 검색, 규칙 추출, 유형 분류, 참조 내용 확인 | 실제 bge-m3와 Haiku 호출, 수동 실행(`make eval`). 자리별 질의에 기대 조항(SC1·SC3·SC4, cláusula 7.1·10.1·18, Anexo III)이 상위 k 안에 있는지, CASE-3 교차참조 불일치를 잡는지 본다. 비용이 들므로 CI에 넣지 않는다 |
| 시연 점검 | 실제 문서 전체 실행 | 시연 전에 시드한 실제 문서로 CASE-1~3 장면을 처음부터 끝까지 한 번 돌린다(07 문서의 점검표) |

## 참고

- 노드별 처리 원본: [docs/planning/04_AGENT_WORKFLOW.md](../planning/04_AGENT_WORKFLOW.md)
- LangGraph interrupt: https://docs.langchain.com/oss/python/langgraph/interrupts
