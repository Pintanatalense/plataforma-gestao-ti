"""Central do Colaborador: cadastro ampliado, busca, ficha e permissões (ADR-028, Entrega 2)."""

import uuid

import pytest
from sqlalchemy import select

from app.movements.models import AssetMovement
from app.audit.models import AuditLog
from app.identity.models import UserAccount
from app.service_desk.models import Ticket
from tests.factories import (
    headers_for,
    make_asset,
    make_asset_category,
    make_employee,
    make_org,
    make_sector,
    make_user,
)

EMP = "/api/v1/organization/employees"
MOV = "/api/v1/movements"
READ, UPDATE = "organization.employees.read", "organization.employees.update"


@pytest.fixture
async def env(db_session):
    org = await make_org(db_session)
    employee = await make_employee(db_session, org)
    admin = await make_user(db_session, is_admin=True)
    viewer = await make_user(db_session, employee=await make_employee(db_session, org))
    return {"org": org, "employee": employee, "admin": admin, "viewer": viewer, "h": headers_for(admin),
            "url": f"{EMP}/{employee.id}"}


async def _names(client, headers, **params):
    response = await client.get(EMP, params=params, headers=headers)
    assert response.status_code == 200, response.text
    return [row["name"] for row in response.json()]


async def _ticket(db, org, requester, creator, *, sector=None, title="Chamado", parent=None):
    ticket = Ticket(
        title=title, description="x", requester_id=requester.id, origin_unit_id=org.unit.id,
        origin_sector_id=org.sector.id, responsible_sector_id=(sector or org.sector).id, created_by_user_id=creator.id,
        parent_ticket_id=parent.id if parent else None,
    )
    db.add(ticket)
    await db.commit()
    return ticket


# --- Cadastro ampliado ----------------------------------------------------------------------------------------

EXTRA = {
    "corporate_email": "Ana.Lima@Empresa.com.br", "extension": "2041", "work_location": "3º andar",
    "employment_type": "ESTAGIO", "admission_date": "2026-01-10", "expected_end_date": "2026-12-31",
}


async def test_create_and_read_the_extended_fields(client, env):
    body = {"sector_id": str(env["org"].sector.id), "name": "Ana Lima", "registration": "A-1", **EXTRA}
    created = await client.post(EMP, json=body, headers=env["h"])
    assert created.status_code == 201, created.text
    expected = {**EXTRA, "corporate_email": "ana.lima@empresa.com.br"}
    assert {k: created.json()[k] for k in EXTRA} == expected


async def test_blank_or_null_clears_and_absent_keeps(client, env):
    await client.patch(env["url"], json=EXTRA, headers=env["h"])
    body = (await client.patch(env["url"], json={"extension": "", "work_location": None}, headers=env["h"])).json()
    assert body["extension"] is None and body["work_location"] is None
    assert body["employment_type"] == "ESTAGIO" and body["admission_date"] == "2026-01-10"


@pytest.mark.parametrize("bad", [
    {"corporate_email": "sem-arroba"}, {"corporate_email": "a b@x.com"}, {"employment_type": "CHEFE"},
    {"admission_date": "2026-05-02", "expected_end_date": "2026-05-01"}, {"extension": "9" * 21},
])
async def test_invalid_extended_fields_are_refused(client, env, bad):
    assert (await client.patch(env["url"], json=bad, headers=env["h"])).status_code == 422


async def test_corporate_email_and_login_are_independent(client, db_session, env):
    user = await make_user(db_session, employee=env["employee"])
    login = user.email
    await client.patch(env["url"], json={"corporate_email": "pessoa@empresa.com"}, headers=env["h"])
    stored = await db_session.scalar(select(UserAccount.email).where(UserAccount.id == user.id))
    assert stored == login
    changed = await client.patch(f"/api/v1/identity/users/{user.id}", json={"email": "novo@login.com"}, headers=env["h"])
    assert changed.status_code == 200
    assert (await client.get(env["url"], headers=env["h"])).json()["corporate_email"] == "pessoa@empresa.com"


async def test_manager_can_be_set_removed_and_never_forms_a_cycle(client, db_session, env):
    boss = await make_employee(db_session, env["org"])
    top = await make_employee(db_session, env["org"])

    async def set_manager(who, manager):
        return await client.patch(f"{EMP}/{who.id}", json={"manager_id": str(manager.id) if manager else None}, headers=env["h"])

    assert (await set_manager(env["employee"], boss)).json()["manager_id"] == str(boss.id)
    assert (await set_manager(boss, top)).status_code == 200
    assert (await set_manager(top, env["employee"])).status_code == 400
    assert (await set_manager(top, top)).status_code == 400
    # sem o campo no pedido, o gestor fica
    assert (await client.patch(env["url"], json={"phone": "1"}, headers=env["h"])).json()["manager_id"] == str(boss.id)
    assert (await set_manager(env["employee"], None)).json()["manager_id"] is None


async def test_update_is_audited_with_field_names_only(client, db_session, env):
    await client.patch(env["url"], json={"corporate_email": "segredo@empresa.com", "phone": "119"}, headers=env["h"])
    await client.patch(env["url"], json={"phone": "119"}, headers=env["h"])  # nada mudou: não audita
    logs = (await db_session.execute(select(AuditLog).where(AuditLog.event_type == "employee.updated"))).scalars().all()
    assert [log.data for log in logs] == [{"changed": ["corporate_email", "phone"]}]
    assert logs[0].entity_id == env["employee"].id and logs[0].user_id == env["admin"].id


# --- Busca e filtros ------------------------------------------------------------------------------------------

async def test_search_and_filters(client, db_session, env):
    org, other = env["org"], await make_org(db_session)
    sector = await make_sector(db_session, org.unit)
    ana, bia = await make_employee(db_session, org), await make_employee(db_session, other)
    ana.name, ana.position, ana.sector_id, ana.corporate_email = "Ana Souza", "Analista 100%", sector.id, "ana@x.com"
    bia.name, bia.status, bia.manager_id = "Bia Souza", "AFASTADO", ana.id
    await db_session.commit()
    h = env["h"]

    assert await _names(client, h, q="souza") == ["Ana Souza", "Bia Souza"]
    assert await _names(client, h, q="  analista   ANA ") == ["Ana Souza"]
    assert await _names(client, h, q=ana.registration_number) == ["Ana Souza"]
    assert await _names(client, h, q="ana@x") == ["Ana Souza"]
    assert await _names(client, h, q="100%") == ["Ana Souza"]
    assert await _names(client, h, q="_ouza") == []  # curinga digitado é texto comum
    assert await _names(client, h, unit_id=str(other.unit.id)) == ["Bia Souza"]
    assert await _names(client, h, sector_id=str(sector.id)) == ["Ana Souza"]
    assert await _names(client, h, manager_id=str(ana.id)) == ["Bia Souza"]
    assert await _names(client, h, status="AFASTADO") == ["Bia Souza"]
    assert (await client.get(EMP, params={"status": "OUTRA"}, headers=h)).status_code == 422


async def test_status_filter_treats_old_inactive_rows_as_offboarded(client, db_session, env):
    old = await make_employee(db_session, env["org"])
    old.is_active = False  # cadastro anterior ao ADR-028: situação ficou ATIVO
    await db_session.commit()
    assert await _names(client, env["h"], status="DESLIGADO") == [old.name]
    assert old.name not in await _names(client, env["h"], status="ATIVO")


async def test_pagination_reports_the_total_and_no_limit_returns_everything(client, db_session, env):
    for _ in range(3):
        await make_employee(db_session, env["org"])
    page = await client.get(EMP, params={"limit": 2, "offset": 2}, headers=env["h"])
    assert len(page.json()) == 2 and page.headers["X-Total-Count"] == "5"
    everything = await client.get(EMP, headers=env["h"])
    assert len(everything.json()) == 5 and everything.headers["X-Total-Count"] == "5"


async def test_search_by_asset_or_login_only_for_who_can_see_them(client, db_session, env):
    asset = await make_asset(db_session, env["org"], await make_asset_category(db_session), status="IN_USE", employee=env["employee"])
    asset.serial_number = "SN-ABC"
    await db_session.commit()
    user = await make_user(db_session, employee=env["employee"])
    name = env["employee"].name
    only_people = headers_for(env["viewer"], READ)
    assert await _names(client, headers_for(env["viewer"], READ, "assets.read"), q=asset.tag) == [name]
    assert await _names(client, headers_for(env["viewer"], READ, "assets.read"), q="sn-abc") == [name]
    assert await _names(client, headers_for(env["viewer"], READ, "identity.users.read"), q=user.email) == [name]
    assert await _names(client, only_people, q=asset.tag) == []
    assert await _names(client, only_people, q=user.email) == []


# --- Ficha ----------------------------------------------------------------------------------------------------

async def test_record_shows_each_section_according_to_permission(client, db_session, env):
    boss = await make_employee(db_session, env["org"])
    env["employee"].manager_id = boss.id
    await db_session.commit()
    user = await make_user(db_session, employee=env["employee"])
    category = await make_asset_category(db_session)
    await make_asset(db_session, env["org"], category, status="IN_USE", employee=env["employee"])
    await make_asset(db_session, env["org"], category, status="RESERVED", employee=env["employee"])

    full = (await client.get(f"{env['url']}/record", headers=env["h"])).json()
    assert full["manager"]["name"] == boss.name
    assert full["account"] == {"id": str(user.id), "email": user.email, "is_active": True}
    assert (full["assets_in_custody"], full["assets_reserved"]) == (1, 1)
    assert (await client.get(f"{EMP}/{boss.id}/record", headers=env["h"])).json()["subordinates_count"] == 1

    limited = (await client.get(f"{env['url']}/record", headers=headers_for(env["viewer"], READ))).json()
    assert limited["sections"] == {"account": False, "assets": False}
    assert limited["account"] is None and limited["assets_in_custody"] is None


@pytest.mark.parametrize("part, permissions, expected", [
    ("record", (), 403), ("record", ("assets.read",), 403), ("record", (READ,), 200),
    ("tickets", (), 403), ("tickets", (READ,), 200),
    ("assets", (READ,), 403), ("assets", ("assets.read",), 403), ("assets", (READ, "assets.read"), 200),
    ("movements", (READ,), 403), ("movements", ("assets.read",), 403), ("movements", (READ, "assets.read"), 200),
])
async def test_direct_url_respects_permissions(client, env, part, permissions, expected):
    response = await client.get(f"{env['url']}/{part}", headers=headers_for(env["viewer"], *permissions))
    assert response.status_code == expected


@pytest.mark.parametrize("part", ["record", "assets", "movements", "tickets"])
async def test_unknown_employee_is_404(client, env, part):
    assert (await client.get(f"{EMP}/{uuid.uuid4()}/{part}", headers=env["h"])).status_code == 404


async def test_current_reserved_and_returned_assets(client, db_session, env):
    h, emp = env["h"], {"employee_id": str(env["employee"].id)}
    other = await make_employee(db_session, env["org"])
    category = await make_asset_category(db_session)
    kept, back, twice, reserved, cancelled, moved = [
        await make_asset(db_session, env["org"], category) for _ in range(6)
    ]

    async def do(asset, action, body=None):
        response = await client.post(f"{MOV}/{asset.id}/{action}", json=body or {}, headers=h)
        assert response.status_code == 200, response.text

    await do(kept, "reserve", emp)
    await do(kept, "deliver", emp)
    await do(back, "deliver", emp)
    await do(back, "return")
    for _ in range(2):  # recebeu, devolveu e recebeu de novo
        await do(twice, "deliver", emp)
        await do(twice, "return")
        await do(twice, "inspect", {"approved": True})
    await do(twice, "deliver", emp)
    await do(reserved, "reserve", emp)
    await do(cancelled, "reserve", emp)
    await do(cancelled, "cancel-reservation")
    await do(moved, "reserve", emp)
    # Histórico antigo: reservado para um e entregue a outro (hoje a entrega é recusada). Nunca esteve com o primeiro.
    db_session.add(AssetMovement(
        asset_id=moved.id, movement_type="ASSIGNMENT", from_employee_id=env["employee"].id, to_employee_id=other.id,
        status_from="RESERVED", status_to="IN_USE", author_id=env["admin"].id,
    ))
    moved.employee_id, moved.status = other.id, "IN_USE"
    await db_session.commit()

    body = (await client.get(f"{env['url']}/assets", headers=h)).json()
    assert {a["tag"] for a in body["current"]} == {kept.tag, twice.tag}
    assert all(a["received_at"] and a["returned_at"] is None for a in body["current"])
    assert [a["tag"] for a in body["reserved"]] == [reserved.tag]
    assert sorted(a["tag"] for a in body["returned"]) == sorted([back.tag, twice.tag, twice.tag])
    assert all(a["received_at"] <= a["returned_at"] and a["ended_by"] == "RETURN" for a in body["returned"])

    page = await client.get(f"{env['url']}/movements", params={"limit": 5}, headers=h)
    assert len(page.json()) == 5 and page.headers["X-Total-Count"] == "14"
    assert page.json()[0]["asset_tag"] == moved.tag and page.json()[0]["direction"] == "other"


async def test_asset_without_delivery_record_still_shows_up(client, db_session, env):
    """Posse anterior ao histórico: vale o ativo; a data fica em branco em vez de inventada."""
    asset = await make_asset(db_session, env["org"], await make_asset_category(db_session), status="IN_USE", employee=env["employee"])
    body = (await client.get(f"{env['url']}/assets", headers=env["h"])).json()
    assert [(a["tag"], a["received_at"]) for a in body["current"]] == [(asset.tag, None)]
    await client.post(f"{MOV}/{asset.id}/return", json={}, headers=env["h"])
    body = (await client.get(f"{env['url']}/assets", headers=env["h"])).json()
    assert body["current"] == [] and body["returned"][0]["received_at"] is None


async def test_tickets_only_show_what_the_viewer_could_already_open(client, db_session, env):
    """Compara com o próprio Service Desk: a ficha não pode revelar mais do que abrir o chamado revelaria."""
    org, employee, viewer = env["org"], env["employee"], env["viewer"]
    other_sector = await make_sector(db_session, org.unit)
    mine = await _ticket(db_session, org, employee, env["admin"], title="do setor")
    hidden = await _ticket(db_session, org, employee, env["admin"], sector=other_sector, title="outro setor")
    parent = await _ticket(db_session, org, employee, viewer, sector=other_sector, title="aberto por mim")
    child = await _ticket(db_session, org, employee, env["admin"], sector=other_sector, title="filho do meu", parent=parent)
    await _ticket(db_session, org, await make_employee(db_session, org), env["admin"], title="de outra pessoa")

    tech, plain = "service_desk.tickets.manage", READ
    everything = {mine.title, hidden.title, parent.title, child.title}
    for permissions, titles in [
        ((plain,), {parent.title, child.title}),
        ((plain, tech), {mine.title, parent.title, child.title}),
        ((plain, "service_desk.tickets.read_all"), everything),
    ]:
        headers = headers_for(viewer, *permissions)
        response = await client.get(f"{env['url']}/tickets", headers=headers)
        assert {t["title"] for t in response.json()} == titles
        assert response.headers["X-Total-Count"] == str(len(titles))
        for ticket in (mine, hidden, parent, child):
            detail = await client.get(f"/api/v1/tickets/{ticket.id}", headers=headers)
            assert (detail.status_code == 200) == (ticket.title in titles), ticket.title


async def test_equipment_tickets_only_for_who_sees_assets(client, db_session, env):
    requester = await make_employee(db_session, env["org"])
    ticket = await _ticket(db_session, env["org"], requester, env["admin"], title="troca de notebook")
    asset = await make_asset(db_session, env["org"], await make_asset_category(db_session))
    body = {"employee_id": str(env["employee"].id), "ticket_id": str(ticket.id)}
    assert (await client.post(f"{MOV}/{asset.id}/deliver", json=body, headers=env["h"])).status_code == 200
    seen = (await client.get(f"{env['url']}/tickets", headers=env["h"])).json()
    assert [(t["title"], t["relation"]) for t in seen] == [("troca de notebook", "equipment")]
    no_assets = headers_for(env["viewer"], READ, "service_desk.tickets.read_all")
    assert (await client.get(f"{env['url']}/tickets", headers=no_assets)).json() == []
