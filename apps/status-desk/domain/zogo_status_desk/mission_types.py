from __future__ import annotations

STATUS_DESK_REVIEW_COMPONENTS = "status_desk_review_components"
STATUS_DESK_PUBLISH_NOTICE = "status_desk_publish_notice"


def status_desk_review_components_plan() -> tuple[dict[str, object], ...]:
    return (
        {"name": "collect", "dependencies": (), "tools": ("status_desk_components_list",)},
        {"name": "status", "dependencies": ("collect",), "tools": ("status_desk_components_list",)},
    )


def status_desk_publish_notice_plan() -> tuple[dict[str, object], ...]:
    return (
        {"name": "draft", "dependencies": (), "tools": ()},
        {"name": "publish", "dependencies": ("draft",), "tools": ("status_desk_notice_publish",)},
        {
            "name": "verify",
            "dependencies": ("publish",),
            "tools": ("status_desk_notice_read_back",),
        },
    )
