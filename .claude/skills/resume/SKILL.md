---
name: resume
description: 새 세션에서 CovLens 작업을 이어받는다. docs/work/HANDOFF.md를 읽고 실제 저장소·PR 상태와 대조해 어긋난 곳을 고친 뒤 다음 할 일을 시작한다.
argument-hint: [이어서 할 작업ID(선택)]
---

# 작업 이어받기

이전 세션의 기억은 없다. 아래 순서로 상태를 복원한다. 추가 지시: $ARGUMENTS

1. **읽기**: `docs/work/HANDOFF.md` → `docs/work/STATUS.md` → `docs/work/IMPLEMENTATION_PLAN.md` §4(현재 단계) → `docs/work/ISSUE_LOG.md`에서 상태가 "열림"인 항목.
2. **대조**: HANDOFF는 쓴 시점의 사진이다. 지금과 다를 수 있으니 명령으로 확인한다.
   ```bash
   git fetch -q && git log --oneline -5 origin/main
   git worktree list
   gh api "repos/{owner}/{repo}/pulls?state=all&per_page=20" --jq '.[] | [.number, .state, (.merged_at // "-"), .head.ref] | @tsv'
   ```
   - HANDOFF에서 열려 있던 PR이 병합됐으면 STATUS를 `done`으로 고친다.
   - 남아 있는 worktree·브랜치가 병합된 작업 것이면 정리한다(`git worktree remove`, 원격 브랜치는 automerge가 지운다).
   - 진행 중이던 작업은 브랜치의 마지막 커밋과 테스트 결과로 어디까지 됐는지 확인한다. 끝나지 않았으면 지시서를 다시 만들어 Implementer에게 이어서 맡긴다.
3. **환경 복원**: HANDOFF "환경 메모"대로 한다(예: 로컬 Postgres 기동, `uv sync`, `pnpm install`).
4. **사람에게 한 줄 보고**: 무엇을 확인했고 무엇부터 할지. 사람에게서 기다리던 것이 아직이면 다시 알린다.
5. **진행**: "다음에 할 일" 1번부터. 구현 작업이면 `/orchestrate` 절차를 따른다. 이어받은 직후 HANDOFF의 "마지막 갱신"을 이 세션으로 바꿔 `/handoff`를 한 번 한다(누가 이어받았는지 남기기 위해).
