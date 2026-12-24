import asyncio
import base64
from contextlib import asynccontextmanager
from copy import deepcopy
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select

from framework.common.exception import ServiceException
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException, SessionProvider
from framework.starter_security.public import (
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
)
from framework.starter_web.public import RoutePolicy
from module_product.api.stock.dto.product_stock_resp_dto import ProductStockRespDTO
from module_product.api.stock.product_stock_api import ProductStockApi
from module_product.dal.mapper.product_spu_mapper import ProductSpuMapper
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_system.api.auth.workload_api import WorkloadApi

pytestmark = pytest.mark.asyncio(loop_scope="module")
ROOT = "/admin-api/product"
APP = "/app-api/product"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def result(response, code=0):
    body = response.json()
    assert response.status_code == 200
    assert body["code"] == code, body["code"]
    if code != 0:
        assert body["data"] is None
    return body["data"]


async def login(client, password, username):
    __tracebackhide__ = True
    data = result(
        await client.post(
            "/admin-api/system/auth/login", json={"username": username, "password": password}
        )
    )
    return {"Authorization": "Bearer " + data["accessToken"]}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def owner(product_app):
    app, password = product_app
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        client.headers.update(await login(client, password, "admin"))
        yield client


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def guest(product_app):
    async with AsyncClient(
        transport=ASGITransport(app=product_app[0]), base_url="http://testserver"
    ) as client:
        yield client


async def upload(client, usage="public-image"):
    return result(
        await client.post(
            "/admin-api/infra/file/business-upload",
            data={"usage": usage},
            files={"file": (uuid4().hex + ".png", PNG, "image/png")},
        )
    )


def category(name, parent="0"):
    return dict(parentId=parent, name=name, imageUrl=None, status=1, sort=0)


def brand(name):
    return dict(name=name, logoUrl=None, status=1, sort=0)


def sku(*specs, **fields):
    return (
        dict(
            id=None,
            specs=list(specs),
            priceFen=1,
            marketPriceFen=None,
            costPriceFen=None,
            stock=0,
            barcode=None,
            imageUrl=None,
        )
        | fields
    )


def pair(prop, index):
    return {"propertyId": prop["id"], "valueId": prop["values"][index]["id"]}


def prop(name, *values):
    return dict(name=name, values=[dict(id=None, name=n) for n in values])


async def create(owner, area, body, code=0):
    return result(await owner.post(f"{ROOT}/{area}/create", json=body), code)


async def update(owner, area, body, code=0):
    return result(await owner.put(f"{ROOT}/{area}/update", json=body), code)


async def delete(owner, area, identifier, version, code=0):
    return result(
        await owner.delete(f"{ROOT}/{area}/delete", params={"id": identifier, "version": version}),
        code,
    )


async def details(client, identifier, root=ROOT, code=0):
    return result(await client.get(root + "/spu/get", params={"id": identifier}), code)


async def page(client, root=ROOT, **filters):
    return result(await client.get(root + "/spu/page", params=filters))


async def switch(client, identifier, version, status, code=0):
    return result(
        await client.put(
            ROOT + "/spu/update-status", json=dict(id=identifier, version=version, status=status)
        ),
        code,
    )


async def new_property(owner, *names):
    name = uuid4().hex
    identifier = await create(owner, "property", prop(name, *names))
    rows = result(await owner.get(ROOT + "/property/page", params=dict(name=name)))
    assert rows["total"] == 1 and rows["items"][0]["id"] == identifier
    return rows["items"][0]


async def setup_product(owner):
    name = uuid4().hex
    parent = await create(owner, "category", category(name))
    child = await create(owner, "category", category(name, parent))
    body = dict(
        name=name,
        categoryId=child,
        fulfillmentType="EXPRESS",
        brandId=None,
        description=None,
        sort=0,
        imageUrls=[await upload(owner)],
        skus=[sku()],
    )
    return parent, body


def edit_body(detail):
    fields = {
        key: detail[key]
        for key in (
            "id",
            "name",
            "categoryId",
            "fulfillmentType",
            "brandId",
            "description",
            "sort",
            "version",
            "imageUrls",
            "skus",
        )
    }
    body = deepcopy(fields)
    for s in body["skus"]:
        del s["reservedStock"], s["availableStock"]
        for spec in s["specs"]:
            del spec["propertyName"], spec["valueName"]
    return body


async def test_publish_edit_and_hide(owner, guest):
    parent, body = await setup_product(owner)
    color = await new_property(owner, "黑", "白")
    size = await new_property(owner, "S", "M")
    body.update(
        brandId=await create(owner, "brand", brand("山色")),
        name="山色短袖",
        description="纯棉短袖",
        skus=[
            sku(
                pair(color, 0),
                pair(size, 0),
                priceFen=1299,
                marketPriceFen=1599,
                costPriceFen=700,
                stock=6,
                barcode="000123",
            ),
            sku(pair(size, 1), pair(color, 1), priceFen=1499, costPriceFen=0),
        ],
    )
    identifier = await create(owner, "spu", body)
    assert isinstance(identifier, str) and int(identifier) > 2**53
    item = await details(owner, identifier)
    assert (item["status"], item["version"], item["totalStock"], item["skuCount"]) == (0, 1, 6, 2)
    assert item["skus"][0]["barcode"] == "000123"
    await details(guest, identifier, APP, Errors.NOT_FOUND.code)
    assert await page(guest, APP, categoryId=parent) == {"items": [], "total": 0}
    await switch(owner, identifier, 1, 1)
    public = await details(guest, identifier, APP)
    assert set(public) == set(
        "id name categoryId categoryName brandId brandName minPriceFen maxPriceFen coverUrl imageUrls description inStock skus spuVersion fulfillmentType".split()
    )
    assert (public["spuVersion"], public["fulfillmentType"]) == (2, "EXPRESS")
    assert public["inStock"] and [s["inStock"] for s in public["skus"]] == [True, False]
    for s in public["skus"]:
        assert set(s) == set("id specs priceFen marketPriceFen imageUrl inStock".split())
        assert all(
            set(p) == {"propertyId", "valueId", "propertyName", "valueName"} for p in s["specs"]
        )
        assert [p["propertyId"] for p in s["specs"]] == [color["id"], size["id"]]
    assert (public["minPriceFen"], public["maxPriceFen"]) == (1299, 1499)
    for cid in (parent, body["categoryId"]):
        listing = await page(guest, APP, categoryId=cid)
        assert listing == {
            "total": 1,
            "items": [
                {
                    k: v
                    for k, v in public.items()
                    if k
                    not in ("skus", "imageUrls", "description", "spuVersion", "fulfillmentType")
                }
            ],
        }
    assert await details(owner, identifier, APP) == public
    await delete(owner, "spu", identifier, 2, Errors.STATE_INVALID.code)
    await switch(owner, identifier, 2, 1, Errors.STATE_INVALID.code)
    edit = edit_body(await details(owner, identifier))
    await update(owner, "spu", edit | {"imageUrls": []}, Errors.COVER_REQUIRED.code)
    edit["skus"][0].update(stock=0, priceFen=0)
    await update(owner, "spu", edit, 422)
    edit["skus"][0]["priceFen"] = 1
    edit["skus"][0]["specs"].reverse()
    await update(owner, "spu", edit)
    await details(guest, identifier, APP, Errors.NOT_FOUND.code)
    assert await page(guest, APP, categoryId=parent) == {"items": [], "total": 0}
    after = await details(owner, identifier)
    assert after["minPriceFen"] == 1
    assert [s["id"] for s in after["skus"]] == [s["id"] for s in public["skus"]]
    await switch(owner, identifier, 3, 0)
    assert await page(guest, APP, categoryId=parent) == {"items": [], "total": 0}
    hidden = await guest.get(APP + "/spu/get", params=dict(id=identifier))
    result(hidden, Errors.NOT_FOUND.code)
    assert (await details(owner, identifier))["version"] == 4
    await delete(owner, "spu", identifier, 4)
    for target in (identifier, "1"):
        response = await guest.get(APP + "/spu/get", params=dict(id=target))
        result(response, Errors.NOT_FOUND.code)
        assert response.json()["message"] == hidden.json()["message"]


async def test_categories_and_brands(owner, guest):
    parent, body = await setup_product(owner)
    name = body["name"]
    child = body["categoryId"]
    await create(owner, "category", category("三级", child), Errors.PARENT_INVALID.code)
    await create(owner, "category", category("  " + name + " ", parent), Errors.NAME_EXISTS.code)
    other = await create(owner, "category", category(uuid4().hex))
    await create(owner, "category", category(name, other))
    await update(owner, "category", category(name, child) | dict(id=child, version=1), 422)
    await create(owner, "spu", body | dict(categoryId=parent), Errors.CATEGORY_INVALID.code)
    await delete(owner, "category", parent, 1, Errors.IN_USE.code)
    all_categories = result(await owner.get(ROOT + "/category/list"))
    ids = [c["id"] for c in all_categories]
    assert ids.index(parent) < ids.index(child)
    cat = dict(id=child, version=1, name=name, imageUrl=None, sort=0, status=0)
    top = cat | dict(id=parent)
    await update(owner, "category", top, Errors.IN_USE.code)
    identifier = await create(owner, "brand", brand(name))
    await create(owner, "brand", brand(name.upper()), Errors.NAME_EXISTS.code)
    bp = brand(name) | dict(id=identifier, version=1, status=0)
    body["brandId"] = identifier
    spu = await create(owner, "spu", body)
    for area, target in (("brand", identifier), ("category", child)):
        await delete(owner, area, target, 1, Errors.IN_USE.code)
    await switch(owner, spu, 1, 1)
    await update(owner, "brand", bp, Errors.IN_USE.code)
    await update(owner, "category", cat, Errors.IN_USE.code)
    await switch(owner, spu, 2, 0)
    await update(owner, "brand", bp)
    await create(owner, "spu", body, Errors.BRAND_INVALID.code)
    await switch(owner, spu, 3, 1, Errors.BRAND_INVALID.code)
    assert result(await owner.get(ROOT + "/brand/page", params={"status": 0, "name": name}))[
        "items"
    ] == [bp | {"version": 2}]
    await update(owner, "brand", bp | dict(version=2, status=1))
    await update(owner, "category", cat)
    await update(owner, "category", top)
    await switch(owner, spu, 3, 1, Errors.CATEGORY_INVALID.code)
    await create(owner, "category", category("X", parent), Errors.PARENT_INVALID.code)
    await update(owner, "category", cat | dict(version=2, status=1), Errors.PARENT_INVALID.code)

    async def tree():
        nodes = result(await guest.get(APP + "/category/tree"))
        return {n["id"]: n for n in nodes}

    assert parent not in await tree()
    await update(owner, "category", top | dict(version=2, status=1))
    assert (await tree())[parent]["children"] == []
    await update(owner, "category", cat | dict(version=2, status=1))
    assert (await tree())[parent]["children"] == [
        dict(id=child, parentId=parent, children=[], name=name, imageUrl=None)
    ]
    await delete(owner, "spu", spu, 3)
    await delete(owner, "category", child, 3)
    await delete(owner, "category", parent, 3)
    await delete(owner, "brand", identifier, 3)
    for _ in range(2):
        await delete(owner, "brand", await create(owner, "brand", brand(name)), 1)
        await delete(owner, "category", await create(owner, "category", category(name)), 1)


async def test_property_ownership_and_use(owner):
    _, body = await setup_product(owner)
    a = await new_property(owner, "甲", "乙", "丙")
    b = await new_property(owner, "丁")
    first, second, third = a["values"]
    await create(owner, "property", prop(a["name"], "A"), Errors.NAME_EXISTS.code)
    await create(owner, "property", prop("重复", "Blue", " blue "), Errors.NAME_EXISTS.code)
    await create(owner, "property", dict(name="新", values=[first]), Errors.VALUE_INVALID.code)
    await update(owner, "property", a | dict(values=[first, first]), Errors.VALUE_INVALID.code)
    await update(owner, "property", a | dict(values=b["values"]), Errors.VALUE_INVALID.code)
    await update(
        owner,
        "property",
        a | dict(values=[first, second | {"name": third["name"]}]),
        Errors.NAME_EXISTS.code,
    )
    await create(
        owner,
        "spu",
        body | dict(skus=[sku(pair(a, 0) | {"valueId": b["values"][0]["id"]})]),
        Errors.VALUE_INVALID.code,
    )
    identifier = await create(owner, "spu", body | dict(skus=[sku(pair(a, 0))]))
    await delete(owner, "property", a["id"], 1, Errors.IN_USE.code)
    for patch in [
        dict(name="改名"),
        dict(values=[second]),
        dict(values=[first | {"name": "改名"}]),
    ]:
        await update(owner, "property", a | patch, Errors.IN_USE.code)
    await update(
        owner,
        "property",
        a | dict(values=[first, second | {"name": "新乙"}, dict(id=None, name="新值")]),
    )
    assert (await details(owner, identifier))["skus"][0]["specs"][0]["valueName"] == "甲"
    await delete(owner, "spu", identifier, 1)
    await delete(owner, "property", a["id"], 2)
    await create(owner, "property", prop(a["name"], "甲", "乙"))


async def test_stable_ids_barcodes_and_atomic_children(owner, monkeypatch, product_database):
    from module_product.dal.mapper.product_spu_image_mapper import ProductSpuImageMapper

    _, body = await setup_product(owner)
    p = await new_property(owner, "a", "b", "c")
    first, second, last = [pair(p, i) for i in range(3)]
    body["skus"] = [sku(first, barcode="0101"), sku(second, barcode="0102")]
    identifier = await create(owner, "spu", body)
    original = await details(owner, identifier)
    edit = edit_body(original)
    x, y = edit["skus"]
    await create(owner, "spu", body | {"skus": [x]}, Errors.SKU_ID_INVALID.code)
    await create(owner, "spu", body, Errors.BARCODE_EXISTS.code)
    other = await create(owner, "spu", body | {"skus": [sku(first)]})
    foreign = (await details(owner, other))["skus"][0]["id"]
    for change in (x | dict(id=foreign), x | dict(id=None), x | dict(specs=[last])):
        await update(owner, "spu", edit | dict(skus=[change, y]), Errors.SKU_ID_INVALID.code)
    await update(
        owner, "spu", edit | dict(skus=[x, y | dict(id=x["id"])]), Errors.SKU_ID_INVALID.code
    )
    await update(
        owner,
        "spu",
        edit | dict(skus=[x | dict(barcode="0102"), y | dict(barcode="0101")]),
        Errors.BARCODE_EXISTS.code,
    )
    next_body = edit | dict(
        name="整单更新",
        skus=[x | dict(barcode="0102", priceFen=21), sku(last)],
        imageUrls=[await upload(owner)],
    )

    async def fail(self, images):
        assert images
        raise ServiceException(Errors.IMAGE_INVALID)

    with monkeypatch.context() as patch:
        patch.setattr(ProductSpuImageMapper, "insert_batch", fail)
        await update(owner, "spu", next_body, Errors.IMAGE_INVALID.code)
    assert await details(owner, identifier) == original
    await update(owner, "spu", next_body)
    current = edit_body(await details(owner, identifier))
    assert current["skus"][0]["id"] == x["id"]
    assert current["skus"][0]["barcode"] == "0102"
    await update(owner, "spu", current | dict(skus=[current["skus"][0], sku(second)]))
    after = await details(owner, identifier)
    assert after["skus"][1]["id"] != y["id"]
    await delete(owner, "spu", identifier, 3)
    await delete(owner, "spu", other, 1)
    for _ in range(2):
        await delete(owner, "spu", await create(owner, "spu", body), 1)
    with product_database[0][2].cursor() as cur:
        for table, field, parent in [
            ("product_sku", "spu_id", "product_spu"),
            ("product_sku_value", "sku_id", "product_sku"),
            ("product_spu_image", "spu_id", "product_spu"),
            ("product_property_value", "property_id", "product_property"),
        ]:
            cur.execute(
                f"SELECT COUNT(*) FROM {table} c LEFT JOIN {parent} p ON p.id=c.{field} AND p.deleted=0 WHERE c.deleted=0 AND p.id IS NULL"
            )
            assert cur.fetchone() == (0,)


async def test_page_images_and_escaping(owner, guest):
    parent, body = await setup_product(owner)
    color = await new_property(owner, "蓝", "白")
    key = "a%_!" + uuid4().hex
    urls = [*body["imageUrls"], await upload(owner)]
    assert urls[0] != urls[1]
    assert (await guest.get(urlsplit(urls[0]).path)).content == PNG
    for url in [
        await upload(owner, "form-image"),
        "https://invalid.example/a.png",
        urls[0] + "?signature=1",
    ]:
        await create(owner, "spu", body | dict(imageUrls=[url]), Errors.IMAGE_INVALID.code)
        await create(owner, "spu", body | dict(skus=[sku(imageUrl=url)]), Errors.IMAGE_INVALID.code)
    for payload in [b"not an image", PNG + b"x" * (2 * 1024 * 1024)]:
        response = await owner.post(
            "/admin-api/infra/file/business-upload",
            data={"usage": "public-image"},
            files={"file": ("bad.png", payload, "image/png")},
        )
        assert response.json()["code"] != 0
    await create(owner, "spu", body | dict(imageUrls=[urls[0], urls[0]]), 422)
    body.update(
        name=key,
        imageUrls=urls,
        skus=[
            sku(pair(color, 0), stock=2147483647, priceFen=9999999999),
            sku(pair(color, 1), stock=2147483647),
        ],
    )
    first = await create(owner, "spu", body)
    second = await create(owner, "spu", body | dict(name=key.replace("%_", "xyz")))
    listed = await page(owner, categoryId=parent, status=0, keyword=key)
    assert listed["total"] == 1
    row = listed["items"][0]
    assert (
        row["id"],
        row["coverUrl"],
        row["totalStock"],
        row["minPriceFen"],
        row["maxPriceFen"],
    ) == (first, urls[0], 4294967294, 1, 9999999999)
    for identifier in (first, second):
        await switch(owner, identifier, 1, 1)
    for n, expected in enumerate(([second], [first], []), 1):
        listed = await page(guest, APP, categoryId=parent, page=n, pageSize=1)
        assert listed["total"] == 2 and [i["id"] for i in listed["items"]] == expected
    assert (await page(guest, APP, categoryId=parent, keyword=key))["total"] == 1
    assert await page(guest, APP, brandId="1") == {"total": 0, "items": []}
    edit = edit_body(await details(owner, first))
    await update(owner, "spu", edit | dict(imageUrls=urls[::-1]))
    assert (await page(guest, APP, categoryId=parent, keyword=key))["items"][0]["coverUrl"] == urls[
        1
    ]
    assert (await details(guest, first, APP))["imageUrls"] == urls[::-1]
    await switch(owner, first, 3, 0)
    edit = edit_body(await details(owner, first))
    await update(owner, "spu", edit | dict(imageUrls=[]))
    assert (await details(owner, first))["coverUrl"] is None
    await switch(owner, first, 5, 1, Errors.COVER_REQUIRED.code)
    assert (await guest.get(urlsplit(urls[1]).path)).content == PNG


async def test_concurrent_inventory_and_references(owner, product_database):
    _, body = await setup_product(owner)
    identifier = await create(owner, "spu", body)
    edit = edit_body(await details(owner, identifier))

    # 两个独立请求各自开启根事务，禁止用新版本重试。
    async def change(n):
        return await owner.put(
            ROOT + "/spu/update", json=edit | dict(skus=[edit["skus"][0] | dict(stock=n)])
        )

    results = await asyncio.gather(change(11), change(22))
    codes = [r.json()["code"] for r in results]
    assert sorted(codes) == [0, Errors.VERSION_CONFLICT.code]
    after = await details(owner, identifier)
    assert after["version"] == 2 and after["totalStock"] == [11, 22][codes.index(0)]

    p = await new_property(owner, "a", "b")
    use = body | dict(skus=[sku(pair(p, 0))])
    saved, removed = await asyncio.gather(
        owner.post(ROOT + "/spu/create", json=use),
        owner.put(ROOT + "/property/update", json=p | dict(values=p["values"][1:])),
    )
    assert (saved.json()["code"], removed.json()["code"]) in {
        (0, Errors.IN_USE.code),
        (Errors.VALUE_INVALID.code, 0),
    }

    cid = body["categoryId"]
    off = dict(id=cid, name=body["name"], version=1, imageUrl=None, sort=0, status=0)
    published, disabled = await asyncio.gather(
        owner.put(ROOT + "/spu/update-status", json=dict(id=identifier, version=2, status=1)),
        owner.put(ROOT + "/category/update", json=off),
    )
    assert (published.json()["code"], disabled.json()["code"]) in {
        (0, Errors.IN_USE.code),
        (Errors.CATEGORY_INVALID.code, 0),
    }

    first, second = await setup_product(owner), await setup_product(owner)
    contested = await asyncio.gather(
        *(
            owner.post(ROOT + "/spu/create", json=b | dict(skus=[sku(barcode="COMPETE")]))
            for _, b in (first, second)
        )
    )
    assert sorted(r.json()["code"] for r in contested) == [0, Errors.BARCODE_EXISTS.code]
    with product_database[0][2].cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM product_sku WHERE barcode='COMPETE' AND deleted=0")
        assert cur.fetchone() == (1,)
        cur.execute(
            "SELECT COUNT(*) FROM product_sku_value l LEFT JOIN product_property_value v ON l.value_id=v.id AND v.deleted=0 WHERE l.deleted=0 AND v.id IS NULL"
        )
        assert cur.fetchone() == (0,)
        cur.execute(
            "SELECT COUNT(*) FROM product_spu s JOIN product_category c ON c.id=s.category_id WHERE s.status=1 AND s.deleted=0 AND c.status=0"
        )
        assert cur.fetchone() == (0,)


async def test_invalid_values_and_limits(owner):
    _, body = await setup_product(owner)
    await create(owner, "spu", {k: v for k, v in body.items() if k != "skus"}, 422)
    await create(owner, "spu", body | dict(skus=[]), Errors.SKU_REQUIRED.code)
    await create(owner, "spu", body | dict(skus=[sku()] * 101), 422)
    opts = await new_property(owner, *map(str, range(100)))
    extras = [await new_property(owner, "默认") for _ in range(3)]
    a, b, c = [pair(p, 0) for p in extras]
    for rows in [[sku(), sku()], [sku(), sku(a)], [sku(a, a)], [sku(a, b), sku(a, c)]]:
        await create(owner, "spu", body | dict(skus=rows), Errors.SPEC_INVALID.code)
    for other in (sku(a, b), sku(b, a)):
        await create(owner, "spu", body | dict(skus=[sku(a, b), other]), Errors.SPEC_DUPLICATE.code)
    await create(owner, "spu", body | dict(skus=[sku(a, b, c, pair(opts, 0))]), 422)
    await create(
        owner,
        "spu",
        body | dict(skus=[sku(a, b, barcode="X"), sku(a, b | dict(valueId="1"), barcode="X")]),
        Errors.BARCODE_EXISTS.code,
    )
    urls = [await upload(owner) for _ in range(9)]
    await create(owner, "spu", body | dict(imageUrls=urls + ["a"]), 422)
    rows = [sku(pair(opts, i), a, b, priceFen=i + 1) for i in range(100)]
    identifier = await create(owner, "spu", body | dict(skus=rows, imageUrls=urls))
    after = await details(owner, identifier)
    assert after["skuCount"] == 100 and after["imageUrls"] == urls
    assert [s["priceFen"] for s in after["skus"]] == list(range(1, 101))
    await switch(owner, identifier, 1, 1)


async def test_corrupt_references_not_published(owner, guest, product_database):
    _, body = await setup_product(owner)
    identifier = await create(owner, "spu", body)
    with product_database[0][2].cursor() as cursor:
        cursor.execute("UPDATE product_sku SET deleted=1 WHERE spu_id=%s", (identifier,))
        await switch(owner, identifier, 1, 1, Errors.SKU_REQUIRED.code)
        cursor.execute("UPDATE product_spu SET status=1 WHERE id=%s", (identifier,))
        await details(guest, identifier, APP, Errors.NOT_FOUND.code)
        assert (await page(guest, APP, categoryId=body["categoryId"]))["total"] == 0
        cursor.execute("UPDATE product_spu SET deleted=1 WHERE id=%s", (identifier,))
        cursor.execute("UPDATE product_spu_image SET deleted=1 WHERE spu_id=%s", (identifier,))


async def test_public_checks_each_batch_against_version(owner, guest, monkeypatch):
    from module_product.dal.mapper.product_catalog_mapper import ProductCatalogMapper

    parent, body = await setup_product(owner)
    body["skus"][0]["stock"] = 1
    identifier = await create(owner, "spu", body)
    await switch(owner, identifier, 1, 1)
    started = asyncio.Event()
    proceed = asyncio.Event()
    original = ProductCatalogMapper._summaries

    async def pause(self, session, ids, public):
        rows = await original(self, session, ids, public)
        if public and ids == [int(identifier)]:
            started.set()
            await asyncio.wait_for(proceed.wait(), timeout=15)
        return rows

    monkeypatch.setattr(ProductCatalogMapper, "_summaries", pause)
    pending = asyncio.create_task(guest.get(APP + "/spu/get", params=dict(id=identifier)))
    await asyncio.wait_for(started.wait(), timeout=15)
    try:
        await switch(owner, identifier, 2, 0)
        edit = edit_body(await details(owner, identifier))
        edit["skus"][0]["priceFen"] = 777
        await update(owner, "spu", edit)
    finally:
        proceed.set()
    reply = (await pending).json()
    assert reply["code"] in (0, Errors.NOT_FOUND.code)
    if reply["code"] == 0:
        assert reply["data"]["skus"][0]["priceFen"] == 1
    assert (await page(guest, APP, categoryId=parent))["total"] == 0


async def test_real_authorization_and_owner_delegation(product_app, owner, guest):
    app, password = product_app
    result(await guest.get(ROOT + "/spu/page"), SecurityErrorCodes.MISSING.code)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as employee:
        member = result(
            await employee.post(
                "/app-api/member/auth/login", json={"mobile": "13910000001", "password": password}
            )
        )
        result(
            await employee.get(
                ROOT + "/spu/page", headers={"Authorization": "Bearer " + member["accessToken"]}
            ),
            SecurityErrorCodes.INVALID.code,
        )
        employee.headers.update(await login(employee, password, "dushan"))
        result(await employee.get(ROOT + "/spu/page"), SecurityErrorCodes.DENIED.code)
        _, body = await setup_product(owner)
        auth = "/admin-api/system/permission/"

        async def assign(*suffixes):
            payload = result(
                await owner.get(auth + "list-role-menus", params=dict(roleId="10100000040002"))
            )
            payload["menuIds"] = [
                str(10000000600000 + i) for i in (1, 101, 201, 301, 401, *suffixes)
            ]
            result(await owner.post(auth + "assign-role-menu", json=payload))

        await assign(102, 202, 302, 403)
        result(await employee.post(ROOT + "/spu/create", json=body), SecurityErrorCodes.DENIED.code)
        await assign(102, 202, 402, 403, 404)
        result(await employee.post(ROOT + "/spu/create", json=body), SecurityErrorCodes.DENIED.code)
        await assign(102, 202, 302, 402, 403, 404)
        identifier = await create(employee, "spu", body)
        result(
            await employee.put(
                ROOT + "/spu/update-status", json=dict(id=identifier, version=1, status=1)
            ),
            SecurityErrorCodes.DENIED.code,
        )
        edit = edit_body(await details(employee, identifier))
        edit["skus"][0]["stock"] = 6
        await assign(102, 302, 402, 404)
        result(await employee.put(ROOT + "/spu/update", json=edit), SecurityErrorCodes.DENIED.code)
        assert (await details(owner, identifier))["totalStock"] == 0
        await assign(402)
        result(await employee.put(ROOT + "/spu/update", json=edit), SecurityErrorCodes.DENIED.code)


async def test_workload_rejects_writes_and_foreign_table(guest, monkeypatch):
    from sqlalchemy import select

    from framework.starter_data_permission.public import (
        DataPermissionErrorCodes,
        DataPermissionException,
    )
    from module_product.dal.dataobject.product_category_do import ProductCategoryDO
    from module_product.dal.mapper.product_category_mapper import ProductCategoryMapper
    from module_system.dal.dataobject.permission.menu_do import MenuDO

    verified = []
    original = ProductCategoryMapper.ordered

    async def probe(self, *, enabled_only):
        with pytest.raises(DataPermissionException) as outside:
            await self.read_from_primary(select(MenuDO.id))
        assert outside.value.error_code == DataPermissionErrorCodes.DENIED
        with pytest.raises(DataPermissionException) as write:
            await self.update_by_condition({"sort": 10}, ProductCategoryDO.id == 1)
        assert write.value.error_code == DataPermissionErrorCodes.DENIED
        verified.append(True)
        return await original(self, enabled_only=enabled_only)

    monkeypatch.setattr(ProductCategoryMapper, "ordered", probe)
    result(await guest.get(APP + "/category/tree"))
    assert verified == [True]


async def test_query_boundaries_and_missing_fields(owner, guest):
    for url, params in (
        ("spu/page", dict(status="0")),
        ("spu/page", dict(brandId="")),
        ("spu/page", dict(page=0)),
        ("spu/page", dict(fetchAll=True)),
        ("spu/get", dict(id="01")),
        ("category/tree", dict(extra="1")),
    ):
        result(await guest.get(f"{APP}/{url}", params=params), 422)
    result(await guest.get(APP + "/spu/page", params=dict(pageSize=201)), 400)
    result(await owner.get(ROOT + "/brand/page", params=dict(name="   ")), 422)
    result(await owner.get(ROOT + "/category/list", params=dict(status=1)), 422)
    result(await owner.delete(ROOT + "/brand/delete", params=dict(id="1", version=0)), 422)
    _, body = await setup_product(owner)
    bad = await owner.post(ROOT + "/spu/create", json=body | dict(skus=[sku(stock=True)]))
    result(bad, 422)
    assert any("stock" in field["field"] for field in bad.json()["error"]["fields"])
    bad = await owner.post(ROOT + "/spu/create", json=body | dict(imageUrls=body["imageUrls"] * 2))
    result(bad, 422)
    assert bad.json()["error"]["fields"][0]["field"] == "imageUrls"


async def test_live_add_remove_and_revalidate_images(owner, guest, product_database):
    _, body = await setup_product(owner)
    p = await new_property(owner, "A", "B")
    url = await upload(owner)
    body.update(skus=[sku(pair(p, 0), imageUrl=url)])
    identifier = await create(owner, "spu", body)
    await switch(owner, identifier, 1, 1)
    edit = edit_body(await details(owner, identifier))
    old = edit["skus"][0]["id"]
    edit["skus"].append(sku(pair(p, 1), stock=3))
    await update(owner, "spu", edit)
    public = await details(guest, identifier, APP)
    assert [s["inStock"] for s in public["skus"]] == [False, True]
    assert public["skus"][0]["id"] == old
    edit = edit_body(await details(owner, identifier))
    await update(owner, "spu", edit | dict(skus=[]), Errors.SKU_REQUIRED.code)
    edit["skus"].pop()
    await update(owner, "spu", edit)
    await details(guest, identifier, APP, Errors.NOT_FOUND.code)
    assert len((await details(owner, identifier))["skus"]) == 1
    with product_database[0][2].cursor() as cursor:
        assert cursor.execute("UPDATE infra_file SET deleted=1 WHERE url=%s", (url,)) == 1
    await update(owner, "spu", edit | dict(version=4), Errors.IMAGE_INVALID.code)
    await switch(owner, identifier, 4, 0)
    await switch(owner, identifier, 5, 1, Errors.IMAGE_INVALID.code)
    await details(guest, identifier, APP, Errors.NOT_FOUND.code)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def stock_session(product_app, owner, guest):
    """每次执行由应用重新认证，库存 API 无权自行开启根事务。"""
    __tracebackhide__ = True
    app, password = product_app
    member = result(
        await guest.post(
            "/app-api/member/auth/login", json={"mobile": "13910000001", "password": password}
        )
    )
    tokens = {
        "member": member["accessToken"],
        "admin": owner.headers["Authorization"].removeprefix("Bearer "),
    }
    ctx = app.state.application_context

    @asynccontextmanager
    async def authorized(domain):
        __tracebackhide__ = True
        policy = RoutePolicy(realm=SecurityRealm.ACCOUNT, domain=domain)
        with ctx.execution():
            security = ctx.container.get(SecurityService)
            async with security.authorized(tokens[domain], policy):
                yield ctx.container.get(ProductStockApi), ctx.container.get(SessionProvider)

    return authorized


async def publish(owner, body):
    identifier = await create(owner, "spu", body)
    await switch(owner, identifier, 1, 1)
    row = await details(owner, identifier)
    return row, (int(identifier), int(row["skus"][0]["id"]))


async def test_reserve_last_unit_and_stale_form(stock_session, owner, guest):
    parent, body = await setup_product(owner)
    body["skus"] = [sku(priceFen=1250, stock=1)]
    original, ids = await publish(owner, body)
    barrier = asyncio.Barrier(2)
    connections = set()

    async def buy():
        async with stock_session("member") as (api, db), db.transaction() as session:
            connections.add(await session.scalar(select(func.connection_id())))
            await asyncio.wait_for(barrier.wait(), 15)
            return await api.reserve(*ids, 2, 1250, 1, "EXPRESS")

    outcomes = await asyncio.gather(buy(), buy(), return_exceptions=True)
    assert len(connections) == 2
    (success,) = [x for x in outcomes if isinstance(x, ProductStockRespDTO)]
    (conflict,) = [x for x in outcomes if isinstance(x, ServiceException)]
    assert conflict.error_code == Errors.VERSION_CONFLICT
    assert success.model_dump() == dict(
        spu_id=ids[0],
        sku_id=ids[1],
        spu_version=2,
        product_name=body["name"],
        spec_key="0",
        spec_text=None,
        fulfillment_type="EXPRESS",
        quantity=1,
        unit_price_fen=1250,
        amount_fen=1250,
    )
    with pytest.raises(ValidationError):
        success.quantity = 2
    identifier = original["id"]
    await update(owner, "spu", edit_body(original), Errors.VERSION_CONFLICT.code)
    after = await details(owner, identifier)
    row = after["skus"][0]
    assert (after["version"], row["stock"], row["reservedStock"], row["availableStock"]) == (
        3,
        1,
        1,
        0,
    )
    assert await page(guest, APP, categoryId=parent) == {"items": [], "total": 0}
    await details(guest, identifier, APP, Errors.NOT_FOUND.code)
    async with stock_session("member") as (api, db), db.transaction():
        await api.release(*ids, 1)
    public = await details(guest, identifier, APP)
    assert public["spuVersion"] == 4 and public["skus"][0]["inStock"]


async def test_reserved_sku_edit_release_and_consume(stock_session, owner, guest):
    _, body = await setup_product(owner)
    color = await new_property(owner, "青", "蓝")
    body["skus"] = [sku(pair(color, 0), stock=3, priceFen=100), sku(pair(color, 1), stock=2)]
    original, ids = await publish(owner, body)
    identifier = original["id"]
    async with stock_session("member") as (api, db), db.transaction():
        snapshot = await api.reserve(*ids, 2, 100, 1, "EXPRESS")
        second_order = await api.reserve(*ids, 3, 100, 2, "EXPRESS")
    assert second_order.amount_fen == 200 and second_order.spu_version == 3
    assert snapshot.amount_fen == 100 and snapshot.spec_text == color["name"] + " / 青"
    assert snapshot.spec_key == f"{color['id']}:{color['values'][0]['id']}"
    public = await details(guest, identifier, APP)
    assert public["inStock"] and [x["inStock"] for x in public["skus"]] == [False, True]
    reserved = await details(owner, identifier)
    assert (reserved["totalStock"], reserved["reservedStock"], reserved["availableStock"]) == (
        5,
        3,
        2,
    )
    form = edit_body(reserved)
    first, second = form["skus"]
    for patch in (
        dict(skus=[second]),
        dict(skus=[first | dict(stock=2), second]),
        dict(fulfillmentType="MANUAL"),
    ):
        await update(owner, "spu", form | patch, Errors.STATE_INVALID.code)
    for key in ("availableStock", "reservedStock"):
        await update(owner, "spu", form | dict(skus=[first | {key: 0}, second]), 422)
    assert await details(owner, identifier) == reserved
    await update(owner, "spu", form | dict(skus=[first | dict(priceFen=99, stock=4)]))
    await switch(owner, identifier, 5, 0)
    await delete(owner, "spu", identifier, 6, Errors.STATE_INVALID.code)
    async with stock_session("member") as (api, db), db.transaction():
        await api.release(*ids, 1)
    after = await details(owner, identifier)
    assert (
        after["version"],
        after["totalStock"],
        after["reservedStock"],
        after["availableStock"],
    ) == (7, 4, 2, 2)
    async with stock_session("admin") as (api, db), db.transaction():
        await api.consume(*ids, 2)
    delivered = await details(owner, identifier)
    assert (
        delivered["version"],
        delivered["totalStock"],
        delivered["reservedStock"],
        delivered["availableStock"],
    ) == (8, 2, 0, 2)
    for action in ("release", "consume"):
        with pytest.raises(ServiceException) as err:
            async with stock_session("admin") as (api, db), db.transaction():
                await getattr(api, action)(*ids, 1)
        assert err.value.error_code == Errors.STATE_INVALID
    await delete(owner, "spu", identifier, 8)


async def test_reserve_races_unpublish_and_category_disable(
    stock_session, owner, guest, monkeypatch
):
    from module_product.dal.mapper.product_category_mapper import ProductCategoryMapper
    from module_product.dal.mapper.product_mapper import ProductMapper

    parent, body = await setup_product(owner)
    body["skus"] = [sku(stock=1)]
    original, ids = await publish(owner, body)
    child = body["categoryId"]
    barrier = asyncio.Barrier(3)
    connections = set()
    lock = ProductMapper.lock

    async def together(self, identifier):
        # 三个事务均已取得物理连接，在争抢商品锁前会合。
        if (isinstance(self, ProductSpuMapper) and identifier == ids[0]) or (
            isinstance(self, ProductCategoryMapper) and identifier == int(child)
        ):
            async with self.session_provider.read_session(force_primary=True) as session:
                connections.add(await session.scalar(select(func.connection_id())))
            await asyncio.wait_for(barrier.wait(), 15)
        return await lock(self, identifier)

    async def buy():
        try:
            async with stock_session("member") as (api, db), db.transaction():
                await api.reserve(*ids, 2, 1, 1, "EXPRESS")
        except ServiceException as exc:
            return exc.error_code.code
        return 0

    with monkeypatch.context() as patch:
        patch.setattr(ProductMapper, "lock", together)
        reserved, off, disabled = await asyncio.gather(
            buy(),
            owner.put(
                ROOT + "/spu/update-status", json=dict(id=original["id"], version=2, status=0)
            ),
            owner.put(
                ROOT + "/category/update",
                json=dict(id=child, version=1, name=body["name"], imageUrl=None, sort=0, status=0),
            ),
        )
    assert len(connections) == 3
    assert (reserved, off.json()["code"], disabled.json()["code"]) in {
        (0, Errors.VERSION_CONFLICT.code, Errors.IN_USE.code),
        (Errors.NOT_FOUND.code, 0, Errors.IN_USE.code),
        (Errors.NOT_FOUND.code, 0, 0),
    }
    after = await details(owner, original["id"])
    assert (after["version"], after["totalStock"]) == (3, 1)
    assert after["status"] == after["reservedStock"] == int(reserved == 0)
    assert (await page(guest, APP, categoryId=parent))["total"] == 0


async def test_stock_failure_rolls_back_entire_transaction(stock_session, owner, monkeypatch):
    _, body = await setup_product(owner)
    body["skus"] = [sku(stock=2)]
    before, ids = await publish(owner, body)

    # 前一步成功，第二个商品操作余量不足。调用方退出后复读两张表。
    with pytest.raises(ServiceException) as error:
        async with stock_session("member") as (api, db), db.transaction():
            await api.reserve(*ids, 2, 1, 1, "EXPRESS")
            await api.reserve(*ids, 3, 1, 2, "EXPRESS")
    assert error.value.error_code == Errors.STATE_INVALID
    assert await details(owner, before["id"]) == before

    # 模拟 SKU 写成功、推进 SPU 版本未命中，必须中止同一个事务。
    async def missed(self, values, *conditions):
        assert values == {"version": 3}
        return 0

    with monkeypatch.context() as patch, pytest.raises(ServiceException) as error:
        patch.setattr(ProductSpuMapper, "update_by_condition", missed)
        async with stock_session("member") as (api, db), db.transaction():
            await api.reserve(*ids, 2, 1, 2, "EXPRESS")
    assert error.value.error_code == Errors.STATE_INVALID
    assert await details(owner, before["id"]) == before


async def test_stock_authorization_price_and_quantity(stock_session, owner, product_database):
    _, body = await setup_product(owner)
    body["skus"] = [sku(stock=100, priceFen=9_999_999_999)]
    before, ids = await publish(owner, body)
    _, other = await publish(owner, body | dict(fulfillmentType="MANUAL"))
    price = 9_999_999_999
    async with stock_session("member") as (api, db):
        with pytest.raises(DatabaseException) as outside:
            await api.reserve(*ids, 2, price, 1, "EXPRESS")
        assert outside.value.error_code == DatabaseErrorCodes.OPERATION_FORBIDDEN
        with pytest.raises(ValidationError):
            await api.reserve(*ids, 2, price, True, "EXPRESS")
        for args, error in (
            ((*ids, 2, 1, 1, "EXPRESS"), Errors.VERSION_CONFLICT),
            ((*ids, 2, price, 1, "MANUAL"), Errors.VERSION_CONFLICT),
            ((*ids, 1, price, 1, "EXPRESS"), Errors.VERSION_CONFLICT),
            ((ids[0], other[1], 2, price, 1, "EXPRESS"), Errors.NOT_FOUND),
            ((*ids, 2, price, 0, "EXPRESS"), Errors.STATE_INVALID),
            ((*ids, 2, price, 100, "EXPRESS"), Errors.STATE_INVALID),
            ((*ids, 2, price, 2, "EXPRESS"), Errors.STATE_INVALID),
            ((*other, 2, price, 2, "MANUAL"), Errors.STATE_INVALID),
        ):
            with pytest.raises(ServiceException) as invalid:
                async with db.transaction():
                    await api.reserve(*args)
            assert invalid.value.error_code == error
        with pytest.raises(SecurityException) as denied:
            async with db.transaction():
                await api.consume(*ids, 1)
        assert denied.value.error_code == SecurityErrorCodes.INVALID
        async with db.transaction():
            await api.reserve(*other, 2, price, 1, "MANUAL")
    async with stock_session("admin") as (api, db):
        with pytest.raises(SecurityException) as denied:
            async with db.transaction():
                await api.reserve(*ids, 2, price, 1, "EXPRESS")
        assert denied.value.error_code == SecurityErrorCodes.INVALID
        async with db.transaction():
            await api.consume(*other, 1)
    assert await details(owner, before["id"]) == before
    with product_database[0][2].cursor() as cursor:
        assert (
            cursor.execute("UPDATE infra_file SET deleted=1 WHERE url=%s", (body["imageUrls"][0],))
            == 1
        )
    with pytest.raises(ServiceException) as unavailable:
        async with stock_session("member") as (api, db), db.transaction():
            await api.reserve(*ids, 2, price, 1, "EXPRESS")
    assert unavailable.value.error_code == Errors.NOT_FOUND


async def test_stock_rejects_catalog_and_unprivileged_employee(
    stock_session, product_app, owner, guest
):
    __tracebackhide__ = True
    _, body = await setup_product(owner)
    body["skus"] = [sku(stock=1)]
    original, ids = await publish(owner, body)
    async with stock_session("member") as (api, db), db.transaction():
        await api.reserve(*ids, 2, 1, 1, "EXPRESS")
    held = await details(owner, original["id"])

    app, password = product_app
    headers = await login(guest, password, "dushan")
    ctx = app.state.application_context
    with ctx.execution():
        api = ctx.container.get(ProductStockApi)
        db = ctx.container.get(SessionProvider)
        async with ctx.container.get(WorkloadApi).scope("product.catalog.read"):
            with pytest.raises(SecurityException) as denied:
                async with db.transaction():
                    await api.release(*ids, 1)
            assert denied.value.error_code == SecurityErrorCodes.DENIED

        policy = RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin")
        token = headers["Authorization"].removeprefix("Bearer ")
        async with ctx.container.get(SecurityService).authorized(token, policy):
            for action in (api.release, api.consume):
                with pytest.raises(SecurityException) as denied:
                    async with db.transaction():
                        await action(*ids, 1)
                assert denied.value.error_code == SecurityErrorCodes.DENIED
    assert await details(owner, original["id"]) == held

    async with stock_session("admin") as (api, db), db.transaction():
        await api.release(*ids, 1)
    released = await details(owner, original["id"])
    assert (released["version"], released["reservedStock"], released["availableStock"]) == (4, 0, 1)
