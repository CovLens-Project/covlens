# 09. 와이어프레임과 화면 캡처

[화면 기획서](06_SCREEN_SPEC.md) · [사용자 흐름](07_USER_FLOW.md) · [IA](08_IA.md)

팀원 HTML에서 가져온 배치와 수정본에서 확인한 화면을 함께 기록한다. 같은 템플릿을 쓰는 목록과 탭은 대표 사업을 기준으로 보여주고, 사업별 규칙·판정이 달라지는 화면은 별도로 캡처했다. 같은 화면의 필터 값과 개별 행은 목록 아래에서 바뀌는 상태다. 데스크톱 화면은 너비 1,440px에서 캡처했다.

## 공통 배치

```text
로그인          [제품 소개                       ][계정 · 시연 코드]
공통 셸         [브랜드 | 상단 메뉴                    | 계정 도구]
                [현재 위치] [페이지 제목 · 도구] [본문]
대시보드        [기간 필터] [지표 카드] [점검 현황] [우선 확인할 일]
목록            [검색·필터] [행 목록] → [선택한 항목 상세]
자산 상세       [자산 이름 · 설정] [6개 탭] [선택 탭의 본문]
문서 탭         [폴더와 업로드][파일 목록과 문서 도구]
규칙 상세       [조건 항목                       ][원문과 국문]
모델 매핑 상세  [모의 조항 원문                  ][시트와 선택 셀]
점검 실행       [실행 ID · 고정 입력] [진행 | 판정표 | 체크리스트 | 검토·발행]
판정표          [항목 판정 집계] [정합성 | 준수 | 괴리] → [근거와 계산]
내부 발행       [검토 요약] [검토 의견과 초안] [후속 조치] [승인·반려]
이력·보고서     [자산·기간 필터] [목록] [선택한 실행 또는 보고서]
```

## 데이터 연결 후 화면

공개 원문과 모의 입력을 연결한 시연본의 캡처다. 아래 전체 화면 목록에는 연결 전 모의 화면도 포함되어 있다. 그림 파일은 `screens/`에 있다. 캡처는 기존 단일 HTML 시연본을 찍은 것이라, 숫자·날짜 일부가 현재 데이터셋 기준값([05 시나리오](05_MVP_SCENARIO.md))과 다를 수 있다. AT Solar 연결본은 아직 캡처가 없다.

| 화면 | 캡처 |
| --- | --- |
| Viking Link · Ofgem 출처 | <img src="screens/linked-vl-source.png" alt="Viking Link · Ofgem 출처" width="360"> |
| AT Solar · CENACE 공개 모델계약 출처 | 캡처 없음 |
| Viking Link · 공개 원문만 접수 | <img src="screens/linked-vl-public-intake.png" alt="Viking Link · 공개 원문만 접수" width="360"> |
| Viking Link · 공개 입력 결측과 판단 불가 | <img src="screens/linked-vl-public-results.png" alt="Viking Link · 공개 입력 결측과 판단 불가" width="360"> |
| Viking Link · 공개 원문과 모의 입력 접수 | <img src="screens/linked-vl-mock-intake.png" alt="Viking Link · 공개 원문과 모의 입력 접수" width="360"> |
| Viking Link · 모의 가용률 결과 | <img src="screens/linked-vl-mock-results.png" alt="Viking Link · 모의 가용률 결과" width="360"> |
| Viking Link · 내부 발행 모의 보고서 | <img src="screens/linked-vl-report.png" alt="Viking Link · 내부 발행 모의 보고서" width="360"> |
| AT Solar · 공개 참고 원문과 모의 입력 접수 | 캡처 없음 |
| AT Solar · 모의 COD 결과 | 캡처 없음 |
| AT Solar · 내부 발행 모의 보고서 | 캡처 없음 |

## 연결 전 배치 예시

### 대시보드

![대시보드](screens/02.png)

### 투자자산 관리 · 문서

![문서 폴더와 자료 목록](screens/06.png)

### 분기별 점검 · 판정표

![정합성·준수·괴리와 항목 판정](screens/39.png)

### 분기별 점검 · 검토·발행

![내부 발행 검토](screens/42.png)

## 전체 화면과 대표 상태

| 화면 ID | 화면 | 캡처 |
| --- | --- | --- |
| 01 | 업무공간 로그인 | <img src="screens/01.png" alt="업무공간 로그인" width="240"> |
| 02 | 대시보드 | <img src="screens/02.png" alt="대시보드" width="240"> |
| 03 | 투자자산 관리 목록 | <img src="screens/03.png" alt="투자자산 관리 목록" width="240"> |
| 04 | Viking Link 개요 | <img src="screens/04.png" alt="Viking Link 개요" width="240"> |
| 05 | 자산 설정 | <img src="screens/05.png" alt="자산 설정" width="240"> |
| 06 | 문서 · 모든 폴더 | <img src="screens/06.png" alt="문서 · 모든 폴더" width="240"> |
| 07-1 | 문서 폴더 · 계약·규제 | <img src="screens/07-1.png" alt="문서 폴더 · 계약·규제" width="240"> |
| 07-2 | 문서 폴더 · 재무모델 | <img src="screens/07-2.png" alt="문서 폴더 · 재무모델" width="240"> |
| 07-3 | 문서 폴더 · 운영실적 | <img src="screens/07-3.png" alt="문서 폴더 · 운영실적" width="240"> |
| 07-4 | 문서 폴더 · 기술실사 | <img src="screens/07-4.png" alt="문서 폴더 · 기술실사" width="240"> |
| 08 | 문서 업로드 | <img src="screens/08.png" alt="문서 업로드" width="240"> |
| 09 | 문서 상세 · 원문/국문 | <img src="screens/09.png" alt="문서 상세 · 원문/국문" width="240"> |
| 10 | 문서 판 비교 | <img src="screens/10.png" alt="문서 판 비교" width="240"> |
| 11 | 문서 편집 | <img src="screens/11.png" alt="문서 편집" width="240"> |
| 12 | 문서 처리 실패 상세 | <img src="screens/12.png" alt="문서 처리 실패 상세" width="240"> |
| 13 | 규칙·매핑 · 규칙 추출 전 | <img src="screens/13.png" alt="규칙·매핑 · 규칙 추출 전" width="240"> |
| 14 | 규칙·매핑 · 규칙 후보 | <img src="screens/14.png" alt="규칙·매핑 · 규칙 후보" width="240"> |
| 15 | 계약 조건 상세 | <img src="screens/15.png" alt="계약 조건 상세" width="240"> |
| 16 | 원문 미리보기 | <img src="screens/16.png" alt="원문 미리보기" width="240"> |
| 17 | 규칙·매핑 · 모델 매핑 | <img src="screens/17.png" alt="규칙·매핑 · 모델 매핑" width="240"> |
| 18 | 모델 매핑 확인 | <img src="screens/18.png" alt="모델 매핑 확인" width="240"> |
| 19 | 모의 스프레드시트 상세 | <img src="screens/19.png" alt="모의 스프레드시트 상세" width="240"> |
| 20 | 규칙·매핑 · 경보 정책 | <img src="screens/20.png" alt="규칙·매핑 · 경보 정책" width="240"> |
| 21 | 실적 탭 | <img src="screens/21.png" alt="실적 탭" width="240"> |
| 22 | 점검 결과 · 빈 상태 | <img src="screens/22.png" alt="점검 결과 · 빈 상태" width="240"> |
| 23 | 이력·보고서 탭 | <img src="screens/23.png" alt="이력·보고서 탭" width="240"> |
| 24 | 검토 업무 · 빈 상태 | <img src="screens/24.png" alt="검토 업무 · 빈 상태" width="240"> |
| 25 | 분석 이력 · 목록 | <img src="screens/25.png" alt="분석 이력 · 목록" width="240"> |
| 26 | 보고서 · 목록 | <img src="screens/26.png" alt="보고서 · 목록" width="240"> |
| 27 | 분기별 점검 · 목록 | <img src="screens/27.png" alt="분기별 점검 · 목록" width="240"> |
| 28 | 점검 접수 · 자산과 기간 | <img src="screens/28.png" alt="점검 접수 · 자산과 기간" width="240"> |
| 29 | 점검 접수 · 자료 확인 | <img src="screens/29.png" alt="점검 접수 · 자료 확인" width="240"> |
| 30 | 실행 진행 | <img src="screens/30.png" alt="실행 진행" width="240"> |
| 31 | 판정표 · 판단 불가 | <img src="screens/31.png" alt="판정표 · 판단 불가" width="240"> |
| 32 | 판정 상세 · 판단 불가 | <img src="screens/32.png" alt="판정 상세 · 판단 불가" width="240"> |
| 33 | 체크리스트 · 항목 확인 | <img src="screens/33.png" alt="체크리스트 · 항목 확인" width="240"> |
| 34 | 체크리스트 · 발행 단계 잠금 | <img src="screens/34.png" alt="체크리스트 · 발행 단계 잠금" width="240"> |
| 35 | 보고서 초안 | <img src="screens/35.png" alt="보고서 초안" width="240"> |
| 36 | 보고서 초안 편집 | <img src="screens/36.png" alt="보고서 초안 편집" width="240"> |
| 37 | 자료 보완 요청 | <img src="screens/37.png" alt="자료 보완 요청" width="240"> |
| 38 | 자료 보완 후 문서 탭 | <img src="screens/38.png" alt="자료 보완 후 문서 탭" width="240"> |
| 39 | 판정표 · 3방향 대조 | <img src="screens/39.png" alt="판정표 · 3방향 대조" width="240"> |
| 40 | 판정 상세 · 근거와 계산 | <img src="screens/40.png" alt="판정 상세 · 근거와 계산" width="240"> |
| 41 | 체크리스트 · 원인 분석 | <img src="screens/41.png" alt="체크리스트 · 원인 분석" width="240"> |
| 42 | 검토 · 발행 · 확인 완료 | <img src="screens/42.png" alt="검토 · 발행 · 확인 완료" width="240"> |
| 43 | 규칙·매핑 수정 요청 | <img src="screens/43.png" alt="규칙·매핑 수정 요청" width="240"> |
| 44 | 반려 · 사유 입력 | <img src="screens/44.png" alt="반려 · 사유 입력" width="240"> |
| 45 | 내부 발행 확인 | <img src="screens/45.png" alt="내부 발행 확인" width="240"> |
| 46 | 내부 발행 완료 | <img src="screens/46.png" alt="내부 발행 완료" width="240"> |
| 47 | 보고서 발행본 | <img src="screens/47.png" alt="보고서 발행본" width="240"> |
| 48 | 분석 이력 · 실행·감사 기록 | <img src="screens/48.png" alt="분석 이력 · 실행·감사 기록" width="240"> |
| 49 | 분석 이력 · 실행 상세 | <img src="screens/49.png" alt="분석 이력 · 실행 상세" width="240"> |
| 50 | 감사 로그 상세 | <img src="screens/50.png" alt="감사 로그 상세" width="240"> |
| 51 | 검토 업무 · 후속 조치 목록 | <img src="screens/51.png" alt="검토 업무 · 후속 조치 목록" width="240"> |
| 52 | 검토 업무 · 후속 조치 상세 | <img src="screens/52.png" alt="검토 업무 · 후속 조치 상세" width="240"> |
| 53 | 자산 탭 · 점검 결과 | <img src="screens/53.png" alt="자산 탭 · 점검 결과" width="240"> |
| 54 | 자산 탭 · 이력·보고서 | <img src="screens/54.png" alt="자산 탭 · 이력·보고서" width="240"> |
| 55 | AT Solar 개요 | <img src="screens/55.png" alt="AT Solar 개요" width="240"> |
| 56 | AT Solar 규칙 · COD와 교차참조 | <img src="screens/56.png" alt="AT Solar 규칙 · COD와 교차참조" width="240"> |
| 57 | AT Solar 판정표 · 위반 의심과 판단 불가 | <img src="screens/57.png" alt="AT Solar 판정표 · 위반 의심과 판단 불가" width="240"> |
| 58 | 규칙 수정 요청 후 규칙 검토 | <img src="screens/58.png" alt="규칙 수정 요청 후 규칙 검토" width="240"> |
| 59 | 반려 완료 | <img src="screens/59.png" alt="반려 완료" width="240"> |
| 60 | 폴더 이름 바꾸기 | <img src="screens/60.png" alt="폴더 이름 바꾸기" width="240"> |
| 61 | 파일 삭제 확인 | <img src="screens/61.png" alt="파일 삭제 확인" width="240"> |
| 62 | 운영실적 업로드 · 기간과 단위 | <img src="screens/62.png" alt="운영실적 업로드 · 기간과 단위" width="240"> |
| 63 | 보정 자료 접수 화면 | <img src="screens/63.png" alt="보정 자료 접수 화면" width="240"> |
| 64 | 실행 실패 · 다시 실행 | <img src="screens/64.png" alt="실행 실패 · 다시 실행" width="240"> |
| 65 | 재개 후 판정표 | <img src="screens/65.png" alt="재개 후 판정표" width="240"> |
| 66 | 보고서 메뉴 · 미발행 초안 | <img src="screens/66.png" alt="보고서 메뉴 · 미발행 초안" width="240"> |
| 67 | 체크리스트 · 이견 입력 | <img src="screens/67.png" alt="체크리스트 · 이견 입력" width="240"> |
| 68 | 접수 · 자료 없음 | <img src="screens/68.png" alt="접수 · 자료 없음" width="240"> |
