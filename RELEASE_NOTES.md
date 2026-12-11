# WonyAutoRunner v3.0.1 — 크롬 계정(프로필) 골라 열기 · 창 목록 개선

v3.0.0 의 작은 개선판입니다. **`WonyAutoRunner.exe` 하나만 받으면 됩니다.**

## 이번에 고친 것

### 1. 🌐 주소 열기 — "어디서 열기" (브라우저·크롬 프로필 선택)
- 단계마다 **어디서 열기** 드롭다운이 생겼습니다.
  - `기본 브라우저 (자동)` — 지금까지처럼 Windows 기본 브라우저에 새 탭 (기존 동작 그대로)
  - `Chrome — 기본 프로필`
  - `Chrome — 개인 (jwh781101@gmail.com)` 처럼 **등록된 크롬 프로필마다 한 줄**
  - 엣지를 쓰면 `Edge — …` 프로필도 같은 방식으로 나옵니다.
- 프로필 목록은 Windows PC 의 크롬/엣지 `Local State` 파일에서 **자동으로 읽어 옵니다**.
  - `%LOCALAPPDATA%\Google\Chrome\User Data\Local State`
  - `%LOCALAPPDATA%\Microsoft\Edge\User Data\Local State`
- 실행은 `chrome.exe --profile-directory="Profile 1" <주소>` 로 합니다.
  - 이미 그 프로필 창이 켜져 있으면 **그 창에 새 탭**으로 열리고,
  - 꺼져 있으면 **그 프로필 창을 새로 띄웁니다.** (로그인·쿠키 그대로)
- 크롬 실행 파일은 `Program Files`, `Program Files (x86)`, `%LOCALAPPDATA%` 설치 경로와
  레지스트리 `App Paths\chrome.exe` 를 차례로 찾습니다.
- **[🔄 프로필 새로 고침]** 버튼으로 크롬에 새로 만든 프로필도 바로 목록에 나옵니다.
- 저장한 프로필이 그 PC에 없으면(다른 PC 에서 작업을 가져온 경우 등) 엉뚱한 계정으로 열지 않고
  **친절한 오류로 멈춥니다.**

### 2. 🪟 창 앞으로 — 입력칸 글자 때문에 목록이 가려지던 문제
- 기존에는 입력칸에 `카카오톡` 같은 글자가 있으면 후보 목록이 그 글자로 걸러져 다른 창이 보이지 않았습니다.
- 이제 **입력칸 위에 전체 창 목록 드롭다운**이 따로 있습니다. 입력칸에 무슨 글자가 있어도
  지금 열려 있는 창이 **전부** (`제목 — 프로세스명`) 보이고, 고르면 바로 입력칸에 채워집니다.
- 입력칸에 제목 일부를 직접 적는 방식도 그대로 됩니다.

### 3. 기타
- `/api/chrome-profiles` API 추가 (프로필·읽은 위치·실행 파일 경로·안내 문장)
- exe 스모크 테스트에 프로필 API 점검 단계 추가
- 기존 작업 파일(`tasks.json`)은 그대로 읽습니다. `browser`/`profile` 값이 없는 옛 "주소 열기"
  단계는 자동으로 **기본 브라우저 (자동)** 으로 동작합니다.

## 검증
- `pytest` **70개 통과** (Linux 로컬) — Chrome `Local State` 파싱, 프로필 폴더 필터,
  `chrome.exe` 탐색·레지스트리, `--profile-directory=…` 인자 생성, 프로필별 실행,
  없는 프로필 거부, `open_url` 스텝 저장·호환(옛 작업 → 자동), 엔진 전달, 새 API 까지 포함
- `windows-latest` CI: 단위 테스트 → PyInstaller 빌드 → exe 스모크 테스트 → 정상 기동 확인
- 빌드된 exe `--smoke-test` 에 `chrome profiles endpoint` 단계 추가

## 설치
1. 아래 Assets 의 `WonyAutoRunner.exe` 다운로드 (이전 버전 파일은 지우고 받으세요)
2. 더블클릭 (SmartScreen 경고 시 **추가 정보 → 실행**)
3. 기존 작업·설정은 `%LOCALAPPDATA%\WonyAutoRunner\` 에 그대로 남아 있습니다

## 알려진 제한
- 프로필 목록은 **Windows PC 에서만** 읽힙니다(다른 OS 에서는 목록이 비고 안내 문구가 나옵니다).
- 크롬을 완전히 종료한 상태에서 프로필을 열면 크롬이 새 창으로 뜨는 데 1~2초 걸릴 수 있습니다.
  뒤이어 오는 클릭 단계 앞에는 [⏳ 기다리기 3초]를 넣는 것을 권합니다.
