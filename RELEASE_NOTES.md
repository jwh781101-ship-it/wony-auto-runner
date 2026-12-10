# WonyAutoRunner v1.0.0

설치 없이 `.exe` 하나로 쓰는 Windows 웹 자동화 스케줄러입니다.

## 주요 기능
- **한글 대시보드** (`http://127.0.0.1:8765`) — 작업 등록·수정·삭제·즉시 실행·사용 토글
- **🎬 클릭·입력 녹화 → 단계 재생** — 비개발자도 그대로 따라 만들 수 있습니다. **iframe 안 버튼도 기록·재생**
- **🧩 북마클릿 / JS 실행** — `javascript:` 자동 정리, `_KAKAO_BACKUP_RESULT`·`_AUTO_RUNNER_DONE`·화면 진행상태로 완료 판단, alert 자동 처리
- **은행 로그인 대기** — 사람이 인증서·간편인증을 마칠 때까지 기다렸다가 계좌조회·엑셀 저장을 이어서 실행
- **다운로드 자동 저장** — 엑셀·CSV 등을 `다운로드\WonyAutoRunner\{작업명}\날짜_원본파일명` 으로 저장하고 실행 기록에 경로 표시
- **예약** — 수동 / 매일 / 매주(요일 다중) / 매월, 놓친 예약은 허용 시간(기본 15분) 안에서만 실행
- **내보내기·가져오기(JSON)** 로 담당자 PC끼리 작업 공유
- **Windows 시작 시 자동 실행**, **트레이 아이콘**, **단일 인스턴스**
- 이미 설치된 **Microsoft Edge(우선) / Chrome** 사용 — 별도 브라우저 다운로드 없음, 은행 보안프로그램 호환
- 로그인 세션은 `%LOCALAPPDATA%\WonyAutoRunner\browser-profile` 에 보관

## 설치
1. 아래 `WonyAutoRunner.exe` 다운로드 → 바탕화면에 두고 실행
2. "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**
3. 브라우저에 대시보드가 열리고 트레이에 아이콘이 생깁니다

## 확인된 빌드
GitHub Actions(`windows-latest`, Python 3.11)에서 단위 테스트·브라우저 E2E·PyInstaller 빌드·`--smoke-test` 를 통과한 파일입니다.
