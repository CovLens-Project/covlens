# frontend

Next.js(App Router) 화면. Vercel에 배포한다(루트 디렉터리 `frontend`).

- 화면 기준: `docs/planning/06_SCREEN_SPEC.md`, `09_WIREFRAMES.md`, `10_DESIGN_SYSTEM.md`
- API 타입은 `@covlens/contracts`(생성 타입)만 쓴다.
- 환경 변수: `NEXT_PUBLIC_API_BASE_URL`(API 주소)과 `NEXT_PUBLIC_API_MOCKING`(`enabled`일 때만 브라우저 목 서버). 비밀 값은 두지 않는다.
- 작업은 `docs/design/07_WORK_BREAKDOWN.md`의 G 트랙.
- 테스트는 MSW 목 서버(`src/mocks/`)를 쓴다. 핸들러 응답은 계약 타입으로 검사된다. 로그인 목 계정은 `src/mocks/handlers.ts`의 `MOCK_USERS`.

## Vercel 배포

- 프로젝트 설정: Root Directory `frontend`. 프레임워크·설치 명령은 자동 감지. `vercel.json`의 `ignoreCommand`가 frontend·packages·lockfile이 안 바뀐 커밋의 빌드를 건너뛴다. 이전 커밋이 없는 클론(첫 배포, 얕은 클론)에서는 항상 빌드한다.
- 백엔드가 생기기 전까지: 환경 변수 `NEXT_PUBLIC_API_MOCKING=enabled`. 브라우저에서 MSW 목 서버가 뜨고 모든 화면 상단에 모의 데이터 띠가 보인다. 로그인 화면에 목 계정이 안내된다.
- 백엔드 연결 뒤: `NEXT_PUBLIC_API_MOCKING`을 지우고 `NEXT_PUBLIC_API_BASE_URL`에 API 주소를 넣는다. 변수가 없으면 목 코드는 번들에 들어가지 않는다(`public/mockServiceWorker.js`는 정적 파일이라 배포되지만 등록되지 않는다).

## 로컬에서 목 모드로 보기

```bash
NEXT_PUBLIC_API_MOCKING=enabled pnpm --filter web dev
```
