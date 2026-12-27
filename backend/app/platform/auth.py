"""Local accounts: opaque session tokens, Argon2id and CSRF protection."""
from __future__ import annotations

from collections import defaultdict, deque
from hashlib import sha256
from hmac import compare_digest
import os
import logging
import re
import secrets
import time
from typing import Annotated
from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from pwdlib import PasswordHash
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from .db import get_db
from .models import User, Session, PasswordReset, now
from . import reset_mail

log=logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["Аккаунт"])
DB = Annotated[AsyncSession, Depends(get_db)]
hasher = PasswordHash.recommended()
# Equalize the expensive password verification path for unknown accounts.
_dummy_hash = hasher.hash("not-a-user-password-" + secrets.token_urlsafe(32))
COOKIE = "scrimops_session"
SESSION_SECONDS = 7 * 86400
# Local single-process throttle. Deployments with multiple workers need shared limiting.
_attempts: dict[str, deque[float]] = defaultdict(deque)


def _limit(key: str, cap: int = 10) -> None:
    t = time.monotonic()
    if len(_attempts) > 2000:
        for k, q in list(_attempts.items()):
            if not q or t - q[-1] > 300:
                _attempts.pop(k, None)
        if len(_attempts) > 2000:
            raise HTTPException(429, "Слишком много запросов. Повторите позже.")
    q = _attempts[key]
    while q and t - q[0] > 300:
        q.popleft()
    if len(q) >= cap:
        raise HTTPException(429, "Слишком много попыток. Повторите через несколько минут.")
    q.append(t)


def _hash_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def _request_marker(x_scrimops_request: Annotated[str | None, Header()] = None):
    if x_scrimops_request != "1":
        raise HTTPException(403, "Недопустимый источник запроса")


class Register(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    handle: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=10, max_length=128)

    @field_validator("email")
    @classmethod
    def valid_email(cls, v):
        v = v.strip().casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", v):
            raise ValueError("Некорректная электронная почта")
        return v

    @field_validator("handle")
    @classmethod
    def valid_handle(cls, v):
        v = v.strip()
        if not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9_-]{3,32}", v):
            raise ValueError("Имя: 3–32 буквы, цифры, _ или -")
        return v


class Login(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


def user_public(user: User) -> dict:
    return {"id": user.id, "handle": user.display_name}


def user_private(user: User, session: Session) -> dict:
    return {**user_public(user), "email": user.email, "csrf": session.csrf, "is_admin": user.is_admin}


async def create_session(db: AsyncSession, user: User, response: Response, old_token: str | None = None):
    if old_token:
        await db.execute(delete(Session).where(Session.token_hash == _hash_token(old_token)))
    token = secrets.token_urlsafe(32)
    session = Session(token_hash=_hash_token(token), user_id=user.id, csrf=secrets.token_urlsafe(32),
                      expires_at=now() + SESSION_SECONDS)
    db.add(session)
    await db.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=os.getenv("COOKIE_SECURE", "0") == "1", samesite="lax", path="/")
    return user_private(user, session)


async def get_session(db: DB, token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    if token is None or len(token) > 200:
        raise HTTPException(401, "Войдите в аккаунт")
    session = await db.get(Session, _hash_token(token))
    if session is None or session.expires_at <= now():
        raise HTTPException(401, "Сессия завершена")
    user = await db.get(User, session.user_id)
    if user is None:
        raise HTTPException(401, "Сессия завершена")
    return user, session


Auth = Annotated[tuple[User, Session], Depends(get_session)]


def current_user(auth: Auth) -> User:
    return auth[0]


def writable_user(auth: Auth, x_csrf_token: Annotated[str | None, Header()] = None,
                  x_scrimops_request: Annotated[str | None, Header()] = None) -> User:
    if x_scrimops_request != "1" or not x_csrf_token or not compare_digest(x_csrf_token.encode(), auth[1].csrf.encode()):
        raise HTTPException(403, "Недействительный защитный токен")
    return auth[0]


Reader = Annotated[User, Depends(current_user)]
Writer = Annotated[User, Depends(writable_user)]


@router.post("/register", status_code=201, dependencies=[Depends(_request_marker)])
async def register(body: Register, request: Request, response: Response, db: DB,
                   token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    _limit("register:" + (request.client.host if request.client else "unknown"))
    user = User(email=body.email, handle=body.handle.casefold(), display_name=body.handle,
                password_hash=await run_in_threadpool(hasher.hash, body.password))
    db.add(user)
    try:
        await db.flush()
        return await create_session(db, user, response, token)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Почта или имя уже зарегистрированы") from None


@router.post("/login", dependencies=[Depends(_request_marker)])
async def login(body: Login, request: Request, response: Response, db: DB,
                token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    email = body.email.strip().casefold()
    _limit("login-ip:" + (request.client.host if request.client else "unknown"), 30)
    _limit("login-user:" + email)
    user = await db.scalar(select(User).where(User.email == email).with_for_update())
    valid = await run_in_threadpool(hasher.verify, body.password, user.password_hash if user else _dummy_hash)
    if user is None or not valid:
        raise HTTPException(401, "Неверная почта или пароль")
    return await create_session(db, user, response, token)


@router.get("/me")
async def me(auth: Auth):
    return user_private(*auth)


@router.post("/logout")
async def logout(response: Response, db: DB, auth: Auth, user: Writer):
    await db.delete(auth[1])
    await db.commit()
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax",
                           secure=os.getenv("COOKIE_SECURE", "0") == "1")
    return {"ok": True}

class ChangePassword(BaseModel):
    current_password: str = Field(min_length=1,max_length=128)
    new_password: str = Field(min_length=10,max_length=128)


@router.post("/password")
async def change_password(body:ChangePassword,response:Response,db:DB,user:Writer):
    _limit("change-password:"+user.id,5)
    locked=await db.scalar(select(User).where(User.id==user.id).with_for_update())
    if not await run_in_threadpool(hasher.verify,body.current_password,locked.password_hash):
        raise HTTPException(401,"Текущий пароль неверен")
    if body.current_password==body.new_password:
        raise HTTPException(422,"Новый пароль должен отличаться от текущего")
    locked.password_hash=await run_in_threadpool(hasher.hash,body.new_password)
    await db.execute(delete(PasswordReset).where(PasswordReset.user_id==locked.id))
    await db.execute(delete(Session).where(Session.user_id==locked.id))
    return await create_session(db,locked,response)


class RequestReset(BaseModel):
    email:str=Field(min_length=5,max_length=254)

class ConfirmReset(BaseModel):
    token:str=Field(min_length=32,max_length=160)
    new_password:str=Field(min_length=10,max_length=128)

@router.get("/reset/status")
async def reset_status():
    return {"available":reset_mail.config() is not None}

def _deliver_reset(cfg,email,token):
    try:reset_mail.send_reset(cfg,email,token)
    except Exception:
        log.warning("Password recovery message could not be delivered")

@router.post("/reset/request",dependencies=[Depends(_request_marker)])
async def request_reset(body:RequestReset,request:Request,db:DB,background:BackgroundTasks):
    email=body.email.strip().casefold()
    _limit("reset-ip:"+(request.client.host if request.client else "unknown"),10)
    _limit("reset-account:"+_hash_token(email),3)
    cfg=reset_mail.config()
    if not cfg:raise HTTPException(503,"Восстановление пароля пока не настроено. Обратитесь к администратору сервиса.")
    user=await db.scalar(select(User).where(User.email==email).with_for_update())
    if user:
        token=secrets.token_urlsafe(32)
        reset=await db.get(PasswordReset,user.id)
        if reset:
            reset.token_hash=_hash_token(token);reset.expires_at=now()+1800
        else:db.add(PasswordReset(user_id=user.id,token_hash=_hash_token(token),expires_at=now()+1800))
        await db.commit()
        # Delivery occurs after the response, so SMTP latency does not directly reveal existence.
        background.add_task(_deliver_reset,cfg,email,token)
    return {"ok":True}

@router.post("/reset/confirm",dependencies=[Depends(_request_marker)])
async def confirm_reset(body:ConfirmReset,request:Request,response:Response,db:DB):
    _limit("reset-confirm:"+(request.client.host if request.client else "unknown"),20)
    token_hash=_hash_token(body.token)
    user_id=await db.scalar(select(PasswordReset.user_id).where(PasswordReset.token_hash==token_hash))
    if not user_id:raise HTTPException(400,"Ссылка недействительна или устарела")
    # Always lock user before token to serialize password changes and reset issuance.
    locked=await db.scalar(select(User).where(User.id==user_id).with_for_update())
    reset=await db.get(PasswordReset,user_id,populate_existing=True)
    if not locked or not reset or reset.expires_at<=now() or not compare_digest(reset.token_hash,token_hash):
        raise HTTPException(400,"Ссылка недействительна или устарела")
    locked.password_hash=await run_in_threadpool(hasher.hash,body.new_password)
    await db.delete(reset)
    await db.execute(delete(Session).where(Session.user_id==user_id))
    await db.commit()
    response.delete_cookie(COOKIE,path="/",httponly=True,samesite="lax",secure=os.getenv("COOKIE_SECURE","0")=="1")
    return {"ok":True}
