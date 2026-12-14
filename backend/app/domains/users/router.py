from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .dependencies import get_current_user
from .schemas import LoginRequest, UserResponse
from .service import (
    SESSION_COOKIE_MAX_AGE,
    SESSION_COOKIE_NAME,
    AuthenticatedUser,
    cookie_secure_enabled,
    create_session,
    delete_session,
)
router = APIRouter()


def _user_response(user: AuthenticatedUser) -> UserResponse:
    return UserResponse(
        id=user.id,
        fullName=user.full_name,
        username=user.username,
        role=user.role,
    )


@router.post("/auth/login", response_model=UserResponse)
def login(credentials: LoginRequest, response: Response) -> UserResponse:
    secure_cookie = cookie_secure_enabled()
    session = create_session(credentials.username, credentials.password)
    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password",
        )

    user, token = session
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure_cookie,
        samesite="lax",
        path="/",
    )
    return _user_response(user)


@router.get("/auth/me", response_model=UserResponse)
def get_current_user_response(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> UserResponse:
    return _user_response(current_user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request) -> Response:
    secure_cookie = cookie_secure_enabled()
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token is not None:
        delete_session(token)

    response = Response(status_code=204)
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=secure_cookie,
        samesite="lax",
        path="/",
    )
    return response
