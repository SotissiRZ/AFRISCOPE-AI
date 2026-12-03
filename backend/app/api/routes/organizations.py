"""Comptes et départements de l'organisation de l'utilisateur."""

import uuid

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentActor, Db
from app.core.permissions import RoleName
from app.database.models import Department, User
from app.services.user_service import UserService

router = APIRouter(tags=["organisation"])


class DepartmentOut(BaseModel):
    id: uuid.UUID
    name: str


class DepartmentIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    status: str
    department_id: uuid.UUID | None


class UserIn(BaseModel):
    email: str = Field(max_length=320)
    role: RoleName
    department_id: uuid.UUID | None = None


class UserPatch(BaseModel):
    role: RoleName = RoleName.EMPLOYEE
    department_id: uuid.UUID | None = None
    disabled: bool = False


class TemporaryPassword(BaseModel):
    """Affiché une seule fois à l'administrateur, qui le transmet à la personne."""

    password: str


def _department(department: Department) -> DepartmentOut:
    return DepartmentOut(id=department.id, name=department.name)


def _user(user: User, role: str) -> UserOut:
    return UserOut(id=user.id, email=user.email, role=role, status=user.status.value, department_id=user.department_id)


@router.get("/departments")
def departments(actor: CurrentActor, db: Db) -> list[DepartmentOut]:
    return [_department(d) for d in UserService(db).departments(actor)]


@router.post("/departments", status_code=status.HTTP_201_CREATED)
def create_department(body: DepartmentIn, actor: CurrentActor, db: Db) -> DepartmentOut:
    return _department(UserService(db).create_department(actor, body.name))


@router.get("/users")
def users(actor: CurrentActor, db: Db) -> list[UserOut]:
    return [_user(user, role) for user, role in UserService(db).accounts(actor)]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(body: UserIn, actor: CurrentActor, db: Db) -> TemporaryPassword:
    _, password = UserService(db).create(actor, body.email, body.role, body.department_id)
    return TemporaryPassword(password=password)


@router.patch("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def update_user(user_id: uuid.UUID, body: UserPatch, actor: CurrentActor, db: Db) -> None:
    UserService(db).update(actor, user_id, body.model_dump(exclude_unset=True))


@router.post("/users/{user_id}/password")
def reset_password(user_id: uuid.UUID, actor: CurrentActor, db: Db) -> TemporaryPassword:
    return TemporaryPassword(password=UserService(db).reset_password(actor, user_id))
