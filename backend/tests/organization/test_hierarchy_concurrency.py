"""Hierarquia sob concorrência: exige PostgreSQL (o SQLite ignora as travas)."""

import asyncio
import os

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.exceptions import AppException
from app.database import Base
from app.identity.services import Actor
from app.organization.models import Employee
from app.organization.schemas import EmployeeUpdate
from app.organization.services import OrganizationService
from tests.factories import make_employee, make_org, make_user

pytestmark = [pytest.mark.pg, pytest.mark.asyncio]

LOCK_WAITS = text(
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
)


@pytest.fixture
async def maker():
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _people(maker, names: str, managers: dict[str, str]):
    async with maker() as s:
        org = await make_org(s)
        ids = {n: (await make_employee(s, org)).id for n in names}
        for person, manager in managers.items():
            await s.execute(update(Employee).where(Employee.id == ids[person]).values(manager_id=ids[manager]))
        await s.commit()
        admin = await make_user(s, is_admin=True)
    return ids, Actor(id=admin.id, is_admin=True, permissions=frozenset())


async def _interleave(maker, actor, first: tuple, second: tuple) -> tuple[str, bool]:
    """A segunda alteração começa com a primeira feita e ainda não confirmada: termina sozinha ou espera a trava."""

    async def change(employee_id, fields) -> str:
        async with maker() as s:
            try:
                await OrganizationService(s).update_employee(employee_id, EmployeeUpdate(**fields), actor)
                await s.commit()
                return "ok"
            except AppException as exc:
                await s.rollback()
                return exc.details.get("rule") or exc.code

    async with maker() as s:
        await OrganizationService(s).update_employee(first[0], EmployeeUpdate(**first[1]), actor)
        other = asyncio.create_task(change(*second))
        async with asyncio.timeout(10):
            while not other.done():
                async with maker() as probe:
                    if (await probe.execute(LOCK_WAITS)).scalar_one():
                        break
                await asyncio.sleep(0.02)
        waited = not other.done()
        await s.commit()
    return await asyncio.wait_for(other, 10), waited


async def _has_cycle(maker) -> bool:
    async with maker() as s:
        manager = dict((await s.execute(select(Employee.id, Employee.manager_id))).all())
    for start in manager:
        above, seen = manager[start], {start}
        while above is not None:
            if above in seen:
                return True
            seen.add(above)
            above = manager[above]
    return False


async def test_crossed_changes_never_close_a_cycle(maker):
    """B responde a C e D responde a A; ao mesmo tempo, A passa a responder a B e C a D."""
    ids, actor = await _people(maker, "ABCD", {"B": "C", "D": "A"})
    result, _ = await _interleave(
        maker, actor, (ids["A"], {"manager_id": ids["B"]}), (ids["C"], {"manager_id": ids["D"]})
    )
    assert await _has_cycle(maker) is False
    assert result == "employee.manager_cycle"


async def test_changing_the_new_manager_at_the_same_time_does_not_deadlock(maker):
    """A passa a responder a B enquanto B passa a responder a C: válidas, uma espera a outra."""
    ids, actor = await _people(maker, "ABC", {})
    result, _ = await _interleave(
        maker, actor, (ids["A"], {"manager_id": ids["B"]}), (ids["B"], {"manager_id": ids["C"]})
    )
    assert result == "ok" and await _has_cycle(maker) is False


async def test_ordinary_edits_do_not_wait_for_a_hierarchy_change(maker):
    ids, actor = await _people(maker, "ABC", {})
    result, waited = await _interleave(
        maker, actor, (ids["A"], {"manager_id": ids["B"]}), (ids["C"], {"phone": "11 5555-0000"})
    )
    assert (result, waited) == ("ok", False)
