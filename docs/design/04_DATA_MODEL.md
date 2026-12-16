# 04. 데이터 모델

작성 2026-12-16 · 2단계 산출물, 3단계 리뷰 반영. PostgreSQL 16(RDS) + pgvector, S3 키 구조, 사업 설정 데이터, 감사 이력을 정한다. 마이그레이션은 Alembic, ORM은 SQLAlchemy 2.0이다. 아래 표는 핵심 칸만 적는다. 모든 테이블에 `id uuid PK`, `created_at timestamptz`가 있다고 본다. 이 문서의 테이블·칸 이름이 기준이고, [03](03_AGENT_GRAPH.md)과 [05](05_API_SPEC.md)는 이 이름을 따른다.

## 1. 영역별 테이블

```text
계정       users
사업·자료  projects ─< documents ─< document_versions ─< clauses ─< clause_chunks
                                                      └< clause_refs, clause_labels
           document_versions(재무모델) ─< model_cells ─< cell_mappings
           document_versions(실적·체결 요약) ─< actual_series, outage_events
           uploads
실행       runs ─< run_inputs, run_input_exclusions, run_steps, market_snapshots
           jobs
규칙       runs ─< rule_versions ; approvals(규칙·매핑 승인 = 장기 메모리) ; runs ─< coverage_reports
판정       runs ─< findings ─< calc_records
원인       findings ─< explanations ─< hypotheses, questions ; findings ─< interpretation_results
검토       runs ─< review_requests ─< review_decisions ; runs ─< checklist_items
결과물     runs ─< report_drafts, watchlist_proposals, publications ; follow_ups
기록       llm_calls, audit_events
LangGraph  checkpoints, checkpoint_blobs, checkpoint_writes (라이브러리가 만든다)
```

자리 틀, 조항 유형 목록, 경보 정책은 DB가 아니라 저장소의 YAML이 원본이다(4절).

## 2. 테이블

### 2.1 계정과 사업

| 테이블 | 핵심 칸 | 비고 |
| --- | --- | --- |
| `users` | email(유일), password_hash, role(`operator`·`reviewer`), display_name | 시드 2명(OQ-05) |
| `projects` | code(`VL`·`AT`, 유일), name, language, config_key, auto_publish bool(기본 false) | `config_key`가 `domain/projects/*.yaml`을 가리킨다. 자동 발행 정책의 원본은 이 칸 하나다 |

### 2.2 자료

| 테이블 | 핵심 칸 | 비고 |
| --- | --- | --- |
| `uploads` | project_id, s3_key, filename, size, mime, issued_by, expires_at, used bool | 서명 URL 발급 기록 |
| `documents` | project_id, role, folder, title, source_url | 같은 문서의 판을 묶는 단위. role: `contract`·`license`·`model`·`regulatory_model`·`actuals`·`approval`·`notice`·`signed_terms`·`reference` |
| `document_versions` | document_id, version_label, valid_from, valid_to, language, is_mock, redistributable bool, s3_key, sha256, size, mime, ingest_status(`queued`·`running`·`done`·`failed`), text_extractable bool, uploaded_by, note | S3 키는 덮어쓰지 않는다. `(document_id, sha256)` 유일. `redistributable`이 참이면 근거 쪽 이미지를 보여준다(02 8절) |
| `clauses` | document_version_id, clause_no, heading, text, text_hash, language, page_from, page_to, bbox jsonb, needs_source_check bool | 근거 ID(`evidence_id`)는 `clause:{doc_version}:{clause_no}` 형태로 유일 |
| `clause_translations` | text_hash, target_lang(`ko`), text, status(`pending`·`done`·`check_failed`·`failed`), check_notes jsonb, llm_call_id, prompt_version, created_at | (text_hash, target_lang, prompt_version) 유일. 판이 바뀌어도 본문이 같으면 재사용(D-22) |
| `clause_chunks` | clause_id, seq, text, embedding vector(1024), tsv tsvector | GIN(tsv). 벡터는 정확 검색으로 시작(02 6절) |
| `clause_refs` | from_clause_id, to_clause_no, to_clause_id NULL, kind(`definition`·`cross_ref`), broken bool, mismatch bool, suggested_target NULL, check_note | 깨진 참조와 내용 불일치(CASE-3) |
| `clause_labels` | clause_id, label, confidence, source(`llm`·`human`) | 전수 추출 목록. 라벨은 공통 유형 목록에서만 |
| `model_cells` | document_version_id, sheet, cell, row_label, value_num, value_text, formula, unit | 칸 주소 예: `Assumptions!C8` |
| `cell_mappings` | project_id, metric, model_cell_id, status(`proposed`·`approved`·`run_approved`), definition_note | 승인 기록은 `approvals` |
| `actual_series` | document_version_id, metric, ts, value, unit, flags | UTC |
| `outage_events` | document_version_id, outage_id, start_ts, end_ts, energy_mwh, approval_doc_version_id NULL, notice_doc_version_id NULL | 차감은 `approval_doc_version_id`가 있을 때만 |

### 2.3 실행

| 테이블 | 핵심 칸 | 비고 |
| --- | --- | --- |
| `runs` | project_id, run_no(`VL-R2` 등), mode(`public`·`mock`), apply_mock_defaults bool, period_start, period_end, tz, reference_date, status, current_node, current_input_set_id, missing text[], requested_by, parent_run_id NULL | 아래 상태 표 |
| `run_inputs` | run_id, input_set_id, previous_input_set_id NULL, role, document_version_id, sha256, s3_key | 고정본(SR-05). 보완 때 새 `input_set_id` |
| `run_input_exclusions` | run_id, input_set_id, document_version_id, reason(`not_valid_on_reference_date`·`mock_in_public_run`·`superseded`) | 제외한 판과 사유(SR-03) |
| `run_steps` | run_id, input_set_id, node, stage(1·2·3), status(`pending`·`running`·`done`·`failed`·`skipped`·`waiting`), started_at, ended_at, summary jsonb | 진행 화면(SR-31). summary에 work·reuse 건수 |
| `jobs` | kind(`run.start`·`run.resume`·`document.ingest`), run_id NULL, payload jsonb, status(`queued`·`running`·`done`·`failed`), attempts, locked_at, last_error | 큐. `(status, created_at)` 색인 |
| `market_snapshots` | run_id, provider(`elexon`), indicator, period_start, period_end, s3_key, summary jsonb, fetched_at, attribution | |

실행 상태(`runs.status`):

| 상태 | 뜻 | 다음 |
| --- | --- | --- |
| `queued` | 접수됨, 작업 대기 | `running` |
| `running` | 그래프 실행 중 | `waiting_review`, `waiting_publish`, `published`, `failed` |
| `waiting_review` | `human_review`에서 멈춤 | `running`, `waiting_supplement`, `rejected`, `invalidated` |
| `waiting_supplement` | 보완 자료 등록 대기 | `running`(`:resume-after-supplement`) |
| `waiting_publish` | `publish_gate`에서 멈춤(초안 확인·편집) | `running`(`:publish`) |
| `published` | 발행 완료 | 끝 |
| `rejected` | 실행 반려, 발행 없이 종료 | 끝 |
| `failed` | 시도 3회 실패 | `running`(`:retry`) |
| `invalidated` | 검토 대기 중 자료가 바뀌어 무효 | 끝(새 실행이 `parent_run_id`로 연결) |

활성 실행 유일성: `CREATE UNIQUE INDEX ON runs(project_id, mode, period_start, period_end) WHERE status IN ('queued','running','waiting_review','waiting_supplement','waiting_publish')`(SR-02). 실행 방식을 넣어 같은 기간의 공개 원문 접수와 모의 시연이 함께 있을 수 있다(시연 대본의 케이스 1 → 케이스 2 순서).

### 2.4 규칙과 승인

| 테이블 | 핵심 칸 | 비고 |
| --- | --- | --- |
| `rule_versions` | project_id, slot_key, run_id, input_set_id, metric, comparator, threshold jsonb, period, deductions jsonb, consequence, formula_id, input_refs jsonb, evidence_ids text[], basis_clause_hashes text[], quote, status, interpretations jsonb NULL, author(`llm:{model}`·`user:{id}`·`mock_defaults`), supersedes_id NULL | 내용이 바뀌면 새 행. 판정은 항상 특정 버전을 가리킨다(Q-02) |
| `approvals` | target_kind(`rule`·`mapping`), target_id, approved_by, scope(`long_term`·`run`), run_id, basis_clause_hashes text[], approved_at, revoked_reason NULL | 장기 메모리. 조항 본문 해시가 바뀌면 `revoked_reason='basis_changed'`(SR-24) |
| `coverage_reports` | run_id, input_set_id, slot_template_version, by_type jsonb(대상 유형, 규칙 있음, 누락) | SR-19 |

규칙 상태(`rule_versions.status`): `reused`(재사용), `pending_approval`(신규, 승인 대기), `needs_human`(사람 확인), `run_approved`(모의 기본 조건, 이 실행만), `human_revised`(검토자가 고친 규칙이나 고른 해석). `rule_versions.slot_key`는 YAML 자리 틀의 키다.

### 2.5 판정과 원인

| 테이블 | 핵심 칸 | 비고 |
| --- | --- | --- |
| `findings` | run_id, input_set_id, rule_version_id NULL, item_key, stage, verdict(`normal`·`caution`·`suspected_breach`·`undeterminable`), reason_codes text[], flags text[](`human_check`·`pending_approval`·`provisional`·`mock`), consistency jsonb, compliance jsonb, deviation jsonb, evidence jsonb, alert_policy_version, next_test_date, overridden_by_review bool | 판정표 한 줄. 회차(`input_set_id`)별로 남는다 |
| `calc_records` | finding_id, formula_id, formula_version, inputs jsonb, intermediates jsonb, result jsonb | 입력 사본과 출처(칸 주소·실적 행) 포함 |
| `explanations` | finding_id, factors jsonb, residual_ratio, unexplained bool, forecast jsonb | `원인 미확정` 표지는 여기 한 곳(SR-21) |
| `hypotheses` | explanation_id, text, check jsonb(tool, args), outcome(`supported`·`refuted`·`no_evidence`·`uncertain`), evidence jsonb | |
| `questions` | explanation_id, to_role, text, reason | 발송하지 않는다 |
| `interpretation_results` | finding_id, label(`A`·`B`), description, calc_record_id, verdict | 검토 화면 미리보기용 |

`evidence`는 근거 목록이다. 항목마다 종류가 있다: `clause`(조항), `document`(승인 문서 등 문서 단위), `model_cell`(모델 칸), `actual_row`(실적 행), `calc`(계산 기록). 형식은 05 1절.

### 2.6 검토와 결과물

| 테이블 | 핵심 칸 | 비고 |
| --- | --- | --- |
| `review_requests` | run_id, input_set_id, kind(`rule`·`mapping`·`interpretation`·`version_conflict`·`missing_type`), target_id, why, options jsonb, impact jsonb, status | 결정할 것 하나당 한 행. 판정 확인은 체크리스트로 |
| `review_decisions` | request_id NULL, run_id, reviewer_id, action(`approve`·`revise`·`reject`·`supplement`·`reject_run`), reason text NOT NULL CHECK(length > 0), payload jsonb | 빈 사유는 DB 제약으로도 막는다(SR-33) |
| `checklist_items` | run_id, input_set_id, finding_id, status(`unchecked`·`agreed`·`disagreed`), note NOT NULL(확인·이견 모두), checked_by | 화면 33·67. 모두 확인해야 결정 제출 가능 |
| `report_drafts` | run_id, input_set_id, version, sections jsonb(문장, 근거), validation jsonb, edited_by NULL | |
| `watchlist_proposals` | run_id, finding_id, reason, recheck_date | |
| `publications` | run_id, version, report_draft_id, published_by(사용자 ID 또는 `auto`), s3_key, published_at | `(run_id, version)` 유일. 발행 뒤 수정은 새 version(SR-26) |
| `follow_ups` | run_id, finding_id, publication_id(발행이 만든다), title, owner, due_date, status(open·done), source, linked, snapshot(발행 때 근거 묶음), log(변경 기록), closed_at (D-35) | 검토 업무 화면 51·52 |

### 2.7 기록

| 테이블 | 핵심 칸 | 비고 |
| --- | --- | --- |
| `llm_calls` | run_id, node, task, requested_model, model(실제 응답 모델), prompt_version, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, latency_ms, stop_reason, outcome, cost_usd, evidence_ids | 프롬프트 원문은 저장하지 않는다. 실행 비용은 이 합계 |
| `audit_events` | run_id NULL, actor(사용자 ID 또는 `agent`), event, target, data jsonb, at | 접수 고정, 승인, 반려, 가설 검증 도구 호출, 발행, 무효화 등. 감사 로그 화면 48~50 |

`publish`는 감사 이력 묶음(자료 해시, 사용 규칙, 산식과 입력, 모델 호출, 사람 결정의 ID와 해시)을 `s3://…/runs/{run_id}/audit/v{n}.json`으로 닫는다(흐름 상세판 06 단계 8).

## 3. S3 키 구조

```text
s3://{bucket}/
  uploads/{project_code}/{upload_id}/{원래파일명}                 업로드 원본(불변)
  derived/{sha256}/text.json                                      추출 텍스트·쪽 좌표(해시 기준 재사용)
  derived/{sha256}/pages/{n}.png                                  재배포 가능 문서의 쪽 이미지(필요할 때 생성)
  runs/{run_id}/market/{indicator}_{from}_{to}.json              Elexon 응답 원본
  runs/{run_id}/reports/v{n}.json · v{n}.html                    발행 결과물
  runs/{run_id}/audit/v{n}.json                                   감사 이력 묶음
```

키를 덮어쓰지 않으므로 버킷 버전 관리는 켜지 않는다. 수명 주기 규칙도 두지 않는다(시연 기간 동안 보존).

## 4. 사업 설정 데이터 (코드 저장소)

DB가 아니라 저장소의 YAML에 둔다. 리뷰 가능한 텍스트이고 버전 관리가 되기 때문이다. 판정에 쓴 경보 정책 버전(파일 해시)은 `findings.alert_policy_version`에 남는다.

| 파일 · 키 | 내용 |
| --- | --- |
| `domain/clause_types.yaml` | 흐름 상세판의 조건 유형 11종(공통, 사업과 무관). "늘 뽑는 유형" 다섯 개 표시 |
| `domain/glossary.ko.yaml` | 번역 용어집(D-22). `common`(프로젝트 금융·전력 계약 공통: Availability, COD, Long-stop Date, Force Majeure, Liquidated Damages, Termination, Licensee 등)과 `projects.{code}`(사업별: Ofgem 인가조건, CENACE·PPA 용어). 항목마다 원어, 국문, 언어(en·es), 메모 |
| `domain/projects/{code}.yaml` `slots` | 자리 틀(slot_key, 유형, 검색 질의, 기대 지표), 틀 판 번호 |
| `required_inputs` | 점검 항목별 필수 자료 역할 |
| `metrics` | 표준 지표 사전(이름, 단위, 행 라벨 동의어) |
| `formulas` | 지표별 산식 ID |
| `alert_policy` | 주의 임계(여유, 중요 괴리 기준). 화면은 읽기만 한다 |
| `factor_tree`, `cause_dictionary` | 원인 분석 분해 틀과 원인 사전 |
| `market_indicators` | Viking Link만: `MID`, `SYSTEM_PRICE` |
| `mock_defaults` | 모의 기본 조건·매핑(실행 한정 승인) |
| `clause_patterns` | 문서별 조항 번호 정규식 |

## 5. 시드와 시연 데이터

- `make seed`가 사용자 2명과 사업 2개를 만든다(`auto_publish=false`).
- `make seed-demo SOURCES_DIR=…`가 로컬의 `dataset/demo/` 파일을 S3(로컬은 MinIO)로 올리고 `documents`·`document_versions`를 등록한다. 원본은 Git에 없으므로 경로를 인자로 받는다(C-04). 문서마다 역할, 실제/가상, 재배포 가능 여부를 시드 목록(`seed/demo_manifest.yaml`)에 적는다. AT-13은 사람이 옮겨 적은 발췌를 함께 넣는다(C-07).
- 테스트 고정값은 `backend/tests/fixtures/`에 모의 CSV·XLSX·JSON과 CASE JSON 사본, 규칙 고정값(YAML), 자동 발행 분기용 "모두 정상" 사례를 둔다.
