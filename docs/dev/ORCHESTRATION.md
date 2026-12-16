# 에이전트 오케스트레이션 하네스

구현은 세 역할로 나눠 돌린다. 기능을 만드는 일(Implementer)과 확인하는 일(Verifier)을 다른 에이전트가 하고, 조율하는 일(Orchestrator)은 구현에 직접 손대지 않는다.

| 역할 | 모델 · 노력 | 책임 | 정의 위치 |
| --- | --- | --- | --- |
| Orchestrator | Opus · High | 작업 분해, 설계 판단, 의존성 관리. 지시서 작성, 결과 취합, 사람에게 보고 | 메인 세션 + `.claude/commands/orchestrate.md` |
| Implementer | Sonnet · Medium | 기능 구현, 테스트 작성·실행 | `.claude/agents/implementer.md` |
| Verifier | Sonnet · Medium | 기능 검증, 코드 리뷰 | `.claude/agents/verifier.md` |

Orchestrator는 서브에이전트를 띄워야 하므로 서브에이전트가 아니라 **메인 세션**이다. 세션을 Opus·High로 시작한다(`claude --model opus`, 세션 안에서 `/effort high`). Implementer·Verifier는 정의 파일의 `model`·`effort`를 따른다. 사용 중인 Claude Code 버전이 `effort`를 지원하지 않으면 정의 파일의 줄은 무시되므로 세션 기본값을 확인한다.

## 한 작업의 흐름

```text
Orchestrator ──지시서──▶ Implementer ──구현·테스트·커밋──▶ (브랜치)
      ▲                                                     │
      │                                                     ▼
      └──── 통과 / 수정 필요 / 설계 판단 필요 ◀──── Verifier (독립 검증)
```

1. **선택**: `docs/work/STATUS.md`에서 선행이 끝난 작업을 고른다. 파일이 겹치지 않는 작업끼리 병렬로 돌릴 수 있다(07 문서 3절).
2. **지시서**: `docs/dev/TASK_BRIEF_TEMPLATE.md`를 채운다. Implementer는 이 지시서와 저장소 문서만 안다.
3. **구현**: Implementer가 작업 브랜치(`{type}/{ID}-{설명}`)에서 구현·테스트·커밋하고 보고 형식으로 답한다.
4. **검증**: Verifier가 지시서와 브랜치만 받아 독립적으로 확인한다. 구현 과정의 맥락은 주지 않는다(편향을 줄이기 위해).
5. **판정**
   - 통과 → STATUS 갱신, PR 생성. 병합은 사람이 한다.
   - 수정 필요 → 문제 목록을 Implementer에게 돌려준다. 한 작업당 최대 3번 왕복. 넘으면 중단하고 사람에게 보고.
   - 설계 판단 필요 → Orchestrator가 선택지와 추천을 정리해 사람에게 묻는다. 결정되면 `09_DECISIONS.md`에 기록하고 지시서를 고쳐 다시 준다.
6. **병합 뒤**: 후속 작업의 선행이 풀렸는지 확인하고 다음 작업을 시작한다.

## 병렬 실행 규칙

- 작업마다 별도 브랜치와 git worktree를 쓴다. 같은 파일을 만지는 작업은 동시에 돌리지 않는다.
- 충돌이 잦은 공유 파일(`pyproject.toml`, `packages/contracts/openapi.json`, `docs/design/09_DECISIONS.md`)은 Orchestrator가 순서를 정해 한 번에 하나만 바꾸게 한다.
- 한 번에 돌리는 Implementer는 최대 3개(검토 가능한 양을 넘기지 않기 위해).

## Orchestrator가 하는 설계 판단의 범위

- 하는 것: 작업 순서, 지시서의 허용 파일 범위, 작업이 너무 크면 나누기, 문서 사이 사소한 불일치 정리.
- 사람에게 묻는 것: 기획 방향·범위 변경, 설계 문서의 결정 번복, 새 외부 서비스·의존성, 일정에 영향을 주는 선택, 비용이 생기는 일(API 호출을 많이 쓰는 평가 등), 배포·운영 설정.
- 결정은 모두 `docs/design/09_DECISIONS.md`에 남긴다.

## 사람이 개입하는 지점

1. PR 병합
2. 설계 판단이 필요하다는 보고
3. 수정 왕복 3번 초과
4. `make eval`처럼 비용이 드는 실행, AWS·Vercel 설정 같은 외부 시스템 변경
5. 시연 전 점검(I-02)

## 진행 기록

`docs/work/STATUS.md`가 작업 상태의 원본이다. Orchestrator가 갱신한다. 상태 값: `todo`, `ready`(선행 완료), `in-progress`, `in-review`(Verifier), `needs-fix`, `blocked`, `needs-decision`, `done`.
