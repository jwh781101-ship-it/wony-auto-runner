"""원클릭 예시 — 좌표만 [🎯 위치 찍기]로 채우면 바로 쓸 수 있는 작업.

각 단계의 `description` 은 대시보드에 그대로 보이는 아주 쉬운 한국어다.
"""

from __future__ import annotations

import copy

KAKAO_TEMPLATE: dict = {
    "id": "kakao-bookmark-example",
    "name": "카카오 북마크 클릭 예시",
    "description": "지금 쓰는 크롬에 카카오를 열고, 북마크를 클릭한 뒤 잠시 기다립니다.",
    "task": {
        "name": "카카오 상담 백업 (예시)",
        "note": "3번째 단계의 [🎯 위치 찍기]만 누르면 바로 쓸 수 있습니다.",
        "timeoutSeconds": 900,
        "schedule": {"type": "manual", "time": "09:00"},
        "steps": [
            {
                "type": "open_url",
                "url": "https://business.kakao.com",
                "description": "카카오 비즈니스 열기 — 이미 로그인한 크롬에 새 탭으로 열립니다",
            },
            {"type": "wait", "ms": 3000, "description": "화면이 뜰 때까지 3초 기다리기"},
            {
                "type": "pause",
                "message": "카카오 탭으로 이동해 로그인하세요. 끝나면 이 창의 [확인]을 누르세요.",
                "timeoutSec": 600,
                "description": "카카오 탭에서 로그인한 뒤 [확인]",
            },
            {
                "type": "focus_window",
                "window": "Chrome",
                "maximize": True,
                "description": "크롬 창을 맨 앞으로 가져오기",
            },
            {
                "type": "screen_click",
                "x": 0,
                "y": 0,
                "button": "left",
                "description": "북마크의 '카카오 상담 백업'을 클릭할 자리 — 여기서 [🎯 위치 찍기]만 누르세요",
            },
            {"type": "wait", "ms": 10000, "description": "백업이 끝날 때까지 10초 기다리기"},
        ],
    },
}

BANK_TEMPLATE: dict = {
    "id": "bank-example",
    "name": "은행 조회 클릭 예시",
    "description": "은행 사이트를 열고, 인증서 로그인은 직접 한 뒤, 조회·저장 버튼을 눌러 줍니다.",
    "task": {
        "name": "KB 거래내역 조회 (예시)",
        "note": "클릭 단계마다 [🎯 위치 찍기]만 눌러 주세요. 인증서 비밀번호는 직접 입력합니다.",
        "timeoutSeconds": 1200,
        "schedule": {"type": "manual", "time": "09:00"},
        "steps": [
            {
                "type": "open_url",
                "url": "https://obank.kbstar.com",
                "description": "KB국민은행 열기 — 지금 쓰는 브라우저에 새 탭으로 열립니다",
            },
            {"type": "wait", "ms": 2500, "description": "화면이 뜰 때까지 2.5초 기다리기"},
            {
                "type": "pause",
                "message": "은행 탭으로 이동해 공동인증서 로그인을 하세요. 끝나면 이 창의 [확인]을 누르세요.",
                "timeoutSec": 900,
                "description": "은행 탭에서 로그인한 뒤 [확인]",
            },
            {
                "type": "focus_window",
                "window": "Chrome",
                "maximize": True,
                "description": "크롬 창을 맨 앞으로 가져오기",
            },
            {
                "type": "screen_click",
                "x": 0,
                "y": 0,
                "button": "left",
                "description": "계좌조회 메뉴를 클릭할 자리 — 여기서 [🎯 위치 찍기]만 누르세요",
            },
            {"type": "wait", "ms": 2500, "description": "조회 화면이 뜰 때까지 2.5초 기다리기"},
            {
                "type": "screen_click",
                "x": 0,
                "y": 0,
                "button": "left",
                "description": "엑셀 저장 버튼을 클릭할 자리 — 여기서 [🎯 위치 찍기]만 누르세요",
            },
            {"type": "wait", "ms": 5000, "description": "파일이 저장될 때까지 5초 기다리기"},
        ],
    },
}


def _template_list() -> list[dict]:
    return [KAKAO_TEMPLATE, BANK_TEMPLATE]


def get_template(template_id: str) -> dict | None:
    for item in _template_list():
        if item["id"] == template_id:
            return copy.deepcopy(item)
    return None


def list_templates() -> list[dict]:
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "description": item["description"],
            "steps": len(item["task"].get("steps") or []),
        }
        for item in _template_list()
    ]
