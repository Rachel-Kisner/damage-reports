from fastapi import Depends, FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from .domains.buildings.router import router as buildings_router
from .domains.assessments.router import router as assessments_router
from .domains.municipal_approvals.router import (
    router as municipal_approvals_router,
)
from .domains.users.dependencies import (  # SPRINT 3 - NEW
    get_current_user,
)
from .domains.settlement_processes.router import (  # SETTLEMENT PROCESSES - NEW
    router as settlement_processes_router,
)
from .domains.system_health.router import (  # SYSTEM HEALTH - NEW
    router as system_health_router,
)
from .domains.users.router import router as users_router
from .domains.users.service import AuthenticatedUser  # SPRINT 3 - NEW
from .schemas import (
    NotificationRecordResponse,
    NotificationModeResponse,
    NotificationModeUpdate,
    NotificationSendRequest,
    NotificationSendResponse,
)
from .services import building_access_service  # SPRINT 3 - NEW
from .services.mock_notification_service import (
    get_mock_notifications,
    get_notification_mode,
    send_mock_notification,
    set_notification_mode,
)
from .services.return_home_package_pdf_service import PACKAGE_DIRECTORY

app = FastAPI()
app.mount(
    "/generated/return-home-packages",
    StaticFiles(directory=str(PACKAGE_DIRECTORY), check_dir=False),
    name="return_home_packages",
)


@app.post(
    "/notifications/send",
    response_model=NotificationSendResponse,
)
def send_notification(
    notification: NotificationSendRequest,
) -> NotificationSendResponse:
    # FIX: no login here (as before Sprint 3). The server itself calls this
    # endpoint from the background package job, without a user session; no
    # sprint requires a login for sending. Viewing notifications
    # (GET /notifications) still requires a login and is still filtered by
    # settlement.
    return send_mock_notification(notification)


@app.get(
    "/notifications",
    response_model=list[NotificationRecordResponse],
)
def get_notifications(
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> list[NotificationRecordResponse]:
    notifications = get_mock_notifications()
    # SPRINT 3 - NEW: a MUNICIPALITY user only sees notifications of own buildings
    if not building_access_service.is_settlement_restricted(current_user):
        return notifications
    allowed_ids = building_access_service.accessible_building_ids(
        current_user,
        {notification.buildingId for notification in notifications},
    )
    return [
        notification
        for notification in notifications
        if notification.buildingId in allowed_ids
    ]


@app.get(
    "/notifications/mode",
    response_model=NotificationModeResponse,
)
def get_notifications_mode() -> NotificationModeResponse:
    return NotificationModeResponse(mode=get_notification_mode())


@app.put(
    "/notifications/mode",
    response_model=NotificationModeResponse,
)
def update_notifications_mode(
    update: NotificationModeUpdate,
) -> NotificationModeResponse:
    try:
        mode = set_notification_mode(update.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return NotificationModeResponse(mode=mode)


app.include_router(buildings_router)
app.include_router(assessments_router)
app.include_router(municipal_approvals_router)
app.include_router(users_router)
app.include_router(settlement_processes_router)  # SETTLEMENT PROCESSES - NEW
app.include_router(system_health_router)  # SYSTEM HEALTH - NEW
