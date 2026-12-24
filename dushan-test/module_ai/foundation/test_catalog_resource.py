import json
from collections import Counter

import pytest

from module_ai.framework.tool import catalog_resource
from module_ai.framework.tool.catalog_entry import CatalogEntry
from module_ai.framework.tool.catalog_resource import CatalogResource


def test_resource_omits_action_and_path_parameters():
    assert CatalogEntry.resource("/admin-api/system/user/update-status") == "/admin-api/system/user"
    assert (
        CatalogEntry.resource("/admin-api/infra/file/{config_id}/get/{path:path}")
        == "/admin-api/infra/file"
    )


def test_packaged_english_names():
    verbs = set(
        """Add Adjust Approve Assign Broadcast Cancel Change Check Claim Clear Close Complete
        Convert Count Create Delete Download Edit Enable End Export Force Generate Get Go Import
        Link List Log Look Mark Open Pause Preview Publish Read Receive Record Refresh Refund Register
        Reject Release Rename Renew Replace Resend Reset Retry Revoke Run Save Scan Schedule
        Search Send Set Sign Simulate Sync Terminate Test Transfer Unlink Update Upload Validate
        Verify View Void Withdraw""".split()
    )
    names = set()
    for key, entry in CatalogResource().load().items():
        name = entry.name_en
        assert name and name.isascii() and len(name) <= 60, key
        assert name == name.strip() and not name.endswith("."), key
        assert name.split()[0] in verbs, key
        assert name.casefold() not in names, key
        names.add(name.casefold())


def test_packaged_catalog():
    entries = CatalogResource().load()
    assert len(entries) == 530
    assert Counter(e.advice for e in entries.values()) == {
        "recommended": 63,
        "optional": 197,
        "not_recommended": 164,
        "locked": 106,
    }
    assert entries["POST /admin-api/pay/order/mock-pay"].advice == "not_recommended"
    own = [item for item in entries.values() if item.path.startswith("/admin-api/ai/")]
    assert len(own) == 24 and all(item.advice == "locked" for item in own)
    assert isinstance(own[0].free_text_fields, tuple)
    assert entries["POST /admin-api/pay/refund/create"].unknown_codes
    assert entries["POST /admin-api/trade/refund/retry"].unknown_codes
    assert not entries["PUT /admin-api/product/brand/update"].unknown_codes
    with pytest.raises(TypeError):
        entries["GET /admin-api/test/get"] = own[0]


@pytest.mark.parametrize(
    "change",
    [
        {"method": "post"},
        {"name_en": None},
        {"name_en": " "},
        {"name_en": "x" * 61},
        {"effect": "write", "rows": None},
        {"rows": {}},
        {"rows": {"resource": "/admin-api/missing"}},
        {"rows": {"resource": "/admin-api/test", "name": ""}},
        {"rows": {"resource": "/admin-api/test", "id": None}},
        {"references": {}},
        {"references": {"userId": "/admin-api/test"}},
        {"effect": "write", "references": {"id": "/admin-api/test"}},
        {"effect": "write", "references": {"user": None}},
        {"effect": "write", "references": {"userId": "/admin-api/unknown"}},
        {"effect": "write", "references": {"userId": 1}},
        {"effect": "write", "references": None},
        {"unknownCodes": [1]},
        {"effect": "write", "unknownCodes": [True]},
        {"effect": "write", "unknownCodes": [1, 1]},
        {"effect": "write", "unknownCodes": [0]},
        {"effect": "write", "unknownCodes": "1"},
        {"resultNote": {"zh-CN": "说明", "en-US": "Note"}},
        {"effect": "write", "resultNote": None},
        {"effect": "write", "resultNote": {"zh-CN": "说明"}},
        {"effect": "write", "resultNote": {"zh-CN": "说明", "en-US": " "}},
        {"effect": "write", "resultNote": {"zh-CN": "说明", "en-US": "x" * 256}},
        {"method": "OPTIONS"},
        {"path": "/app-api/system/user"},
        {"path": "/admin-api/a/../b"},
        {"path": "/admin-api/a/b?token=x"},
        {"extra": 1},
        {"effect": "external"},
        {"advice": "unknown"},
        {"effect": "write", "advice": "recommended"},
        {"reason_zh": ""},
        {"reason_en": " "},
        {"advice": "not_recommended", "reason_en": ""},
        {"advice": "optional", "reason_zh": ""},
        {"free_text_fields": ["a", "a"]},
        {"sensitive_fields": ["x"], "free_text_fields": ["x"]},
        {"sensitive_fields": [1]},
        {"free_text_fields": [" "]},
        {"sensitive_fields": "abc"},
        "missing",
        "duplicate",
        "duplicateProperty",
        "empty",
        "wrongRoot",
    ],
)
def test_rejects_invalid_resource_as_a_whole(tmp_path, monkeypatch, change):
    row = {
        "method": "GET",
        "path": "/admin-api/test/data",
        "name_en": "View test data",
        "advice": "locked",
        "effect": "read",
        "reason_zh": "禁止",
        "reason_en": "Blocked",
        "sensitive_fields": [],
        "free_text_fields": [],
    }
    rows = [dict(row, path="/admin-api/test/valid"), row]
    if change == "missing":
        del row["sensitive_fields"]
    elif change == "duplicate":
        rows.append(row)
    elif isinstance(change, dict):
        row.update(change)
    raw = json.dumps(rows)
    if change == "duplicateProperty":
        raw = raw.replace('"method":', '"method":"POST","method":')
    if change == "empty":
        raw = "[]"
    if change == "wrongRoot":
        raw = json.dumps(row)
    resource = tmp_path / "resources" / "tool_catalog.json"
    resource.parent.mkdir()
    resource.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(catalog_resource, "files", lambda package: tmp_path)
    with pytest.raises(ValueError):
        CatalogResource().load()
