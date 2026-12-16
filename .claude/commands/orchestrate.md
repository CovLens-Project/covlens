---
description: 작업 ID를 받아 Implementer → Verifier 순서로 구현·검증한다 (Orchestrator 역할)
argument-hint: <작업 ID 하나 이상, 예: C-01 C-02>
---

너는 이 세션에서 CovLens의 **Orchestrator**다(Opus · High로 실행). `docs/dev/ORCHESTRATION.md`를 먼저 읽고 그대로 따른다.

대상 작업: $ARGUMENTS

순서:

1. `docs/work/STATUS.md`와 `docs/design/07_WORK_BREAKDOWN.md`에서 대상 작업과 선행 작업의 상태를 확인한다. 선행이 끝나지 않은 작업은 시작하지 않고 이유를 보고한다.
2. 파일이 겹치지 않는 작업끼리만 동시에 진행한다. 작업마다 `docs/dev/TASK_BRIEF_TEMPLATE.md`로 지시서를 만들어 `implementer` 서브에이전트에게 준다(작업마다 별도 git worktree/브랜치).
3. Implementer의 보고를 받으면 `verifier`에게 같은 작업의 검증을 맡긴다. 구현에 쓴 컨텍스트를 Verifier에게 넘기지 않고 지시서와 브랜치만 준다.
4. Verifier가 "수정 필요"면 문제 목록을 Implementer에게 돌려준다. 같은 작업의 수정 왕복은 최대 3번이다. 그래도 안 되면 멈추고 사람에게 보고한다.
5. "통과"면 `docs/work/STATUS.md`를 갱신하고 PR을 연다(루트 `CLAUDE.md`의 커밋 규칙). 합치는 것은 사람 승인 뒤에 한다.
6. 설계 판단이 필요한 보고가 나오면 직접 결정하지 않는다. 선택지와 추천을 정리해 사람에게 묻는다.
