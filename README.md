# CovLens

다국어 계약·약정 모니터링 AI 에이전트. 계약·인가 원문, 재무모델, 운영 실적을 3방향으로 대조해 정상·주의·위반 의심·판단 불가를 내고, 사람 검토를 거쳐 내부 결과물로 발행한다.

> 상태: 설계 완료, 저장소 골격만 있다. 기능 구현은 설계 승인 뒤 `docs/design/07_WORK_BREAKDOWN.md`의 작업 순서로 시작한다.

## 구성

| 영역 | 기술 | 배포 |
| --- | --- | --- |
| `frontend` | Next.js | Vercel |
| `backend` | Python 3.12, FastAPI(api) + LangGraph(worker), 같은 Docker 이미지 | AWS EC2 (Docker, GitHub Actions) |
| DB | PostgreSQL 16 + pgvector | AWS RDS |
| 파일 | 비공개 버킷, 브라우저에서 서명 URL로 직접 업로드 | AWS S3 |
| LLM | Claude Haiku 5.5 기본, Sonnet 5.5 승격. 임베딩은 로컬 bge-m3 | |
| 외부 API | Elexon Insights API 하나 | |

## 시작하기

필요한 것: Docker, [uv](https://docs.astral.sh/uv/), Node 22 + pnpm.

```bash
cp .env.example .env
make install
make up                      # postgres, minio, api(:8000), worker
pnpm --filter web dev        # 화면 :3000
make test
```

LLM은 기본이 가짜(`LLM_BACKEND=fake`)라 API 키 없이 테스트와 로컬 실행이 된다. 실제 호출은 자기 `.env`에만 키를 넣어 `LLM_BACKEND=anthropic`으로 바꾼다. 키를 커밋하지 않는다.

## 문서

| 위치 | 내용 |
| --- | --- |
| `plan/planning/` | 기획 문서(PRD, 도메인 명세, 에이전트 흐름, 화면 등)와 `screens/` 캡처 |
| `docs/design/` | 설계 문서 00~10. 시작은 `00_DOC_SET_PLAN.md`, 판단 근거는 `09_DECISIONS.md` |
| `docs/work/STATUS.md` | 작업 상태 |
| `.claude/` | 구현·검증 에이전트 정의, `/orchestrate` skill(오케스트레이션 절차와 지시서 양식) |
| `docs/reviews/` | 설계 리뷰 기록 |
| `CLAUDE.md` | 에이전트·개발자 공통 안내 |

## 데이터

원본 자료(`dataset/`, 공개 원문 파일, `_LOCAL_ONLY`)는 이 저장소에 없다. 재배포 조건 때문이다(`docs/design/01_REQUIREMENTS.md` C-04). 시연 자료는 로컬 경로를 받는 `make seed-demo SOURCES_DIR=…`로 S3에 올린다.
