"""Desligamento operacional: checklist, conferências, responsáveis, conclusão e confidencialidade (ADR-028, Entrega 3)."""

import json
import uuid

import pytest
from sqlalchemy import select

from app.audit.models import AuditLog
from app.identity.models import Permission, Role, UserAccount
from app.offboarding.models import OffboardingProcess
from app.offboarding.services import DEFAULT_TASKS, MANAGE
from app.organization.models import Employee
from tests.factories import headers_for, make_asset, make_asset_category, make_employee, make_org, make_user

URL = "/api/v1/offboardings"
UPDATE_EMP, UPDATE_USER = "organization.employees.update", "identity.users.update"


@pytest.fixture
async def env(db_session):
    org = await make_org(db_session)
    leaver = await make_employee(db_session, org)
    account = await make_user(db_session, employee=leaver)
    admin = await make_user(db_session, employee=await make_employee(db_session, org), is_admin=True)
    role = Role(name="Desligamentos", permissions=[Permission(code=MANAGE)])
    db_session.add(role)
    officer = await make_user(db_session, employee=await make_employee(db_session, org))
    await db_session.refresh(officer, ["roles"])
    officer.roles.append(role)
    await db_session.commit()
    return {"org": org, "leaver": leaver, "account": account, "admin": admin, "officer": officer, "h": headers_for(admin)}


async def _open(client, env, **extra):
    response = await client.post(URL, json={"employee_id": str(env["leaver"].id), **extra}, headers=env["h"])
    assert response.status_code == 201, response.text
    return response.json()


async def _finish_tasks(client, env, process):
    for task in process["tasks"]:
        url = f"{URL}/{process['id']}/tasks/{task['id']}"
        assert (await client.patch(url, json={"status": "DONE"}, headers=env["h"])).status_code == 200


async def test_opening_creates_the_checklist_and_changes_nothing_else(client, db_session, env):
    process = await _open(client, env, planned_date="2027-01-15", responsible_id=str(env["officer"].id))
    assert [t["title"] for t in process["tasks"]] == list(DEFAULT_TASKS)
    assert all(t["status"] == "PENDING" and t["is_required"] for t in process["tasks"])
    assert process["planned_date"] == "2027-01-15" and process["responsible"]["id"] == str(env["officer"].id)
    assert process["pending"] == {"employee_active": True, "account_open": True, "assets": 0, "tasks": len(DEFAULT_TASKS)}
    assert (await db_session.get(Employee, env["leaver"].id)).is_active
    assert (await db_session.get(UserAccount, env["account"].id)).is_active


async def test_only_one_open_process_per_employee(client, env):
    process = await _open(client, env)
    again = await client.post(URL, json={"employee_id": str(env["leaver"].id)}, headers=env["h"])
    assert again.status_code == 409
    await client.post(f"{URL}/{process['id']}/cancel", json={"reason": "desistiu"}, headers=env["h"])
    await _open(client, env)  # encerrado o anterior, outro pode ser aberto


async def test_full_flow_from_opening_to_completion(client, db_session, env):
    h, leaver = env["h"], env["leaver"]
    category = await make_asset_category(db_session)
    laptop = await make_asset(db_session, env["org"], category)
    reserved = await make_asset(db_session, env["org"], category)
    old = await make_asset(db_session, env["org"], category)
    body = {"employee_id": str(leaver.id)}
    for asset, action in ((old, "deliver"), (laptop, "deliver"), (reserved, "reserve")):
        assert (await client.post(f"/api/v1/movements/{asset.id}/{action}", json=body, headers=h)).status_code == 200
    await client.post(f"/api/v1/movements/{old.id}/return", json={}, headers=h)  # antes do processo: não aparece nele

    process = await _open(client, env)
    url = f"{URL}/{process['id']}"
    assert {a["tag"] for a in process["assets_pending"]} == {laptop.tag, reserved.tag}
    assert process["assets_returned"] == []

    executed = (await client.post(f"{url}/execute", headers=h)).json()
    assert executed["pending"] == {"employee_active": False, "account_open": False, "assets": 2, "tasks": len(DEFAULT_TASKS)}
    assert not (await db_session.get(UserAccount, env["account"].id, populate_existing=True)).is_active

    refused = await client.post(f"{url}/complete", headers=h)
    assert refused.status_code == 409 and refused.json()["error"]["details"]["pending"]["assets"] == 2

    await client.post(f"/api/v1/movements/{laptop.id}/return", json={}, headers=h)
    await client.post(f"/api/v1/movements/{reserved.id}/cancel-reservation", headers=h)
    assert (await client.post(f"{url}/complete", headers=h)).status_code == 409  # faltam as tarefas
    await _finish_tasks(client, env, process)

    done = await client.post(f"{url}/complete", headers=h)
    assert done.status_code == 200, done.text
    done = done.json()
    assert done["status"] == "COMPLETED" and done["pending"] is None and done["closed_by"]["id"] == str(env["admin"].id)
    assert [a["tag"] for a in done["assets_returned"]] == [laptop.tag]


async def test_closed_process_is_read_only(client, env):
    process = await _open(client, env)
    url, h = f"{URL}/{process['id']}", env["h"]
    canceled = (await client.post(f"{url}/cancel", json={"reason": "vai continuar"}, headers=h)).json()
    assert canceled["status"] == "CANCELED" and canceled["cancel_reason"] == "vai continuar"
    task = f"{url}/tasks/{process['tasks'][0]['id']}"
    for method, path, body in [
        ("PATCH", url, {"planned_date": None}), ("POST", f"{url}/tasks", {"title": "x"}), ("PATCH", task, {"status": "DONE"}),
        ("POST", f"{url}/execute", None), ("POST", f"{url}/complete", None), ("POST", f"{url}/cancel", {"reason": "de novo"}),
    ]:
        assert (await client.request(method, path, json=body, headers=h)).status_code == 409, (method, path)


async def test_cancel_needs_a_reason_and_does_not_reactivate(client, db_session, env):
    process = await _open(client, env)
    url = f"{URL}/{process['id']}"
    await client.post(f"{url}/execute", headers=env["h"])
    assert (await client.post(f"{url}/cancel", json={"reason": "  "}, headers=env["h"])).status_code == 422
    assert (await client.post(f"{url}/cancel", json={"reason": "engano"}, headers=env["h"])).status_code == 200
    assert not (await db_session.get(Employee, env["leaver"].id, populate_existing=True)).is_active


async def test_tasks_record_who_when_and_can_be_reopened(client, env):
    process = await _open(client, env)
    h, task = env["h"], process["tasks"][0]
    url = f"{URL}/{process['id']}/tasks/{task['id']}"

    async def patch(**body):
        response = await client.patch(url, json=body, headers=h)
        assert response.status_code == 200, response.text
        return response.json()["tasks"][0]

    done = await patch(status="DONE", note="Encaminhado para a gestora", due_date="2027-01-10", responsible_id=str(env["officer"].id))
    assert done["completed_by"]["id"] == str(env["admin"].id) and done["completed_at"] and done["note"]
    reopened = await patch(status="PENDING")
    assert reopened["completed_by"] is None and reopened["completed_at"] is None
    assert reopened["note"] == "Encaminhado para a gestora"  # ausente não altera
    assert (await patch(note="", due_date=None))["note"] is None


async def test_required_task_is_dismissed_only_with_a_reason(client, env):
    process = await _open(client, env)
    url = f"{URL}/{process['id']}/tasks/{process['tasks'][0]['id']}"
    assert (await client.patch(url, json={"status": "NOT_APPLICABLE"}, headers=env["h"])).status_code == 422
    ok = await client.patch(url, json={"status": "NOT_APPLICABLE", "note": "não tinha e-mail"}, headers=env["h"])
    assert ok.json()["pending"]["tasks"] == len(DEFAULT_TASKS) - 1
    # com a justificativa apagada a dispensa deixaria de ter motivo
    assert (await client.patch(url, json={"note": None}, headers=env["h"])).status_code == 422


async def test_optional_extra_task_does_not_block(client, env):
    process = await _open(client, env)
    url = f"{URL}/{process['id']}"
    added = await client.post(f"{url}/tasks", json={"title": " Enviar lembrança ", "is_required": False}, headers=env["h"])
    assert added.status_code == 201
    assert added.json()["tasks"][-1]["title"] == "Enviar lembrança"
    assert added.json()["pending"]["tasks"] == len(DEFAULT_TASKS)
    assert (await client.post(f"{url}/tasks", json={"title": " "}, headers=env["h"])).status_code == 422


async def test_responsible_must_be_able_to_see_the_process(client, db_session, env):
    plain = await make_user(db_session)
    listed = {u["id"] for u in (await client.get(f"{URL}/responsibles", headers=env["h"])).json()}
    assert {str(env["admin"].id), str(env["officer"].id)} == listed
    for bad in (plain.id, env["account"].id, uuid.uuid4()):
        body = {"employee_id": str(env["leaver"].id), "responsible_id": str(bad)}
        assert (await client.post(URL, json=body, headers=env["h"])).status_code == 400
    officer_process = {"employee_id": str(env["officer"].employee_id), "responsible_id": str(env["officer"].id)}
    assert (await client.post(URL, json=officer_process, headers=env["h"])).status_code == 400  # a própria pessoa


# --- Permissões e confidencialidade ---------------------------------------------------------------------------

async def test_every_route_needs_the_specific_permission(client, db_session, env):
    process = await _open(client, env)
    viewer = await make_user(db_session, employee=await make_employee(db_session, env["org"]))
    # nem quem edita colaboradores, usuários, ativos e lê a auditoria
    h = headers_for(viewer, "organization.employees.read", UPDATE_EMP, UPDATE_USER, "assets.read", "audit.read")
    url = f"{URL}/{process['id']}"
    task = f"{url}/tasks/{process['tasks'][0]['id']}"
    for method, path in [
        ("GET", URL), ("POST", URL), ("GET", f"{URL}/responsibles"), ("GET", url), ("PATCH", url), ("GET", f"{url}/history"),
        ("POST", f"{url}/tasks"), ("PATCH", task), ("POST", f"{url}/execute"), ("POST", f"{url}/complete"),
        ("POST", f"{url}/cancel"),
    ]:
        assert (await client.request(method, path, json={}, headers=h)).status_code == 403, (method, path)


async def test_nobody_sees_or_opens_their_own_process(client, env):
    h = env["h"]
    opened = await client.post(URL, json={"employee_id": str(env["officer"].employee_id)}, headers=h)
    own = headers_for(env["officer"], MANAGE, UPDATE_EMP, UPDATE_USER)
    url = f"{URL}/{opened.json()['id']}"
    listing = await client.get(URL, headers=own)
    assert listing.json() == [] and listing.headers["X-Total-Count"] == "0"
    params = {"employee_id": str(env["officer"].employee_id)}
    assert (await client.get(URL, params=params, headers=own)).json() == []
    for method, path in [("GET", url), ("GET", f"{url}/history"), ("POST", f"{url}/execute"), ("POST", f"{url}/complete")]:
        assert (await client.request(method, path, headers=own)).status_code == 404
    assert (await client.post(URL, json=params, headers=own)).status_code == 403


async def test_execute_keeps_the_offboarding_permissions(client, db_session, env):
    process = await _open(client, env)
    url = f"{URL}/{process['id']}/execute"
    for permissions in ((MANAGE,), (MANAGE, UPDATE_EMP), (MANAGE, UPDATE_USER)):
        assert (await client.post(url, headers=headers_for(env["officer"], *permissions))).status_code == 403
    assert (await db_session.get(Employee, env["leaver"].id, populate_existing=True)).is_active
    assert (await client.post(url, headers=headers_for(env["officer"], MANAGE, UPDATE_EMP, UPDATE_USER))).status_code == 200


async def test_execute_is_idempotent_and_closes_an_account_left_open(client, db_session, env):
    leaver = await db_session.get(Employee, env["leaver"].id)
    leaver.status = "DESLIGADO"
    leaver.soft_delete()  # caso anterior ao ADR-028: cadastro desligado, conta aberta
    await db_session.commit()
    process = await _open(client, env)
    assert process["pending"]["account_open"] and not process["pending"]["employee_active"]
    url = f"{URL}/{process['id']}/execute"
    assert (await client.post(url, headers=env["h"])).json()["pending"]["account_open"] is False
    assert (await client.post(url, headers=env["h"])).status_code == 200
    logs = (await db_session.execute(select(AuditLog).where(AuditLog.event_type == "offboarding.executed"))).scalars().all()
    assert len(logs) == 1


async def test_history_names_the_task_but_the_audit_trail_reveals_no_one(client, db_session, env):
    process = await _open(client, env, planned_date="2027-01-15")
    url, h = f"{URL}/{process['id']}", env["h"]
    task = process["tasks"][1]
    await client.patch(f"{url}/tasks/{task['id']}", json={"status": "DONE", "note": "VPN da Ana removida"}, headers=h)
    await client.post(f"{url}/cancel", json={"reason": "motivo sigiloso"}, headers=h)

    history = (await client.get(f"{url}/history", headers=h)).json()
    assert {e["event_type"] for e in history} == {
        "offboarding.opened", "offboarding.task_status", "offboarding.task_updated", "offboarding.canceled"
    }
    status = next(e for e in history if e["event_type"] == "offboarding.task_status")
    assert status["task"] == task["title"] and status["status"] == "DONE" and status["author"]

    logs = (await db_session.execute(select(AuditLog).where(AuditLog.entity_type == "offboarding"))).scalars().all()
    assert {log.category for log in logs} == {"security"}
    trail = json.dumps([log.data for log in logs], ensure_ascii=False)
    for secret in ("Ana", "sigiloso", task["title"], str(env["leaver"].id), env["leaver"].name, "2027-01-15"):
        assert secret not in trail


async def test_list_shows_open_first_by_planned_date_and_filters(client, db_session, env):
    others = [await make_employee(db_session, env["org"]) for _ in range(3)]
    dates = {others[0].id: "2027-03-01", others[1].id: "2027-02-01", others[2].id: None}
    canceled = await _open(client, env)
    await client.post(f"{URL}/{canceled['id']}/cancel", json={"reason": "engano"}, headers=env["h"])
    for employee_id, planned in dates.items():
        body = {"employee_id": str(employee_id), "planned_date": planned}
        assert (await client.post(URL, json=body, headers=env["h"])).status_code == 201
    names = [p["employee"]["name"] for p in (await client.get(URL, headers=env["h"])).json()]
    assert names == [others[1].name, others[0].name, others[2].name, env["leaver"].name]
    only_open = await client.get(URL, params={"status": "OPEN", "limit": 2}, headers=env["h"])
    assert len(only_open.json()) == 2 and only_open.headers["X-Total-Count"] == "3"


async def test_deleting_the_employee_row_takes_the_process_along(db_session, env):
    """Zerar a base e limpar a demonstração apagam colaboradores: o processo não pode travar isso."""
    from sqlalchemy import delete, text

    process = OffboardingProcess(employee_id=env["leaver"].id, opened_by_id=env["admin"].id)
    db_session.add(process)
    await db_session.commit()
    sqlite = db_session.get_bind().dialect.name == "sqlite"
    if sqlite:
        await db_session.execute(text("PRAGMA foreign_keys=ON"))
    try:
        await db_session.execute(delete(UserAccount).where(UserAccount.employee_id == env["leaver"].id))
        await db_session.execute(delete(Employee).where(Employee.id == env["leaver"].id))
        assert (await db_session.execute(select(OffboardingProcess.id))).all() == []
    finally:
        await db_session.rollback()
        if sqlite:
            await db_session.execute(text("PRAGMA foreign_keys=OFF"))
