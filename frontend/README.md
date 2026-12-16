# frontend

Next.js(App Router) 화면. Vercel에 배포한다(루트 디렉터리 `frontend`).

- 화면 기준: `docs/planning/06_SCREEN_SPEC.md`, `09_WIREFRAMES.md`, `10_DESIGN_SYSTEM.md`
- API 타입은 `@covlens/contracts`(생성 타입)만 쓴다.
- 환경 변수: `NEXT_PUBLIC_API_BASE_URL`만. 비밀 값은 두지 않는다.
- 작업은 `docs/design/07_WORK_BREAKDOWN.md`의 G 트랙.
- 테스트는 MSW 목 서버(`src/mocks/`)를 쓴다. 핸들러 응답은 계약 타입으로 검사된다. 로그인 목 계정은 `src/mocks/handlers.ts`의 `MOCK_USERS`.
