"""원클릭 템플릿 — 좌표·비밀번호·계좌·북마크는 사용자가 채우는 빈칸으로 둔다.

template = {id, name, description, task: {...}}
task 는 store.normalize_task 가 받는 모양 그대로다.
"""

from __future__ import annotations

KB_TEMPLATE: dict = {
    "id": "kb-bank-excel",
    "name": "KB국민은행 — 인증서 로그인 → 거래내역 조회 → 엑셀 저장",
    "description": "로그인은 직접, 그다음 조회·엑셀 저장을 지금 쓰는 크롬/엣지 탭에서 이어서 실행합니다.",
    "task": {
        "name": "KB 거래내역 조회·엑셀",
        "note": "① 공동인증서 로그인은 직접 ② 북마크 이름·계좌 좌표·조회 단계는 내 환경에 맞게 채우세요.",
        "startUrl": "https://obank.kbstar.com",
        "mode": "steps",
        "windowMode": "visible",
        "timeoutSeconds": 1200,
        "settleSeconds": 5,
        "waitForLogin": False,
        "schedule": {"type": "manual", "time": "09:00"},
        "steps": [
            {
                "type": "open_url",
                "url": "https://obank.kbstar.com",
                "mode": "current",
                "description": "KB국민은행 열기 (지금 쓰는 브라우저)",
            },
            {
                "type": "wait_for_login",
                "timeoutMs": 600000,
                "description": "공동인증서 로그인 — 직접 인증하면 자동으로 이어집니다",
            },
            {"type": "wait", "ms": 2500, "description": "화면 준비 대기"},
            {
                "type": "browser_bookmark",
                "title": "",
                "waitDoneMs": 0,
                "enabled": False,
                "description": "거래내역 조회 북마크 실행 — 북마크 이름을 채우세요",
            },
            {
                "type": "screen_click",
                "x": 0,
                "y": 0,
                "button": "left",
                "enabled": False,
                "description": "계좌 선택 위치 — 🖱️ 마우스 위치 찍기로 좌표를 채우세요",
            },
            {
                "type": "type_text",
                "text": "",
                "secretRef": "kb_account_pw",
                "enabled": False,
                "description": "계좌 비밀번호 — 설정 → 비밀번호 보관함에 등록한 이름(kb_account_pw)",
            },
            {
                "type": "key_press",
                "keys": "Enter",
                "enabled": False,
                "description": "비밀번호 입력 후 Enter",
            },
            {
                "type": "browser_steps",
                "steps": [],
                "startUrl": "https://obank.kbstar.com",
                "keepCurrentPage": True,
                "waitForLogin": False,
                "description": "조회·엑셀 저장 단계 — [🎬 녹화하기]로 기록해 채우세요",
            },
            {"type": "wait", "ms": 6000, "description": "엑셀 다운로드 대기"},
        ],
    },
}

KAKAO_TEMPLATE: dict = {
    "id": "kakao-bookmark",
    "name": "카카오 상담 백업 — 북마크(북마클릿) 실행",
    "description": "지금 로그인된 카카오 상담 탭에서 북마크 이름으로 북마클릿을 실행하고 완료를 기다립니다.",
    "task": {
        "name": "카카오 상담 자동백업",
        "note": "북마크 이름을 내 브라우저에 저장된 이름으로 바꾸세요.",
        "startUrl": "https://business.kakao.com",
        "mode": "steps",
        "windowMode": "visible",
        "timeoutSeconds": 1800,
        "settleSeconds": 5,
        "schedule": {"type": "manual", "time": "09:00"},
        "steps": [
            {
                "type": "open_url",
                "url": "https://business.kakao.com",
                "mode": "current",
                "description": "카카오 비즈니스 열기 (로그인 유지 탭 재사용)",
            },
            {"type": "wait", "ms": 2000, "description": "화면 준비 대기"},
            {
                "type": "browser_bookmark",
                "title": "",
                "waitDoneMs": 600000,
                "description": "북마크 실행 — 북마크 이름을 채우세요 (예: 카카오 상담 백업)",
            },
        ],
    },
}

TEMPLATES: list[dict] = [KB_TEMPLATE, KAKAO_TEMPLATE]


def get_template(template_id: str) -> dict | None:
    for item in TEMPLATES:
        if item["id"] == template_id:
            return item
    return None


def list_templates() -> list[dict]:
    return [
        {"id": item["id"], "name": item["name"], "description": item["description"], "steps": len(item["task"].get("steps") or [])}
        for item in TEMPLATES
    ]
