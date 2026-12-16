# 평가 정답 세트 (E-06)

설계는 `docs/design/10_EVALUATION.md` 2절. 이 폴더의 파일은 **초안**이다. 원본 문서가 없는 환경에서 저장소 근거(CASE JSON, 규칙 고정값, 사업 설정, 기획·설계 문서)로만 채웠고, 모든 항목이 `verified: false`다. 검토자가 원문과 대조해 하나씩 `true`로 바꾼다.

## 파일과 형식

| 파일 | 항목 | 비고 |
| --- | --- | --- |
| `retrieval.yaml` | 질의 → 기대 조항 | `match: any`는 기대 조항 중 하나, `all`은 모두가 상위 k에 있어야 맞음 |
| `labels.yaml` | 조항 → 조건 유형 | 유형은 `clause_types.yaml`의 키 |
| `rules.yaml` | 자리 → 기대 규칙 | `ambiguous: true`는 모호 판별 대상 |
| `xref.yaml` | 교차참조 → ok / broken / mismatch | CASE-3 7.1(d)→10.1(k) 포함 |
| `explain.yaml` | 대상 판정 → 허용 가설, 근거 없음이어야 할 가설 | 원인 사전이 비어 있어 `cause_keys`는 비움 |
| `drafts.yaml` | 판정 묶음 → 있어야 할 숫자·근거, 금지 표현, 일부러 어긋난 초안 | 코드 검증 4종 |
| `e2e/cases.yaml` | CASE-1~3과 모의 변형의 기대 판정·값 | `fixture`는 `backend/` 기준 CASE JSON |

모든 파일은 `meta`(형식 버전, 출처 원칙, 변경 기록)와 `items`로 이뤄진다. 항목마다 `id`, `verified`, `source`, `notes`, `mock`이 있다. 모의 자료에서 나온 항목은 `mock: true`이며 지우지 않는다.

검색 질의(`retrieval.yaml`)는 판 범위를 갖는다(D-31). 기준일 `as_of`가 있으면 그 날짜에 유효한 판, 없으면 `scope: ["<문서>@<판>", ...]`(문서는 자료 코드나 역할)에 적은 판만 검색한다. 실제 흐름에서 intake가 판을 먼저 고르기 때문이다. 둘 다 있으면 로더가 거부한다. 판을 정하지 않은 사업 전체 검색 결과는 참고 지표로만 낸다. 모의 문서는 `VL-AO-2025-02`(허용 정전 지정), `VL-NOT-2025-03`(정전 통지), `signed_terms`(체결 계약 요약, 매니페스트 키도 역할 이름)로 쓴다.

근거 참조는 UUID 대신 `{doc, version, clause}`(또는 모델 칸이면 `cell`)다. `doc`은 자료 코드(`VL-10`, `VL-03`)나 문서 역할(`contract`, `license`, `signed_terms`, `model`). `clause`는 `normalize_clause_no`로 정규화된 번호(`7.1(d)`, `SC4`, `Anexo III`, `SC4.18`, `SC4.18(a)`). 평가 러너가 색인 뒤 실제 근거 ID로 바꾼다. `quote`는 한 문장 이내(200자 이하)이고, 원문을 모르면 비워 둔다.

## 검토 순서

원문은 `SOURCES_DIR`의 로컬 자료에서 본다. 이 순서는 시연 위험이 큰 것부터다.

1. `xref.yaml` XREF-01: 모델계약 두 판(2016-05-24, 2016-06-20)에서 7.1(d)가 10.1(k)를 인용하고 벌칙 문구가 10.1(l)에 있는지, Anexo III가 10.1(l)을 인용하는지 본다. 맞으면 `verified: true`. 2016-05-24 판용 항목을 따로 추가한다.
2. `retrieval.yaml` RET-01~11(Viking Link 특별조건): SC1·SC3·SC4와 문단 번호(`SC4.18`, `SC4.21`: 단락 번호는 조건마다 1부터 다시 시작해 `SC<n>.<번호>` 키다)를 VL-10 원문에서 찾아 `clause`를 정확한 번호로 고친다. SC3의 주제는 저장소에 없으니 원문에서 확인해 질의를 다시 쓴다. RET-10·11은 VL-10과 VL-03에서 SC4가 같은 조항인지 본다.
3. `retrieval.yaml` RET-12~23(AT 계약 질의): 7.1, 7.1(b)(d)(e)(f), 10.1(k)(l), 18, Anexo III가 어느 문서·판에 있는지 확인하고 `doc`·`version`을 고친다. Anexo III의 소속 문서는 알려져 있지 않다.
4. `rules.yaml`: RULE-01·02(SC4의 80%, 93.4%), 06·07(12개월, 3년)은 원문 위치를 `evidence`에 적고 기준값이 같으면 `true`. RULE-03·05는 모의 값이라 원문으로 확인할 수 없다. 모의 항목은 `verified`가 `true`가 돼도 `mock: true`를 유지한다. RULE-04·08은 원문이 실제로 모호한지 판단한다.
5. `labels.yaml`: 조항 본문을 읽고 유형을 확정한다(두 사람 교차 확인). 지금은 5개뿐이고 설계 목표는 80~100개다.
6. `explain.yaml`, `drafts.yaml`, `e2e/cases.yaml`: CASE JSON의 expected와 대조한다. 값은 같아야 하고, 근거 없음이어야 할 가설은 원문·승인 증빙이 정말 없는지 확인한다. 변형 중 CASE JSON에 판정이 없는 것(`expected_verdict: null`, DRAFT-04의 `caution`)은 검토자가 정한다.

항목을 확인하면 `verified: true`, `notes`에 확인한 위치를 적고, 파일 머리 `changelog`에 날짜와 이유를 추가한다. 세트를 고친 뒤의 점수 변화는 세트 변경 탓인지 모델 변경 탓인지 구분해 기록한다(10 5절). 프롬프트 예시로 쓴 조항은 평가에서 빼거나 표시한다.

## 최소 세트(10 7절)와 현재 상태

최소 세트는 질의 15개, 규칙 8개다. 현재 질의 23개, 규칙 8개로 맞췄다. 목표 규모(질의 30~40, 조항 80~100, 규칙 15~20, 교차참조 10~15, 초안 묶음 6~8)에는 labels(5개), xref(5개), 질의가 못 미친다. 부족분은 원문을 보며 채운다.

현황 표는 다음으로 출력한다.

```bash
cd backend && uv run --extra dev python -c "from covlens.eval_datasets import *; print(format_summary(load_all()))"
```
