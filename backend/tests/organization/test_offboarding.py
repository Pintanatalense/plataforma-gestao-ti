"""Desligamento de colaborador encerra o acesso local (ADR-028)."""

import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.audit.models import AuditLog
from app.audit.repository import AuditRepository
from app.core.access import load_access_context
from app.database import Base, get_db
from app.identity.critical import CriticalGrantService
from app.identity.models import PasswordResetRequest, Permission, Role, UserAccount
from app.identity.permission_catalog import sync_permission_catalog
from app.main import app
from app.organization.models import Employee
from tests.conftest import ACTIVE_TEST_DATABASE_URL
from tests.factories import headers_for, make_asset, make_asset_category, make_employee, make_org, make_user

EMP = "/api/v1/organization/employees"
IDENTITY = "/api/v1/identity"
UPDATE_EMP, UPDATE_USER = "organization.employees.update", "identity.users.update"

WAYS = {
    "delete": ("delete", None),
    "is_active": ("patch", {"is_active": False}),
    "status": ("patch", {"status": "DESLIGADO"}),
    "status_minusculo": ("patch", {"status": " desligado "}),
    "os_dois": ("patch", {"status": "DESLIGADO", "is_active": False}),
}


# Cada requisição usa a própria sessão, então o banco precisa ser visto por várias conexões: o SQLite em memória do
# conftest só existe numa delas. Aqui ele vira um arquivo temporário; no PostgreSQL, é o mesmo banco descartável.
Session = async_sessionmaker(expire_on_commit=False)


@pytest.fixture(autouse=True)
async def _database(setup_database, tmp_path):
    sqlite = ACTIVE_TEST_DATABASE_URL.startswith("sqlite")
    url = f"sqlite+aiosqlite:///{tmp_path / 'offboarding.db'}" if sqlite else ACTIVE_TEST_DATABASE_URL
    engine = create_async_engine(url, poolclass=NullPool)
    if sqlite:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    Session.configure(bind=engine)
    yield
    await engine.dispose()


@pytest.fixture
async def db_session(_database):
    async with Session() as session:
        yield session


@pytest.fixture
async def client(_database):
    """Uma sessão por requisição, com commit/rollback como o ``get_db`` real (a do conftest não desfaz nada)."""

    async def _get_db():
        async with Session() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = _get_db
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://testserver"
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
async def env(db_session):
    org = await make_org(db_session)
    employee = await make_employee(db_session, org)
    user = await make_user(db_session, employee=employee)
    admin = await make_user(db_session, is_admin=True)
    return {"org": org, "employee": employee, "user": user, "admin": admin, "h": headers_for(admin)}


async def _send(client, employee_id, headers, way="delete"):
    method, body = WAYS[way]
    kwargs = {"json": body} if body is not None else {}
    return await client.request(method.upper(), f"{EMP}/{employee_id}", headers=headers, **kwargs)


async def _login(client, user):
    return await client.post(f"{IDENTITY}/login", data={"username": user.email, "password": "123"})


async def _session(client, user):
    return {"Authorization": f"Bearer {(await _login(client, user)).json()['access_token']}"}


async def _row(model, row_id):
    async with Session() as s:
        return await s.get(model, row_id)


async def _events(entity_id, *types):
    async with Session() as s:
        stmt = select(AuditLog).where(AuditLog.entity_id == entity_id, AuditLog.event_type.in_(types))
        return list((await s.execute(stmt)).scalars())


# --- 1, 3, 4 e 9: todos os caminhos encerram conta e sessão -----------------------------------------


@pytest.mark.parametrize("way", WAYS)
async def test_every_path_closes_account_and_sessions(client, env, way):
    old = await _session(client, env["user"])
    assert (await client.get(f"{IDENTITY}/me", headers=old)).status_code == 200

    resp = await _send(client, env["employee"].id, env["h"], way)
    assert resp.status_code in (200, 204), resp.text

    assert (await client.get(f"{IDENTITY}/me", headers=old)).status_code == 401
    assert (await _login(client, env["user"])).status_code == 401

    emp, user = await _row(Employee, env["employee"].id), await _row(UserAccount, env["user"].id)
    assert (emp.status, emp.is_active) == ("DESLIGADO", False)
    assert emp.deleted_at is not None and emp.deactivated_at is not None
    assert user.is_active is False and user.deleted_at is not None
    assert user.employee_id == emp.id  # vínculo e histórico preservados

    [event] = await _events(emp.id, "employee.offboarded")
    assert event.user_id == env["admin"].id and event.category == "security" and event.data == {"account": "closed"}
    [closed] = await _events(user.id, "identity.user_deactivated")
    assert closed.user_id == env["admin"].id and closed.data == {"via": "employee_offboarding"}


async def test_chat_access_and_open_reset_link_stop_working(client, db_session, env):
    db_session.add(
        PasswordResetRequest(
            email_hash="x", user_id=env["user"].id, token_hash="t",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    await db_session.commit()
    async with Session() as s:
        assert await load_access_context(s, env["user"].id) is not None
    assert (await _send(client, env["employee"].id, env["h"])).status_code == 204
    async with Session() as s:
        assert await load_access_context(s, env["user"].id) is None
        assert (await s.execute(select(PasswordResetRequest.used_at))).scalar_one() is not None


# --- 2: sem conta vinculada -------------------------------------------------------------------------


async def test_without_account_needs_only_the_employee_permission(client, db_session, env):
    other = await make_employee(db_session, env["org"])
    hr = await make_user(db_session)
    assert (await _send(client, other.id, headers_for(hr, UPDATE_EMP))).status_code == 204
    assert (await _row(Employee, other.id)).status == "DESLIGADO"
    [event] = await _events(other.id, "employee.offboarded")
    assert event.data == {"account": "none"} and event.user_id == hr.id


# --- 6: permissões ----------------------------------------------------------------------------------


@pytest.mark.parametrize("way", WAYS)
async def test_with_account_both_permissions_are_required(client, db_session, env, way):
    operator = await make_user(db_session)
    for perms in ((UPDATE_EMP,), (UPDATE_USER,)):
        assert (await _send(client, env["employee"].id, headers_for(operator, *perms), way)).status_code == 403
    assert (await _row(Employee, env["employee"].id)).status == "ATIVO"
    assert (await _login(client, env["user"])).status_code == 200
    both = headers_for(operator, UPDATE_EMP, UPDATE_USER)
    assert (await _send(client, env["employee"].id, both, way)).status_code in (200, 204)


async def test_already_closed_account_still_requires_both_permissions(client, db_session, env):
    await client.delete(f"{IDENTITY}/users/{env['user'].id}", headers=env["h"])
    operator = await make_user(db_session)
    assert (await _send(client, env["employee"].id, headers_for(operator, UPDATE_EMP))).status_code == 403


async def test_operator_cannot_offboard_admin_or_more_powerful_user(client, db_session, env):
    operator = await make_user(db_session)
    both = headers_for(operator, UPDATE_EMP, UPDATE_USER)

    boss = await make_employee(db_session, env["org"])
    await make_user(db_session, employee=boss, is_admin=True)
    assert (await _send(client, boss.id, both)).status_code == 403

    role = Role(name="Mais poder", permissions=[Permission(code="stock.write", description="x")])
    strong = await make_employee(db_session, env["org"])
    account = UserAccount(email="strong@test.local", hashed_password="x", employee_id=strong.id, roles=[role])
    db_session.add(account)
    await db_session.commit()
    assert (await _send(client, strong.id, both)).status_code == 403
    assert (await _row(Employee, strong.id)).is_active and (await _row(UserAccount, account.id)).is_active


# --- autodesligamento e último administrador --------------------------------------------------------


@pytest.mark.parametrize("way", WAYS)
async def test_last_admin_cannot_be_offboarded_not_even_by_themselves(client, db_session, way):
    employee = await make_employee(db_session, await make_org(db_session))
    admin = await make_user(db_session, employee=employee, is_admin=True)
    assert (await _send(client, employee.id, headers_for(admin), way)).status_code == 409
    assert (await _row(Employee, employee.id)).status == "ATIVO"
    assert (await _row(UserAccount, admin.id)).is_active
    assert await _events(employee.id, "employee.offboarded") == []


async def test_self_offboarding_is_allowed_when_another_admin_remains(client, db_session, env):
    employee = await make_employee(db_session, env["org"])
    me = await make_user(db_session, employee=employee, is_admin=True)
    h = headers_for(me)
    assert (await _send(client, employee.id, h)).status_code == 204
    assert (await client.get(f"{IDENTITY}/me", headers=h)).status_code == 401


# --- 7: repetição -----------------------------------------------------------------------------------


async def test_repeating_changes_nothing(client, db_session, env):
    await _send(client, env["employee"].id, env["h"])
    emp, user = await _row(Employee, env["employee"].id), await _row(UserAccount, env["user"].id)
    for way in WAYS:
        assert (await _send(client, emp.id, env["h"], way)).status_code in (200, 204)
    emp2, user2 = await _row(Employee, emp.id), await _row(UserAccount, user.id)
    assert (emp2.deleted_at, emp2.deactivated_at) == (emp.deleted_at, emp.deactivated_at)
    assert (user2.deleted_at, user2.token_version) == (user.deleted_at, user.token_version)
    assert len(await _events(emp.id, "employee.offboarded")) == 1
    assert len(await _events(user.id, "identity.user_deactivated")) == 1

    # Corrigir o cadastro de quem já saiu (a tela reenvia is_active=false) não exige gerir usuários.
    hr = headers_for(await make_user(db_session), UPDATE_EMP)
    resp = await client.patch(f"{EMP}/{emp.id}", json={"phone": "11999998888", "is_active": False}, headers=hr)
    assert resp.status_code == 200 and resp.json()["phone"] == "11999998888"


async def test_repeating_closes_account_left_open_by_old_versions(client, db_session, env):
    env["employee"].soft_delete()
    env["employee"].status = "DESLIGADO"
    await db_session.commit()
    assert (await _login(client, env["user"])).status_code == 200  # situação herdada
    assert (await _send(client, env["employee"].id, env["h"])).status_code == 204
    assert (await _login(client, env["user"])).status_code == 401
    [event] = await _events(env["employee"].id, "employee.offboarded")
    assert event.data == {"account": "closed"}


# --- 5: reativação ----------------------------------------------------------------------------------


@pytest.mark.parametrize("body", [{"is_active": True}, {"status": "ATIVO"}, {"status": "ATIVO", "is_active": True}])
async def test_reactivating_employee_keeps_account_closed(client, env, body):
    old = await _session(client, env["user"])
    await _send(client, env["employee"].id, env["h"])
    resp = await client.patch(f"{EMP}/{env['employee'].id}", json=body, headers=env["h"])
    assert resp.status_code == 200
    assert (resp.json()["status"], resp.json()["is_active"], resp.json()["deactivated_at"]) == ("ATIVO", True, None)
    assert (await _row(UserAccount, env["user"].id)).is_active is False
    assert (await _login(client, env["user"])).status_code == 401
    assert (await client.get(f"{IDENTITY}/me", headers=old)).status_code == 401
    assert len(await _events(env["employee"].id, "employee.reactivated")) == 1


async def test_account_reactivation_is_separate_explicit_and_audited(client, db_session, env):
    await sync_permission_catalog(db_session)
    await CriticalGrantService(db_session).grant_all(env["user"].id, via="setup", actor_id=env["admin"].id)
    role = Role(name="Antigo")
    db_session.add(role)
    await db_session.flush()
    role_id, url = role.id, f"{IDENTITY}/users/{env['user'].id}"
    await db_session.commit()
    assert (await client.patch(url, json={"role_ids": [str(role_id)]}, headers=env["h"])).status_code == 200
    old = await _session(client, env["user"])
    await _send(client, env["employee"].id, env["h"])

    # Com o colaborador desligado, nenhum caminho administrativo reabre a conta.
    reopen = {"is_active": True, "role_ids": []}
    assert (await client.patch(url, json=reopen, headers=env["h"])).status_code == 409
    assert (await client.patch(f"{url}/password", json={"password": "outra-senha"}, headers=env["h"])).status_code == 404
    assert (await _row(UserAccount, env["user"].id)).is_active is False

    await client.patch(f"{EMP}/{env['employee'].id}", json={"is_active": True}, headers=env["h"])
    assert (await client.patch(url, json={"is_active": True}, headers=env["h"])).status_code == 422  # perfis explícitos
    no_perm = headers_for(await make_user(db_session), UPDATE_EMP)
    assert (await client.patch(url, json=reopen, headers=no_perm)).status_code == 403

    resp = await client.patch(url, json=reopen, headers=env["h"])
    assert resp.status_code == 200 and resp.json()["roles"] == []
    assert (await _login(client, env["user"])).status_code == 200
    assert (await client.get(f"{IDENTITY}/me", headers=old)).status_code == 401  # sessão antiga não volta
    async with Session() as s:
        assert (await s.get(UserAccount, env["user"].id)).critical_permissions == []
    [event] = await _events(env["user"].id, "identity.user_reactivated")
    assert event.user_id == env["admin"].id and event.data["roles"] == [] and event.data["critical_removed"]


async def test_admin_flag_does_not_come_back_unconfirmed(client, db_session, env):
    employee = await make_employee(db_session, env["org"])
    boss = await make_user(db_session, employee=employee, is_admin=True)
    url = f"{IDENTITY}/users/{boss.id}"
    await _send(client, employee.id, env["h"])
    await client.patch(f"{EMP}/{employee.id}", json={"is_active": True}, headers=env["h"])
    assert (await client.patch(url, json={"is_active": True, "role_ids": []}, headers=env["h"])).status_code == 422
    body = {"is_active": True, "role_ids": [], "is_admin": False}
    resp = await client.patch(url, json=body, headers=env["h"])
    assert resp.status_code == 200 and resp.json()["is_admin"] is False


@pytest.mark.parametrize("linked", [True, False])
async def test_suspended_account_follows_the_same_explicit_reactivation(client, db_session, env, linked):
    """Conta suspensa em Usuários, sem desligamento (com ou sem colaborador): também só volta com perfis informados."""
    user = env["user"] if linked else await make_user(db_session)
    url = f"{IDENTITY}/users/{user.id}"
    old = await _session(client, user)
    assert (await client.patch(url, json={"is_active": False}, headers=env["h"])).status_code == 200
    assert (await _login(client, user)).status_code == 401
    assert (await client.patch(url, json={"is_active": True}, headers=env["h"])).status_code == 422
    assert (await _row(UserAccount, user.id)).is_active is False
    assert (await client.patch(url, json={"is_active": True, "role_ids": []}, headers=env["h"])).status_code == 200
    assert (await _login(client, user)).status_code == 200
    assert (await client.get(f"{IDENTITY}/me", headers=old)).status_code == 401


async def test_no_new_account_for_offboarded_employee(client, db_session, env):
    other = await make_employee(db_session, env["org"])
    await _send(client, other.id, env["h"])
    body = {"employee_id": str(other.id), "email": "novo@test.com", "password": "senha-forte-1"}
    assert (await client.post(f"{IDENTITY}/users", json=body, headers=env["h"])).status_code == 409


# --- 8: afastamento ---------------------------------------------------------------------------------


async def test_leave_does_not_change_access(client, db_session, env):
    old = await _session(client, env["user"])
    hr = headers_for(await make_user(db_session), UPDATE_EMP)
    for status in ("AFASTADO", "ATIVO"):
        resp = await client.patch(f"{EMP}/{env['employee'].id}", json={"status": status}, headers=hr)
        assert resp.status_code == 200 and resp.json()["status"] == status and resp.json()["is_active"]
        assert (await client.get(f"{IDENTITY}/me", headers=old)).status_code == 200
        assert (await _login(client, env["user"])).status_code == 200


# --- entrada ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body", [{"status": "XPTO"}, {"status": "ATIVO", "is_active": False}, {"status": "DESLIGADO", "is_active": True}]
)
async def test_unknown_or_contradictory_status_is_refused(client, env, body):
    assert (await client.patch(f"{EMP}/{env['employee'].id}", json=body, headers=env["h"])).status_code == 422
    assert (await _row(Employee, env["employee"].id)).status == "ATIVO"


@pytest.mark.parametrize("extra", [{"status": "DESLIGADO"}, {"is_active": False}])
async def test_employee_created_as_offboarded_is_consistent(client, env, extra):
    body = {"sector_id": str(env["org"].sector.id), "name": "Ex", "registration": uuid.uuid4().hex[:8], **extra}
    out = (await client.post(EMP, json=body, headers=env["h"])).json()
    assert (out["status"], out["is_active"]) == ("DESLIGADO", False) and out["deactivated_at"]


# --- 10: falha no meio ------------------------------------------------------------------------------


@pytest.mark.parametrize("failing", ["identity.user_deactivated", "employee.offboarded"])
async def test_failure_midway_undoes_everything(client, env, monkeypatch, failing):
    old = await _session(client, env["user"])
    original = AuditRepository.create

    async def broken(self, event_type, *args, **kwargs):
        if event_type == failing:
            raise RuntimeError("falha simulada")
        return await original(self, event_type, *args, **kwargs)

    monkeypatch.setattr(AuditRepository, "create", broken)
    assert (await _send(client, env["employee"].id, env["h"])).status_code == 500
    monkeypatch.undo()

    emp, user = await _row(Employee, env["employee"].id), await _row(UserAccount, env["user"].id)
    assert (emp.status, emp.is_active, emp.deleted_at, emp.deactivated_at) == ("ATIVO", True, None, None)
    assert user.is_active and user.deleted_at is None
    assert (await client.get(f"{IDENTITY}/me", headers=old)).status_code == 200
    assert await _events(user.id, "identity.user_deactivated") == []
    assert (await _send(client, emp.id, env["h"])).status_code == 204  # e dá para tentar de novo


# --- equipamentos -----------------------------------------------------------------------------------


async def test_offboarded_employee_cannot_receive_assets_but_keeps_the_pending_ones(client, db_session, env):
    category = await make_asset_category(db_session)
    free = await make_asset(db_session, env["org"], category)
    held = await make_asset(db_session, env["org"], category, status="IN_USE", employee=env["employee"])
    await _send(client, env["employee"].id, env["h"])
    target = {"employee_id": str(env["employee"].id)}

    for action in ("deliver", "reserve"):
        resp = await client.post(f"/api/v1/movements/{free.id}/{action}", json=target, headers=env["h"])
        assert resp.status_code == 400, (action, resp.text)
    asset = (await client.get(f"/api/v1/assets/{free.id}", headers=env["h"])).json()
    base = {k: asset[k] for k in ("tag", "name", "category_id", "unit_id")}
    in_use = {**base, **target, "status": "IN_USE"}
    assert (await client.put(f"/api/v1/assets/{free.id}", json=in_use, headers=env["h"])).status_code == 400
    assert (await client.post("/api/v1/assets", json={**in_use, "tag": "NOVO"}, headers=env["h"])).status_code == 400

    # O que já estava com a pessoa continua registrado com ela e pode ser devolvido.
    assert (await client.get(f"/api/v1/assets/{held.id}", headers=env["h"])).json()["employee_id"] == target["employee_id"]
    assert (await client.post(f"/api/v1/movements/{held.id}/return", json={}, headers=env["h"])).status_code in (200, 201)


async def test_audit_carries_no_personal_data(client, env):
    await _send(client, env["employee"].id, env["h"])
    async with Session() as s:
        rows = (await s.execute(select(AuditLog.data).where(AuditLog.event_type.like("employee.%")))).scalars().all()
        assert (await s.execute(select(func.count()).select_from(AuditLog))).scalar_one() >= 2
    assert rows and not any(re.search(env["employee"].name, str(r)) for r in rows)


async def test_asset_reserved_before_the_offboarding_cannot_be_delivered_after_it(client, db_session, env):
    """Reserva não é posse: o destinatário não muda na entrega, mas a pessoa já foi desligada."""
    category = await make_asset_category(db_session)
    reserved = await make_asset(db_session, env["org"], category, status="RESERVED", employee=env["employee"])
    assert (await _send(client, env["employee"].id, env["h"])).status_code == 204

    url = f"/api/v1/movements/{reserved.id}"
    delivery = await client.post(f"{url}/deliver", json={"employee_id": str(env["employee"].id)}, headers=env["h"])
    assert delivery.status_code == 400
    asset = (await client.get(f"/api/v1/assets/{reserved.id}", headers=env["h"])).json()
    body = {k: asset[k] for k in ("tag", "name", "category_id", "unit_id", "employee_id")} | {"status": "IN_USE"}
    assert (await client.put(f"/api/v1/assets/{reserved.id}", json=body, headers=env["h"])).status_code == 400
    # a reserva pode ser desfeita normalmente
    assert (await client.post(f"{url}/cancel-reservation", headers=env["h"])).status_code == 200
