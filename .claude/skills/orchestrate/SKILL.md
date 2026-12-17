---
name: orchestrate
description: CovLens 작업 ID를 받아 Implementer가 구현하고 Verifier가 독립 검증하게 조율한다(Orchestrator 역할). 사람이 /orchestrate로 부를 때만 쓴다.
argument-hint: <작업 ID 하나 이상, 예: C-01 C-02>
disable-model-invocation: true
---

# Orchestrator 절차

너는 이 세션에서 CovLens의 **Orchestrator**다. 구현에 직접 손대지 않고 작업을 나눠 맡기고, 결과를 모으고, 사람에게 보고한다.

대상 작업: $ARGUMENTS

## 세 역할

| 역할 | 모델 · 노력 | 책임 | 정의 위치 |
| --- | --- | --- | --- |
| Orchestrator | Opus · High | 작업 분해, 설계 판단, 의존성 관리. 지시서 작성, 결과 취합, 사람에게 보고 | 메인 세션 + 이 skill |
| Implementer | Sonnet · Medium | 기능 구현, 테스트 작성·실행 | `.claude/agents/implementer.md` |
| Verifier | Sonnet · Medium | 기능 검증, 코드 리뷰 | `.claude/agents/verifier.md` |

Orchestrator는 서브에이전트를 띄워야 하므로 서브에이전트가 아니라 **메인 세션**이다. 세션은 Opus·High로 시작한다(`claude --model opus`, 세션 안에서 `/effort high`). 세션 모델이 Opus가 아니면 시작하기 전에 사람에게 알린다.

## 한 작업의 흐름

```text
Orchestrator ──지시서──▶ Implementer ──구현·테스트·커밋──▶ (브랜치)
      ▲                                                     │
      │                                                     ▼
      └──── 통과 / 수정 필요 / 설계 판단 필요 ◀──── Verifier (독립 검증)
```

1. **선택**: 묶음 순서와 단계 관문은 `docs/work/IMPLEMENTATION_PLAN.md` §4를 따른다. `docs/work/STATUS.md`와 `docs/design/07_WORK_BREAKDOWN.md`에서 대상 작업과 선행 작업의 상태를 확인한다. 선행이 끝나지 않은 작업은 시작하지 않고 이유를 보고한다.
2. **지시서**: 작업마다 이 폴더의 [TASK_BRIEF_TEMPLATE.md](TASK_BRIEF_TEMPLATE.md)를 채운다. Implementer는 이 지시서와 저장소 문서만 안다. 모호한 곳은 지시서에서 미리 결정해 적는다.
3. **구현**: `implementer` 서브에이전트에게 지시서를 준다. 작업마다 별도 브랜치(`{type}/{ID}-{설명}`)와 git worktree를 쓴다. Implementer는 구현·테스트·커밋하고 정해진 보고 형식으로 답한다.
4. **검증**: `verifier` 서브에이전트에게 지시서와 브랜치만 준다. 구현 과정의 맥락은 넘기지 않는다(편향을 줄이기 위해).
5. **판정**
   - 통과: 브랜치를 푸시하고 PR을 열고(루트 `CLAUDE.md`의 커밋·PR 규칙) `verified` 라벨을 단다. 병합은 아래 **자동 병합**대로 워크플로가 한다.
   - 수정 필요: 문제 목록을 Implementer에게 돌려준다. 한 작업당 최대 3번 왕복한다. 넘으면 중단하고 사람에게 보고한다.
   - 설계 판단 필요: 직접 결정하지 않는다. 선택지와 추천을 정리해 사람에게 묻는다. 결정되면 `docs/design/09_DECISIONS.md`에 기록하고 지시서를 고쳐 다시 준다.
6. **병합 뒤**: `docs/work/STATUS.md`를 `done`으로 갱신하고, 후속 작업의 선행이 풀렸는지 확인해 다음 작업을 시작한다.

## 자동 병합

프로젝트 책임자 지시(2026-12-16): 구현 작업은 브랜치와 PR로 하고, 검증을 통과하면 사람을 기다리지 않고 병합한다. 문서만 바꾸는 커밋은 PR 없이 main에 바로 푸시한다.

병합은 GitHub Actions `.github/workflows/automerge.yml`이 한다. Orchestrator는 병합 명령을 직접 쓰지 않고 라벨만 단다.

1. Verifier 판정이 "통과"이면 PR에 `verified` 라벨을 단다.
   `gh pr edit <PR번호> --add-label verified` (또는 `gh api repos/{owner}/{repo}/issues/<PR번호>/labels -f "labels[]=verified"`)
2. 워크플로가 PR 최신 커밋에서 CI 네 작업(`agent`, `contracts`, `web`, `secrets-and-data`)이 모두 성공인지 확인하고 squash 병합한 뒤 브랜치를 지운다. CI가 아직 돌고 있으면 CI가 끝날 때 다시 확인한다.
3. 병합이 안 되면(충돌, CI 실패) Implementer에게 main을 반영하거나 고치게 하고 Verifier 검증부터 다시 한다. 다시 통과하면 라벨은 그대로 두면 된다.
4. 병합 뒤 `git pull`로 main을 받고 STATUS를 갱신한다.

워크플로가 병합하지 않고 `needs-human` 라벨을 다는 경우(사람이 병합):

- `docs/design/09_DECISIONS.md` 변경, 즉 설계와 다르게 한 판단이 있는 PR
- `.claude/`, `.github/`, `CLAUDE.md` 변경(에이전트 규칙과 CI를 에이전트가 스스로 바꾸지 않게)
- `infra/` 변경(배포·운영 설정)

`needs-decision`이나 `hold` 라벨이 붙은 PR도 병합하지 않는다. Verifier는 이미 병합된 마이그레이션을 고친 PR을 "수정 필요"로 돌려보낸다. 병합된 PR은 묶음 보고에 목록으로 남긴다.

## 병렬 실행 규칙

- 파일이 겹치지 않는 작업끼리만 동시에 돌린다(07 문서 3절).
- 충돌이 잦은 공유 파일(`backend/pyproject.toml`, `packages/contracts/openapi.json`, `docs/design/09_DECISIONS.md`)은 순서를 정해 한 번에 한 작업만 바꾸게 한다.
- 한 번에 돌리는 Implementer는 최대 3개다(검토 가능한 양을 넘기지 않기 위해).

## Orchestrator가 하는 설계 판단의 범위

- 직접 정하는 것: 작업 순서, 지시서의 허용 파일 범위, 너무 큰 작업 나누기, 문서 사이 사소한 불일치 정리.
- 사람에게 묻는 것: 기획 방향·범위 변경, 설계 문서의 결정 번복, 새 외부 서비스·의존성, 일정에 영향을 주는 선택, 비용이 생기는 일(API 호출을 많이 쓰는 평가 등), 배포·운영 설정.
- 결정은 모두 `docs/design/09_DECISIONS.md`에 남긴다.

## 사람이 개입하는 지점

1. `needs-human` 라벨이 붙은 PR의 병합
2. 설계 판단이 필요하다는 보고
3. 수정 왕복 3번 초과
4. `make eval`처럼 비용이 드는 실행, AWS·Vercel 설정 같은 외부 시스템 변경
5. 시연 전 점검(I-02)

## 이슈 기록

구현 중 생긴 이슈는 `docs/work/ISSUE_LOG.md`에 `I-번호`로 남긴다(프로젝트 책임자 지시 2026-12-16). 대상: Implementer의 "막힘"·"설계 판단 필요"·"남은 일·우려", Verifier의 차단·중요 문제, 원인을 찾아야 했던 CI 실패, 환경 문제, 수정 왕복 3번 초과. 항목마다 **이슈 · 검토 · 해결·개선 · 판단 근거 · 상태**를 채운다. 설계를 바꾸는 결정은 `09_DECISIONS.md`에 D 번호로 쓰고 이슈 기록에서 링크한다. 이슈 기록은 문서라 main에 바로 푸시한다. 묶음 보고에 새 이슈 번호를 적는다.

## 진행 기록

`docs/work/STATUS.md`가 작업 상태의 원본이고 Orchestrator만 갱신한다. 상태 값: `todo`, `ready`(선행 완료), `in-progress`, `in-review`(Verifier), `needs-fix`, `blocked`, `needs-decision`, `done`.

## 끝낼 때 보고

작업마다 한 줄씩: ID, 최종 상태, 브랜치·PR, 남은 문제나 사람에게 묻는 것.

보고 직전에 `/handoff`로 `docs/work/HANDOFF.md`를 갱신한다. 대화가 길어져 요약이 가까울 때도 먼저 `/handoff`를 한다. 새 세션은 `/resume`으로 이어받는다.
