# 작업 상태

Orchestrator가 갱신한다. 작업 정의는 `docs/design/07_WORK_BREAKDOWN.md`, 진행 순서는 `IMPLEMENTATION_PLAN.md`. 상태 값은 `.claude/skills/orchestrate/SKILL.md` 참고.

| ID | 상태 | 브랜치 · PR | 비고 |
| --- | --- | --- | --- |
| S-01 | done | initial commit | 저장소 골격 |
| C-01 | done | PR #4 (d2e6112) | |
| C-02 | done | PR #8 (4bb655e) | |
| C-03 | done | PR #9 (70a37b7) | |
| C-04 | done | PR #10 (5d1b067) | |
| C-05 | done | PR #15 (6536fd1) | C-01~C-04 |
| A-01 | done | PR #3, lint 후속 PR #7 | |
| A-02 | done | PR #16 (c452f46) | A-01 |
| A-03 | done | PR #12 (c23ccf8) | |
| A-04 | done | PR #18 (30e7d5a) | A-01 |
| A-05 | done | PR #14 (db74455) | |
| B-01 | done | PR #23 (fc7743d) | A-01, A-03 |
| B-02 | done | PR #29 (39e0d55); 후속 #54, #68, #85(역할별 프로필·쪽 단위, D-36) | B-01, C-04 |
| B-03 | done | #37; 후속 #67, #82(제안 동료 우선) | B-02 |
| B-04 | done | PR #24 (9921fb5); 후속 #64, #79, #83, #84, #87, #88(D-33, D-36) | A-01 |
| B-05 | done | #35 | B-04 |
| B-06 | done | PR #22 (34569e0) | A-01, C-04 |
| B-07 | done | PR #25 (c946453) | A-01, C-04 |
| B-08 | done | #107 (D-45, 실제 응답은 사람 PC에서 시험) | A-03 |
| B-09 | done | #41 | B-03, E-02 |
| E-01 | done | PR #17 (5a24ed2) | A-01 |
| E-02 | done | PR #27 (9802b1c) | E-01 |
| E-03 | done | PR #30 (de886fc) | E-01 |
| E-04 | done | #33 | E-01 |
| E-05 | done | #46; 후속 #65, #86(holdout 질의) | B-05, E-02, E-03 |
| E-06 | done | #42 | 평가 데이터셋(10_EVALUATION) |
| D-01 | done | #38 | A-02, E-01 |
| D-02 | done | #89 (CASE-1 버전 선택 xfail 해제) | D-01, C-04 |
| D-03 | done | #91, #103 document.ingest 처리기(check_xref LLM·실제 COD 출처·재분류는 후속) | D-02, B-03, B-05~B-08, E-02 |
| D-04 | done | #92 (CASE-2 OUT-2025-03 골든은 D-05로) | D-03, E-03 |
| D-05 | done | #93 (D-37) | D-04, C-05 |
| D-06 | done | #94 (D-38) | D-05, E-04 |
| D-07 | done | #95 (D-39), #106 규칙 반려 상태(D-44) | D-06 |
| D-08 | done | #96 (D-40) | D-07, E-04 |
| F-01 | done | PR #5 (2112351) | |
| F-02 | done | #47; 자산 메타데이터 #73(D-34) | F-01, A-03, A-04 |
| F-03 | done | 조회 #76, 이력·감사 #81, 미리보기·접수 #90 (보완 후 재개는 F-04) | F-01, D-02 |
| F-04 | done | #97 (D-41), #105 결정 대상 검사·새 판 무효화(D-44) | F-03, D-07 |
| F-05 | done | #98 (D-42) | F-04, D-08 |
| F-06 | done | 대시보드·접수할 점검 #78, 후속 조치 #80(D-35), 조회 #108(D-46), 규칙·실행 #109(D-48), 문서 관리 #110(D-47) | F-05 |
| G-01 | done | PR #13 (d1a9d7f) | |
| G-02 | done | PR #19 (4534889) | F-01, G-01 |
| G-03 | done | PR #26 (a8ec22d) | G-02. 목 서버로 먼저 |
| G-04 | done | PR #31 (801fc94) | G-02 |
| G-05 | done | #36 | G-02 |
| G-06 | done | #45 | G-05 |
| G-07 | done | #48, #104 누락 유형 확인·교차참조 표시 | G-06 |
| G-08 | done | #100 | G-07 |
| G-09 | in_progress | 규칙·실적·실행 #111, 문서 관리 #113 | G-08, F-06 |
| H-01 | done | PR #20 (c6ae036) | 하루 상한 |
| H-02 | todo | | H-01 |
| H-03 | todo | | H-02 |
| I-01 | done | PR #112 (1a39890). AT-13 발췌는 D-49 방식, 맥북 실행 대기 | A-03, F-02 |
| I-02 | todo | | D-08, G-08, I-01, E-05 |
| I-03 | todo | | I-02 |
