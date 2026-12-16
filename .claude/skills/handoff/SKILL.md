---
name: handoff
description: CovLens 작업을 다음 세션이 이어받을 수 있게 docs/work/HANDOFF.md를 지금 상태로 다시 쓰고 main에 푸시한다. 묶음이 끝났을 때, 세션을 끝내기 전, 대화가 길어져 요약이 가까울 때 쓴다.
argument-hint: [메모(선택)]
---

# 세션 인계 기록

긴 작업은 여러 세션에 걸친다. 다음 세션은 이 대화를 모르고 `docs/work/HANDOFF.md`만 본다(세션 시작 훅이 자동으로 보여 준다). 그 문서만 읽고 바로 다음 행동을 할 수 있게 쓴다.

추가 메모: $ARGUMENTS

## 언제

- 묶음 하나가 끝나 보고하기 직전(`/orchestrate` 절차의 마지막)
- 세션을 끝내거나 사람에게 넘기기 전
- 대화가 길어져 자동 요약이 가까울 때(요약 뒤에는 세부가 사라진다)
- 사람이 `/handoff`라고 할 때

## 절차

1. **사실 모으기** (기억이 아니라 명령으로 확인한다)
   ```bash
   git fetch -q && git status -sb && git log --oneline -5 origin/main
   git worktree list
   gh api "repos/{owner}/{repo}/pulls?state=open&per_page=50" --jq '.[] | [.number, .head.ref, ([.labels[].name]|join(","))] | @tsv'
   ```
   그리고 `docs/work/STATUS.md`, `docs/work/ISSUE_LOG.md`의 마지막 항목, `docs/work/IMPLEMENTATION_PLAN.md` §4의 현재 단계를 읽는다.
2. **`docs/work/HANDOFF.md`를 통째로 다시 쓴다.** 이전 내용에 덧붙이지 않는다. 아래 "문서 형식"의 절을 모두 채운다. 없으면 "없음".
3. **STATUS와 맞춘다.** HANDOFF와 STATUS가 다르면 STATUS를 먼저 고친다(STATUS가 작업 상태의 원본).
4. **커밋·푸시.** 문서만 바뀌므로 main에 바로 푸시한다.
   `docs(design): update handoff for <단계·묶음>` + 세션 꼬리말
5. 사람에게 보고할 때 HANDOFF 링크를 붙인다.

## 문서 형식

```markdown
# 세션 인계

마지막 갱신: <YYYY-MM-DD HH:MM KST> · <누가(Orchestrator 세션)> · main <커밋 해시>

## 지금 어디까지
<단계·묶음, 한두 문장. 예: 1단계 묶음 1-a 끝, 1-b 시작 전>

## 진행 중인 작업
| 작업 | 브랜치 · worktree | 상태 | 다음 행동 |
(없으면 "없음")

## 열린 PR
| PR | 작업 | 라벨 | 기다리는 것 |

## 사람에게서 기다리는 것
- <무엇을, 왜. 예: PR #7 병합(needs-human, .github 변경)>

## 다음에 할 일 (순서대로)
1. <바로 실행할 수 있는 수준으로. 예: `/orchestrate C-02 C-03 C-04`>

## 최근 결정·이슈
- D-xx, I-xx 번호와 한 줄 요약(이번 세션에서 생긴 것만)

## 환경 메모
- <세션이 바뀌면 다시 해야 하는 것. 예: 로컬 Postgres 기동, worktree 위치, .env 상태>

## 주의
- <다음 세션이 실수하기 쉬운 것. 예: X 테스트는 DB 필요>
```

## 하지 않는 것

- 비밀 값, `.env` 내용, 원본 자료 경로의 내용을 적지 않는다.
- 대화 기록을 붙여 넣지 않는다. 결정은 `09_DECISIONS.md`, 이슈는 `ISSUE_LOG.md`에 있고 여기서는 번호만 가리킨다.
