"""Concorrência do desligamento: exige PostgreSQL (o SQLite ignora FOR UPDATE)."""

import asyncio
import os

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.audit.models import AuditLog
from app.core.exceptions import AppException, ConflictException
from app.database import Base
from app.identity.models import UserAccount
from app.identity.schemas import UserAccountCreate, UserAccountUpdate
from app.identity.services import Actor, IdentityService
from app.organization.models import Employee
from app.organization.services import OrganizationService
from tests.factories import make_employee, make_org, make_user

pytestmark = [pytest.mark.pg, pytest.mark.asyncio]


@pytest.fixture
async def maker():
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _run(maker, action) -> str:
    async with maker() as s:
        try:
            await action(s)
            await s.commit()
            return "ok"
        except AppException as exc:
            await s.rollback()
            return exc.code


async def test_two_admins_offboarded_at_once_leave_one(maker):
    async with maker() as s:
        org = await make_org(s)
        employees = [await make_employee(s, org) for _ in range(2)]
        admins = [await make_user(s, employee=e, is_admin=True) for e in employees]

    def offboard(i):
        actor = Actor(id=admins[i].id, is_admin=True, permissions=frozenset())
        return lambda s: OrganizationService(s).delete_employee(employees[i].id, actor)

    assert sorted(await asyncio.gather(*[_run(maker, offboard(i)) for i in range(2)])) == ["CONFLICT", "ok"]
    async with maker() as s:
        assert await IdentityService(s).repo.count_active_admins() == 1


async def test_simultaneous_repeats_audit_once(maker):
    async with maker() as s:
        employee = await make_employee(s, await make_org(s))
        await make_user(s, employee=employee)
        admin = await make_user(s, is_admin=True)
    actor = Actor(id=admin.id, is_admin=True, permissions=frozenset())
    results = await asyncio.gather(
        *[_run(maker, lambda s: OrganizationService(s).delete_employee(employee.id, actor)) for _ in range(8)]
    )
    assert results == ["ok"] * 8
    async with maker() as s:
        count = select(func.count()).select_from(AuditLog).where(AuditLog.event_type == "employee.offboarded")
        assert (await s.execute(count)).scalar_one() == 1


@pytest.mark.parametrize("kind", ["create", "reactivate"])
async def test_account_never_ends_open_for_offboarded_employee(maker, kind):
    async with maker() as s:
        org = await make_org(s)
        employees = [await make_employee(s, org) for _ in range(10)]
        admin = await make_user(s, is_admin=True)
        users = []
        if kind == "reactivate":
            users = [await make_user(s, employee=e) for e in employees]
            for u in users:
                u.soft_delete()
            await s.commit()
    actor = Actor(id=admin.id, is_admin=True, permissions=frozenset())

    def open_account(i):
        if kind == "create":
            schema = UserAccountCreate(employee_id=employees[i].id, email=f"n{i}@test.com", password="senha-forte-1")
            return lambda s: IdentityService(s).create_user(schema, actor)
        return lambda s: IdentityService(s).update_user(users[i].id, UserAccountUpdate(is_active=True, role_ids=[]), actor)

    def offboard(i):
        return lambda s: OrganizationService(s).delete_employee(employees[i].id, actor)

    results = await asyncio.gather(
        *[_run(maker, f(i)) for i in range(10) for f in ((open_account, offboard) if i % 2 else (offboard, open_account))]
    )
    assert set(results) <= {"ok", "CONFLICT"}
    async with maker() as s:
        ids = [e.id for e in employees]
        still_open = select(func.count()).select_from(UserAccount).where(
            UserAccount.employee_id.in_(ids), UserAccount.is_active.is_(True)
        )
        assert (await s.execute(still_open)).scalar_one() == 0


async def _account_and_employee(maker, *, is_admin: bool):
    async with maker() as s:
        employee = await make_employee(s, await make_org(s))
        user = await make_user(s, employee=employee, is_admin=is_admin)
        admin = await make_user(s, is_admin=True)
    return employee, user, Actor(id=admin.id, is_admin=True, permissions=frozenset())


async def _final_state(maker, employee, user) -> tuple[bool, bool, bool]:
    async with maker() as s:
        account = await s.get(UserAccount, user.id)
        person = await s.get(Employee, employee.id)
        return person.is_offboarded, account.is_active, account.deleted_at is None


@pytest.mark.parametrize("is_admin", [False, True])
async def test_offboarding_between_first_read_and_locks_is_seen(maker, is_admin):
    """A conta estava ativa na primeira leitura; o desligamento termina antes de a atualização obter as travas."""
    employee, user, actor = await _account_and_employee(maker, is_admin=is_admin)

    async with maker() as s:
        service = IdentityService(s)
        lock_employee = service.repo.lock_employee
        interleaved = []

        async def offboard_then_lock(employee_id):
            offboard = _run(maker, lambda other: OrganizationService(other).delete_employee(employee.id, actor))
            interleaved.append(await asyncio.wait_for(offboard, 10))
            return await lock_employee(employee_id)

        service.repo.lock_employee = offboard_then_lock
        with pytest.raises(ConflictException) as exc:
            await service.update_user(
                user.id, UserAccountUpdate(is_active=True, is_admin=is_admin, role_ids=[]), actor
            )
            await s.commit()
        assert exc.value.details == {"rule": "identity.employee_offboarded"}
        await s.rollback()

    assert interleaved == ["ok"]
    assert await _final_state(maker, employee, user) == (True, False, False)


async def test_offboarding_waits_for_update_already_holding_locks(maker):
    """Ordem inversa: a atualização já tem as travas; o desligamento espera por ela e ainda encerra a conta."""
    employee, user, actor = await _account_and_employee(maker, is_admin=False)

    async with maker() as s:
        await IdentityService(s).update_user(user.id, UserAccountUpdate(is_active=True, role_ids=[]), actor)
        offboard = asyncio.create_task(
            _run(maker, lambda other: OrganizationService(other).delete_employee(employee.id, actor))
        )
        waiting = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
        async with asyncio.timeout(10):
            while True:
                async with maker() as probe:
                    if (await probe.execute(waiting)).scalar_one():
                        break
                await asyncio.sleep(0.02)
        assert not offboard.done()
        await s.commit()

    assert await asyncio.wait_for(offboard, 10) == "ok"
    assert await _final_state(maker, employee, user) == (True, False, False)


async def test_open_account_of_offboarded_employee_can_still_be_edited(maker):
    """Caso anterior ao ADR-028: repetir is_active=true numa conta que já está aberta não é reativação."""
    employee, user, actor = await _account_and_employee(maker, is_admin=False)
    async with maker() as s:
        person = await s.get(Employee, employee.id)
        person.status = "DESLIGADO"
        await s.commit()

    schema = UserAccountUpdate(is_active=True, must_change_password=True)
    assert await _run(maker, lambda s: IdentityService(s).update_user(user.id, schema, actor)) == "ok"
