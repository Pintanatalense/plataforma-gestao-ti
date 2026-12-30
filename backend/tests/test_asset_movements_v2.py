"""Transferência direta, condição na devolução, lotes e coerência entre situação e responsável (ADR-029)."""

import uuid

import pytest
from sqlalchemy import func, select

from app.assets.models import Asset
from app.database import get_db
from app.main import app
from app.movements.models import AssetMovement
from app.organization.models import Employee
from tests.factories import headers_for, make_asset, make_asset_category, make_employee, make_org, make_user

URL = "/api/v1/movements"


@pytest.fixture
async def env(db_session):
    org = await make_org(db_session)
    people = [await make_employee(db_session, org) for _ in range(3)]
    category = await make_asset_category(db_session)
    assets = [await make_asset(db_session, org, category) for _ in range(3)]
    user = await make_user(db_session, employee=await make_employee(db_session, org))
    await db_session.commit()
    return {"org": org, "people": people, "assets": assets, "user": user,
            "h": headers_for(user, "assets.movements.write", "assets.read", "organization.employees.read")}


async def _post(client, env, path, body, status=200):
    response = await client.post(f"{URL}/{path}", json=body, headers=env["h"])
    assert response.status_code == status, response.text
    return response.json()


async def _deliver(client, env, asset, person):
    return await _post(client, env, f"{asset.id}/deliver", {"employee_id": str(person.id)})


async def _state(db, asset):
    row = await db.get(Asset, asset.id, populate_existing=True)
    return row.status, row.employee_id


async def _count(db):
    return await db.scalar(select(func.count()).select_from(AssetMovement))


# --- Transferência --------------------------------------------------------------------------------------------

async def test_transfer_moves_an_asset_in_use_directly_to_someone_else(client, db_session, env):
    ana, bia, _ = env["people"]
    laptop = env["assets"][0]
    await _deliver(client, env, laptop, ana)
    moved = await _post(client, env, f"{laptop.id}/transfer", {"employee_id": str(bia.id), "notes": "troca de função"})
    assert (moved["movement_type"], moved["from_employee_id"], moved["to_employee_id"]) == ("TRANSFER", str(ana.id), str(bia.id))
    assert await _state(db_session, laptop) == ("IN_USE", bia.id)

    # a posse aparece encerrada para uma e aberta para a outra
    async def assets_of(person):
        return (await client.get(f"/api/v1/organization/employees/{person.id}/assets", headers=env["h"])).json()

    assert (await assets_of(ana))["returned"][0]["ended_by"] == "TRANSFER"
    assert (await assets_of(bia))["current"][0]["tag"] == laptop.tag


async def test_transfer_refusals(client, db_session, env):
    ana, bia, caio = env["people"]
    in_use, stock, reserved = env["assets"]
    await _deliver(client, env, in_use, ana)
    await _post(client, env, f"{reserved.id}/reserve", {"employee_id": str(ana.id)})
    body = {"employee_id": str(bia.id)}
    await _post(client, env, f"{in_use.id}/transfer", {"employee_id": str(ana.id)}, 409)  # já está com ela
    await _post(client, env, f"{stock.id}/transfer", body, 400)
    await _post(client, env, f"{reserved.id}/transfer", body, 400)
    await _post(client, env, f"{uuid.uuid4()}/transfer", body, 404)
    gone = await db_session.get(Employee, caio.id)
    gone.status = "DESLIGADO"
    gone.soft_delete()
    await db_session.commit()
    await _post(client, env, f"{in_use.id}/transfer", {"employee_id": str(caio.id)}, 400)
    assert await _state(db_session, in_use) == ("IN_USE", ana.id)


async def test_generic_movement_cannot_leave_stock_with_a_holder(client, db_session, env):
    ana = env["people"][0]
    asset = env["assets"][0]
    base = {"asset_id": str(asset.id), "to_employee_id": str(ana.id)}
    await _post(client, env, "", {**base, "movement_type": "TRANSFER"}, 400)
    await _post(client, env, "", {**base, "movement_type": "ASSIGNMENT", "status_to": "IN_STOCK"}, 422)
    assert await _state(db_session, asset) == ("IN_STOCK", None)


async def test_reserved_asset_is_not_delivered_to_another_person(client, db_session, env):
    ana, bia, _ = env["people"]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    await _post(client, env, f"{asset.id}/deliver", {"employee_id": str(bia.id)}, 409)
    await _deliver(client, env, asset, ana)
    # reserva sem destinatário definido (só do chamado) pode ser entregue a qualquer pessoa
    other = env["assets"][1]
    await _post(client, env, f"{other.id}/reserve", {})
    await _deliver(client, env, other, bia)


@pytest.mark.parametrize("body", [
    {"movement_type": "MAINTENANCE"},
    {"movement_type": "MAINTENANCE", "status_to": "IN_USE"},
    {"movement_type": "ASSIGNMENT"},
    {"movement_type": "TRANSFER", "status_to": "IN_USE"},
])
async def test_no_generic_movement_hands_a_reserved_asset_to_another_person(client, db_session, env, body):
    ana, bia, _ = env["people"]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    before = await _count(db_session)
    response = await client.post(
        f"{URL}/", json={"asset_id": str(asset.id), "to_employee_id": str(bia.id), **body}, headers=env["h"]
    )
    assert response.status_code in (400, 409), response.text
    assert await _state(db_session, asset) == ("RESERVED", ana.id) and await _count(db_session) == before


async def test_editing_the_asset_does_not_bypass_the_reservation(client, db_session, env):
    ana, bia, _ = env["people"]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    h = headers_for(env["user"], "assets.write", "assets.read", "assets.movements.write")

    base = {"name": asset.name, "tag": asset.tag, "category_id": str(asset.category_id), "unit_id": str(asset.unit_id)}

    async def edit(body):
        return (await client.put(f"/api/v1/assets/{asset.id}", json={**base, **body}, headers=h)).status_code

    assert await edit({"employee_id": str(bia.id), "status": "IN_USE"}) == 409
    assert await edit({"employee_id": str(bia.id)}) == 409  # trocar o destinatário também exige cancelar
    assert await edit({"employee_id": None}) == 409  # sem destinatário, qualquer pessoa poderia receber
    assert await _state(db_session, asset) == ("RESERVED", ana.id)
    assert await edit({"name": "Notebook conferido"}) == 200
    assert await edit({"employee_id": None, "status": "IN_STOCK"}) == 200  # equivale a cancelar a reserva
    assert await _state(db_session, asset) == ("IN_STOCK", None)


async def test_transport_to_another_unit_keeps_the_recipient(client, db_session, env):
    """Levar o equipamento reservado a outra unidade não entrega nem muda o destinatário (o transportador vai na observação)."""
    ana, bia, _ = env["people"]
    asset = env["assets"][0]
    site = await make_org(db_session)
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    body = {"asset_id": str(asset.id), "movement_type": "TRANSFER", "to_unit_id": str(site.unit.id), "notes": "levado por Caio"}
    moved = await _post(client, env, "", body)
    assert (moved["to_unit_id"], moved["to_employee_id"]) == (str(site.unit.id), str(ana.id))
    assert await _state(db_session, asset) == ("RESERVED", ana.id)
    await _post(client, env, f"{asset.id}/deliver", {"employee_id": str(bia.id)}, 409)
    await _deliver(client, env, asset, ana)

    # mudou o destinatário de outro equipamento: cancela a reserva e registra a nova, tudo no histórico
    other = env["assets"][1]
    await _post(client, env, f"{other.id}/reserve", {"employee_id": str(ana.id)})
    await _post(client, env, f"{other.id}/cancel-reservation", {})
    await _post(client, env, f"{other.id}/reserve", {"employee_id": str(bia.id)})
    await _deliver(client, env, other, bia)
    history = (await client.get(f"{URL}/asset/{other.id}", headers=env["h"])).json()
    kinds = [m["movement_type"] for m in history]
    assert sorted(kinds) == ["ASSIGNMENT", "RESERVATION", "RESERVATION", "RESERVATION_CANCEL"]


# --- Reserva termina por cancelamento ou entrega (issue #118) ---------------------------------------------------

def _edit_body(asset, **changes):
    return {"name": asset.name, "tag": asset.tag, "category_id": str(asset.category_id), "unit_id": str(asset.unit_id), **changes}


async def _edit(client, env, asset, **changes):
    h = headers_for(env["user"], "assets.write", "assets.read", "assets.movements.write")
    return await client.put(f"/api/v1/assets/{asset.id}", json=_edit_body(asset, **changes), headers=h)


async def _kinds(client, env, asset):
    history = (await client.get(f"{URL}/asset/{asset.id}", headers=env["h"])).json()
    return sorted(m["movement_type"] for m in history)


async def _record(client, env, person):
    record = (await client.get(f"/api/v1/organization/employees/{person.id}/assets", headers=env["h"])).json()
    return {part: [a["tag"] for a in record[part]] for part in ("current", "reserved", "returned")}


@pytest.mark.parametrize("for_someone", [True, False], ids=["com-destinatario", "sem-destinatario"])
@pytest.mark.parametrize("body", [
    {"movement_type": "MAINTENANCE"},
    {"movement_type": "MAINTENANCE", "status_to": "IN_USE"},
    {"movement_type": "MAINTENANCE", "status_to": "RESERVED"},
    {"movement_type": "TRANSFER", "status_to": "MAINTENANCE"},
    {"movement_type": "RETURN"},
    {"movement_type": "RETURN", "status_to": "IN_STOCK"},
    {"movement_type": "DECOMMISSION"},
    {"movement_type": "INITIAL_STOCK"},
], ids=lambda b: "-".join(b.values()))
async def test_reserved_asset_needs_cancellation_before_anything_but_delivery(client, db_session, env, body, for_someone):
    ana = env["people"][0]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)} if for_someone else {})
    refused = await _post(client, env, "", {"asset_id": str(asset.id), **body}, 409)
    assert "Cancele a reserva" in str(refused)
    assert await _state(db_session, asset) == ("RESERVED", ana.id if for_someone else None)
    assert await _kinds(client, env, asset) == ["RESERVATION"]
    if for_someone:
        assert await _record(client, env, ana) == {"current": [], "reserved": [asset.tag], "returned": []}


async def test_maintenance_does_not_open_a_way_around_the_reservation(client, db_session, env):
    """Reserva para Ana, manutenção sem trocar a pessoa, manutenção com Bia: terminava com Bia, sem cancelar nem entregar."""
    ana, bia, _ = env["people"]
    asset = env["assets"][0]
    maintenance = {"asset_id": str(asset.id), "movement_type": "MAINTENANCE"}
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    await _post(client, env, "", maintenance, 409)
    await _post(client, env, "", {**maintenance, "to_employee_id": str(bia.id)}, 409)
    assert (await _edit(client, env, asset, status="MAINTENANCE", employee_id=str(bia.id))).status_code == 409
    assert await _state(db_session, asset) == ("RESERVED", ana.id)

    # o caminho certo: cancelar, mandar para manutenção, liberar e só então dar nova destinação
    await _post(client, env, f"{asset.id}/cancel-reservation", {})
    await _post(client, env, "", maintenance)
    assert await _state(db_session, asset) == ("MAINTENANCE", None)
    await _post(client, env, f"{asset.id}/inspect", {"approved": True})
    await _deliver(client, env, asset, bia)
    assert await _kinds(client, env, asset) == [
        "ASSIGNMENT", "INSPECTION_RELEASE", "MAINTENANCE", "RESERVATION", "RESERVATION_CANCEL"
    ]
    assert await _record(client, env, ana) == {"current": [], "reserved": [], "returned": []}
    assert await _record(client, env, bia) == {"current": [asset.tag], "reserved": [], "returned": []}


@pytest.mark.parametrize("changes", [
    {"status": "MAINTENANCE"},
    {"status": "MAINTENANCE", "employee_id": None},
    {"status": "PENDING_INSPECTION", "employee_id": None},
    {"status": "DECOMMISSIONED", "employee_id": None},
    {"status": "IN_USE", "employee_id": None},
], ids=lambda c: "-".join(map(str, c.values())))
async def test_editing_cannot_end_the_reservation_silently(client, db_session, env, changes):
    ana = env["people"][0]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    assert (await _edit(client, env, asset, **changes)).status_code == 409
    assert await _state(db_session, asset) == ("RESERVED", ana.id)
    assert await _kinds(client, env, asset) == ["RESERVATION"]
    assert await _record(client, env, ana) == {"current": [], "reserved": [asset.tag], "returned": []}


@pytest.mark.parametrize("for_someone", [True, False], ids=["com-destinatario", "sem-destinatario"])
@pytest.mark.parametrize("by_edit", [True, False], ids=["edicao", "botao"])
async def test_cancellation_is_recorded_as_such_and_never_as_a_return(client, db_session, env, by_edit, for_someone):
    ana = env["people"][0]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)} if for_someone else {})
    if by_edit:
        assert (await _edit(client, env, asset, status="IN_STOCK", employee_id=None)).status_code == 200
    else:
        await _post(client, env, f"{asset.id}/cancel-reservation", {})
    assert await _state(db_session, asset) == ("IN_STOCK", None)
    assert await _kinds(client, env, asset) == ["RESERVATION", "RESERVATION_CANCEL"]
    assert await _record(client, env, ana) == {"current": [], "reserved": [], "returned": []}


@pytest.mark.parametrize("for_someone", [True, False], ids=["com-destinatario", "sem-destinatario"])
@pytest.mark.parametrize("path", ["rota", "generica", "edicao"])
async def test_delivery_of_a_reserved_asset_is_recorded_as_delivery(client, db_session, env, path, for_someone):
    ana = env["people"][0]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)} if for_someone else {})
    assert await _record(client, env, ana) == {"current": [], "reserved": [asset.tag] if for_someone else [], "returned": []}
    if path == "rota":
        await _deliver(client, env, asset, ana)
    elif path == "generica":
        await _post(client, env, "", {"asset_id": str(asset.id), "movement_type": "ASSIGNMENT", "to_employee_id": str(ana.id)})
    else:
        assert (await _edit(client, env, asset, status="IN_USE", employee_id=str(ana.id))).status_code == 200
    assert await _state(db_session, asset) == ("IN_USE", ana.id)
    assert await _kinds(client, env, asset) == ["ASSIGNMENT", "RESERVATION"]

    # a posse começa na entrega, não na reserva, e termina na devolução
    await _post(client, env, f"{asset.id}/return", {})
    record = (await client.get(f"/api/v1/organization/employees/{ana.id}/assets", headers=env["h"])).json()
    history = (await client.get(f"{URL}/asset/{asset.id}", headers=env["h"])).json()
    delivery = next(m for m in history if m["movement_type"] == "ASSIGNMENT")
    assert [(a["tag"], a["received_at"], a["ended_by"]) for a in record["returned"]] == [(asset.tag, delivery["created_at"], "RETURN")]


@pytest.mark.parametrize("by_edit", [True, False], ids=["edicao", "movimentacao"])
async def test_transport_is_not_recorded_as_delivery_nor_as_a_new_reservation(client, db_session, env, by_edit):
    ana = env["people"][0]
    asset = env["assets"][0]
    site = await make_org(db_session)
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    if by_edit:
        assert (await _edit(client, env, asset, unit_id=str(site.unit.id))).status_code == 200
    else:
        await _post(client, env, "", {"asset_id": str(asset.id), "movement_type": "TRANSFER", "to_unit_id": str(site.unit.id)})
    assert await _state(db_session, asset) == ("RESERVED", ana.id)
    assert await _kinds(client, env, asset) == ["RESERVATION", "TRANSFER"]
    assert await _record(client, env, ana) == {"current": [], "reserved": [asset.tag], "returned": []}


async def test_editing_can_name_the_recipient_of_an_open_reservation(client, db_session, env):
    ana, bia, _ = env["people"]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {})
    assert (await _edit(client, env, asset, employee_id=str(ana.id))).status_code == 200
    assert await _state(db_session, asset) == ("RESERVED", ana.id)
    assert await _kinds(client, env, asset) == ["RESERVATION", "RESERVATION"]
    assert (await _edit(client, env, asset, employee_id=str(bia.id))).status_code == 409


@pytest.mark.parametrize("body", [
    {"movement_type": "TRANSFER", "status_to": "IN_USE"},  # transporte não efetiva a entrega
    {"movement_type": "ASSIGNMENT", "status_to": "RESERVED"},  # entrega que continuaria reservada
], ids=["transferencia-em-uso", "entrega-reservada"])
async def test_transport_and_delivery_are_not_interchangeable(client, db_session, env, body):
    ana = env["people"][0]
    asset = env["assets"][0]
    site = await make_org(db_session)
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    await _post(client, env, "", {
        "asset_id": str(asset.id), "to_unit_id": str(site.unit.id), "to_employee_id": str(ana.id), **body
    }, 409)
    assert await _state(db_session, asset) == ("RESERVED", ana.id)
    assert await _kinds(client, env, asset) == ["RESERVATION"]
    assert await _record(client, env, ana) == {"current": [], "reserved": [asset.tag], "returned": []}


@pytest.mark.parametrize("by_edit", [True, False], ids=["edicao", "movimentacao"])
async def test_write_off_works_after_cancelling_the_reservation(client, db_session, env, by_edit):
    ana = env["people"][0]
    asset = env["assets"][0]
    await _post(client, env, f"{asset.id}/reserve", {"employee_id": str(ana.id)})
    await _post(client, env, "", {"asset_id": str(asset.id), "movement_type": "DECOMMISSION"}, 409)
    await _post(client, env, f"{asset.id}/cancel-reservation", {})
    if by_edit:
        assert (await _edit(client, env, asset, status="DECOMMISSIONED")).status_code == 200
    else:
        await _post(client, env, "", {"asset_id": str(asset.id), "movement_type": "DECOMMISSION"})
    assert await _state(db_session, asset) == ("DECOMMISSIONED", None)
    assert await _kinds(client, env, asset) == ["DECOMMISSION", "RESERVATION", "RESERVATION_CANCEL"]
    assert await _record(client, env, ana) == {"current": [], "reserved": [], "returned": []}


async def test_editing_keeps_working_for_assets_that_are_not_reserved(client, db_session, env):
    ana = env["people"][0]
    in_use, stock, _ = env["assets"]
    await _deliver(client, env, in_use, ana)
    assert (await _edit(client, env, in_use, status="MAINTENANCE")).status_code == 200
    assert await _state(db_session, in_use) == ("MAINTENANCE", ana.id)  # em manutenção, a posse continua
    assert (await _edit(client, env, in_use, status="IN_STOCK", employee_id=None)).status_code == 200
    assert await _kinds(client, env, in_use) == ["ASSIGNMENT", "MAINTENANCE", "RETURN"]
    assert (await _edit(client, env, stock, status="MAINTENANCE")).status_code == 200
    assert await _state(db_session, stock) == ("MAINTENANCE", None)


# --- Condição na devolução ------------------------------------------------------------------------------------

async def test_return_records_the_condition_and_history_shows_names(client, db_session, env):
    ana = env["people"][0]
    asset = env["assets"][0]
    await _deliver(client, env, asset, ana)
    await _post(client, env, f"{asset.id}/return", {"condition": "DAMAGED"}, 422)
    await _post(client, env, f"{asset.id}/return", {"condition": "DAMAGED", "notes": "  "}, 422)
    back = await _post(client, env, f"{asset.id}/return", {"condition": "DAMAGED", "notes": "tela trincada"})
    assert back["condition"] == "DAMAGED"
    assert await _state(db_session, asset) == ("PENDING_INSPECTION", None)

    history = (await client.get(f"{URL}/asset/{asset.id}", headers=env["h"])).json()
    returned = next(m for m in history if m["movement_type"] == "RETURN")
    assert returned["from_employee_name"] == ana.name and returned["to_employee_name"] is None and returned["author_name"]
    record = (await client.get(f"/api/v1/organization/employees/{ana.id}/assets", headers=env["h"])).json()
    assert record["returned"][0]["condition"] == "DAMAGED"


async def test_condition_is_optional_and_only_for_returns(client, env):
    ana = env["people"][0]
    asset = env["assets"][0]
    body = {"asset_id": str(asset.id), "movement_type": "ASSIGNMENT", "to_employee_id": str(ana.id)}
    await _post(client, env, "", {**body, "condition": "GOOD"}, 422)
    await _deliver(client, env, asset, ana)
    assert (await _post(client, env, f"{asset.id}/return", {}))["condition"] is None  # quem já usava a API não quebra


# --- Lotes ----------------------------------------------------------------------------------------------------

async def test_batch_delivery_and_return(client, db_session, env):
    ana = env["people"][0]
    ids = [str(a.id) for a in env["assets"]]
    delivered = await _post(client, env, "deliveries", {"employee_id": str(ana.id), "asset_ids": ids, "notes": "admissão"})
    assert {m["asset_id"] for m in delivered} == set(ids) and {m["notes"] for m in delivered} == {"admissão"}
    items = [{"asset_id": ids[0], "condition": "GOOD"}, {"asset_id": ids[1], "condition": "INCOMPLETE", "notes": "sem fonte"}]
    returned = await _post(client, env, "returns", {"employee_id": str(ana.id), "items": items})
    assert {m["asset_id"]: m["condition"] for m in returned} == {ids[0]: "GOOD", ids[1]: "INCOMPLETE"}
    assert await _state(db_session, env["assets"][2]) == ("IN_USE", ana.id)


@pytest.fixture
def real_transactions(client, db_session):
    """O cliente de teste não desfaz nada em erro; aqui a sessão se comporta como o ``get_db`` de produção."""

    async def _get_db():
        try:
            yield db_session
            await db_session.commit()
        except Exception:
            await db_session.rollback()
            raise

    app.dependency_overrides[get_db] = _get_db


async def test_batch_is_all_or_nothing_and_names_the_asset(client, db_session, env, real_transactions):
    ana, bia = (str(p.id) for p in env["people"][:2])
    ids = [str(a.id) for a in env["assets"]]
    # o último na ordem de processamento é o que falha: os anteriores já tinham sido gravados na transação
    first, second, blocked = sorted(ids)
    tag = next(a.tag for a in env["assets"] if str(a.id) == blocked)

    async def holder(asset_id):
        row = await db_session.get(Asset, uuid.UUID(asset_id), populate_existing=True)
        return row.employee_id and str(row.employee_id)

    await _post(client, env, f"{blocked}/deliver", {"employee_id": bia})
    refused = await _post(client, env, "deliveries", {"employee_id": ana, "asset_ids": ids}, 409)
    assert tag in refused["error"]["message"]
    assert [await holder(i) for i in (first, second, blocked)] == [None, None, bia]
    assert await _count(db_session) == 1

    await _post(client, env, "deliveries", {"employee_id": ana, "asset_ids": [first, second]})
    refused = await _post(client, env, "returns", {"employee_id": ana, "items": [{"asset_id": i} for i in ids]}, 409)
    assert tag in refused["error"]["message"]
    assert [await holder(i) for i in (first, second, blocked)] == [ana, ana, bia]
    assert await _count(db_session) == 3


async def test_batch_limits_and_permission(client, env):
    ana, asset = env["people"][0], env["assets"][0]
    one = str(asset.id)
    for ids in ([], [one, one], [str(uuid.uuid4()) for _ in range(51)]):
        await _post(client, env, "deliveries", {"employee_id": str(ana.id), "asset_ids": ids}, 422)
        items = [{"asset_id": i} for i in ids]
        await _post(client, env, "returns", {"employee_id": str(ana.id), "items": items}, 422)
    reader = headers_for(env["user"], "assets.read")
    for path in ("deliveries", "returns", f"{one}/transfer"):
        assert (await client.post(f"{URL}/{path}", json={}, headers=reader)).status_code == 403
