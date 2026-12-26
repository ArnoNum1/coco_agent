from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from coco.appconfig import ModelRegistry, SettingsConflict
from coco.core.config import ModelInfo, ProviderConfig
from coco.credentials import CredentialError, CredentialStore, mask_credential


def test_mask_credential_rules() -> None:
    assert mask_credential(None) == "••••••••"
    assert mask_credential("abc") == "•" * 8
    # identifier before '-' is kept only when at least 8 codepoints stay hidden.
    assert mask_credential("sk-abcdefghij12345678") == "sk-abcde…5678"
    # Short secrets hide the whole string (identifier included) instead of leaking fragments.
    assert mask_credential("sk-abc123456") == "•" * len("sk-abc123456")
    assert mask_credential("sk-secret-9876") == "•" * len("sk-secret-9876")
    assert mask_credential("plainsecretvalue123456") == "plain…3456"


def test_credential_store_precedence_and_reload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("COCO_TEST_KEY", "sk-env-123456789")
    (home / ".env").write_text("COCO_HOME_ONLY=sk-home-123456789\nCOCO_TEST_KEY=sk-home-env-123456\n", encoding="utf-8")
    (project / ".env").write_text("COCO_PROJECT_ONLY=sk-proj-123456789\nCOCO_TEST_KEY=sk-project-123456\n", encoding="utf-8")
    store = CredentialStore(home, project_root=project)

    # launch environment beats project/home .env; project .env beats home .env; storage beats all
    info = store.describe("COCO_TEST_KEY")
    assert info["configured"] is True and info["source"] == "env" and "masked" not in info
    assert store.resolve("COCO_TEST_KEY") == "sk-env-123456789"
    assert store.describe("COCO_PROJECT_ONLY")["source"] == "project_env"
    assert store.describe("COCO_HOME_ONLY")["source"] == "home_env"
    assert store.describe("MISSING_KEY") == {
        "ref": "MISSING_KEY",
        "configured": False,
        "source": "none",
        "writable": True,
        "env_var": "MISSING_KEY",
    }

    stored = store.set("COCO_TEST_KEY", "sk-stored-secret-9999")
    assert stored["source"] == "storage" and stored["configured"] is True
    assert stored["masked"] == "sk-store…9999"
    assert store.resolve("COCO_TEST_KEY") == "sk-stored-secret-9999"
    assert "sk-stored-secret-9999" not in str(stored)
    doc = yaml.safe_load((home / ".credentials.yaml").read_text(encoding="utf-8"))
    assert doc["version"] == 1 and doc["refs"]["COCO_TEST_KEY"] == "sk-stored-secret-9999"

    removed = store.unset("COCO_TEST_KEY")
    assert removed["removed"] is True and removed["source"] == "env"

    # Hot reload picks up external file edits (mtime bumped explicitly for Windows).
    store.set("EXTERNAL_KEY", "sk-old-123456789")
    path = home / ".credentials.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["refs"]["EXTERNAL_KEY"] = "sk-new-987654321"
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    stamp = path.stat().st_mtime + 2
    os.utime(path, (stamp, stamp))
    assert store.resolve("EXTERNAL_KEY") == "sk-new-987654321"


def test_credential_store_rejects_bad_files_and_refs(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    store = CredentialStore(home)
    with pytest.raises(CredentialError):
        store.describe("bad-ref")
    with pytest.raises(CredentialError):
        store.set("GOOD_REF", "")
    (home / ".credentials.yaml").write_text("- not a mapping\n", encoding="utf-8")
    with pytest.raises(CredentialError):
        store.reload(force=True)


def _provider(api_key_env: str | None = None) -> ProviderConfig:
    return ProviderConfig(
        id="gw",
        name="Gateway",
        base_url="https://example.test/v1",
        api_key_env=api_key_env,
        models=[ModelInfo(id="m-one", context_window=128000)],
    )


def test_registry_credential_ref_env_fallback_replace_clear_and_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GW_API_KEY", "sk-env-abcdefgh")
    reg = ModelRegistry.load(tmp_path / "home", project_root=tmp_path)
    reg.upsert_provider(_provider(), expected_revision=0)
    resolved = reg.resolve("m-one")
    assert resolved is not None and resolved.api_key == "sk-env-abcdefgh"
    masked = reg.masked()
    provider = masked["providers"][0]
    assert provider["has_key"] is True
    assert provider["key_source"] == "env"
    assert provider["api_key_hint"] == ""
    assert masked["revision"] == 1

    with pytest.raises(SettingsConflict):
        reg.upsert_provider(_provider(), expected_revision=0)

    reg.upsert_provider(_provider(), api_key="sk-stored-secret-4321", expected_revision=1)
    masked = reg.masked()
    provider = masked["providers"][0]
    assert provider["key_source"] == "storage"
    assert provider["api_key_hint"] == "sk-…4321"
    assert provider["api_key_env"] == "GW_API_KEY"
    assert "sk-stored-secret-4321" not in (tmp_path / "home" / "models.yaml").read_text(encoding="utf-8")
    assert (tmp_path / "home" / ".credentials.yaml").exists()
    resolved = reg.resolve("m-one")
    assert resolved is not None and resolved.api_key == "sk-stored-secret-4321"

    # Clearing stored key restores environment fallback without writing env value to disk.
    reg.upsert_provider(_provider(), clear_api_key=True, expected_revision=2)
    resolved = reg.resolve("m-one")
    assert resolved is not None and resolved.api_key == "sk-env-abcdefgh"
    assert reg.masked()["providers"][0]["key_source"] == "env"
    mirror = yaml.safe_load((tmp_path / "home" / "secrets.yaml").read_text(encoding="utf-8")) or {}
    assert "sk-env-abcdefgh" not in str(mirror)

    reloaded = ModelRegistry.load(tmp_path / "home", project_root=tmp_path)
    assert reloaded.resolve("m-one") is not None
    assert reloaded.resolve("m-one").api_key == "sk-env-abcdefgh"


def test_legacy_secrets_yaml_migrates_to_credentials_ref(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "models.yaml").write_text(
        yaml.safe_dump(
            {
                "providers": [
                    {
                        "id": "gw",
                        "name": "Gateway",
                        "type": "openai_compatible",
                        "base_url": "https://example.test/v1",
                        "models": [{"id": "m-one", "context_window": 128000}],
                    }
                ],
                "default_model": "m-one",
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (home / "secrets.yaml").write_text(yaml.safe_dump({"gw": "sk-legacy-1234"}), encoding="utf-8")
    reg = ModelRegistry.load(home)
    resolved = reg.resolve()
    assert resolved is not None and resolved.api_key == "sk-legacy-1234"
    assert reg.masked()["providers"][0]["api_key_hint"] == "sk-…1234"
    doc = yaml.safe_load((home / ".credentials.yaml").read_text(encoding="utf-8"))
    assert doc["refs"]["GW_API_KEY"] == "sk-legacy-1234"
    assert reg.get_provider("gw").protocol.value == "openai-completions"
