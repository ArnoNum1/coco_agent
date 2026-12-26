from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from coco.core.config import GroupConfig, RoleCard
from coco.core.store import WorkspaceStore
from coco.workspace import init_workspace


def test_store_groups_and_roles(tmp_path: Path) -> None:
    init_workspace(tmp_path, name="Proj")
    store = WorkspaceStore(tmp_path)
    assert store.initialized
    assert store.workspace_name() == "Proj"
    assert [g.id for g in store.list_groups()] == ["default"]

    g1 = store.create_group("Payment Webhook", goal="修回调")
    assert g1.id == "payment-webhook"
    g2 = store.create_group("Payment Webhook", goal="重复名字")
    assert g2.id == "payment-webhook-2"
    g3 = store.create_group("支付回调修复", goal="中文群名")
    assert g3.id == "group"
    assert g3.name == "支付回调修复"
    assert GroupConfig.model_validate(
        yaml.safe_load((tmp_path / ".coco" / "groups" / (g3.id + ".yaml")).read_text(encoding="utf-8"))
    ).name == "支付回调修复"
    assert sorted(g.id for g in store.list_groups()) == ["default", "group", "payment-webhook", "payment-webhook-2"]

    card = RoleCard(id="developer", name="开发者", summary="写代码", tools=["read", "write"], max_concurrent=2)
    store.save_role(card)
    loaded = store.get_role("developer")
    assert loaded is not None
    assert loaded.max_concurrent == 2
    assert [r.id for r in store.list_roles()] == ["developer"]

    updated = store.add_role_to_group(g1.id, "developer")
    assert updated.role_cards == ["developer"]
    assert store.get_group(g1.id).role_cards == ["developer"]  # type: ignore[union-attr]


def test_export_and_import_org_only_copies_role_settings(tmp_path: Path) -> None:
    src_root = tmp_path / "src"
    init_workspace(src_root, name="Source")
    src = WorkspaceStore(src_root)
    src.save_role(RoleCard(id="developer", name="开发者", instructions="写代码", max_concurrent=2))
    src.save_role(RoleCard(id="reviewer", name="评审", permission_mode="full", tools=["read"]))
    src.save_role_markdown("developer", "# 开发者\n\n## 职责\n- 写代码并补测试\n")
    src.create_group("Secret Group", goal="不该被复制")
    (src.layout.memory_dir / "default").mkdir(parents=True, exist_ok=True)
    (src.layout.memory_dir / "default" / "private.txt").write_text("秘密记忆", encoding="utf-8")

    doc = src.export_org()
    assert [r["id"] for r in doc["roles"]] == ["developer", "reviewer"]
    assert doc["relations"] == [
        {"role": "developer", "reports_to": "coco"},
        {"role": "reviewer", "reports_to": "coco"},
    ]
    dumped = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)
    assert "Secret Group" not in dumped
    assert "秘密记忆" not in dumped
    assert "groups" not in doc and "memory" not in doc and "runs" not in doc
    assert doc["markdowns"]["developer"].startswith("# 开发者")
    assert "写代码并补测试" in dumped

    dst_root = tmp_path / "dst"
    init_workspace(dst_root, name="Dest")
    dst = WorkspaceStore(dst_root)
    cards = dst.import_org(yaml.safe_load(dumped))
    assert [c.id for c in cards] == ["developer", "reviewer"]
    assert dst.get_role("developer").max_concurrent == 2  # type: ignore[union-attr]
    assert dst.get_role("reviewer").permission_mode.value == "full"  # type: ignore[union-attr]
    assert dst.read_role_markdown("developer").startswith("# 开发者")
    assert "写代码并补测试" in dst.read_role_markdown("developer")
    assert dst.read_role_markdown("reviewer") == ""
    assert [g.id for g in dst.list_groups()] == ["default"]
    assert not any(dst.layout.memory_dir.iterdir())
    assert not any((dst.layout.runs_dir).iterdir())

    with pytest.raises(ValueError):
        dst.import_org({})
    with pytest.raises(ValidationError):
        dst.import_org({"roles": [{"id": "Bad Id", "name": "x"}]})


def test_store_group_save_and_list_are_thread_safe(tmp_path: Path) -> None:
    import threading
    import time

    init_workspace(tmp_path)
    store = WorkspaceStore(tmp_path)
    errors: list[str] = []
    stop = threading.Event()

    def writer() -> None:
        i = 0
        while not stop.is_set():
            i += 1
            try:
                store.save_group(
                    GroupConfig(
                        id="default",
                        name="群 " + str(i),
                        goal="g",
                        role_cards=["developer"],
                        coco_model="default",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                errors.append("writer: " + str(exc))

    def reader() -> None:
        while not stop.is_set():
            try:
                groups = store.list_groups()
                if len(groups) != 1 or groups[0].id != "default" or not groups[0].name:
                    errors.append("reader: bad groups " + str(groups))
            except Exception as exc:  # noqa: BLE001
                errors.append("reader: " + str(exc))

    threads = [threading.Thread(target=writer), threading.Thread(target=reader), threading.Thread(target=reader)]
    for thread in threads:
        thread.start()
    time.sleep(0.3)
    stop.set()
    for thread in threads:
        thread.join()
    assert errors == []
    groups = store.list_groups()
    assert len(groups) == 1
    assert groups[0].id == "default"
