"""Render only synthetic Compose settings. No daemon or service calls."""

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which("docker"), reason="Docker Compose is unavailable")
def test_staging_isolation(tmp_path):
    root = Path(__file__).resolve().parents[1]
    shutil.copy(root / "compose.staging.yml", tmp_path)
    (tmp_path / ".env").write_text("API_TOKEN=production\nAPP_IMAGE=production\n")
    staging_env = tmp_path / ".env.staging.test"
    staging_env.write_text("STAGING_TELEGRAM_BOT_TOKEN=test\nSTAGING_TELEGRAM_ALLOWED_USER_IDS=42\n")
    command = [
        "docker", "compose", "--env-file", staging_env.name, "-f", "compose.staging.yml",
        "config", "--format", "json",
    ]
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("STAGING_", "COMPOSE_"))
    }
    env.update(
        STAGING_IMAGE="example/test:staging",
        TELEGRAM_ALLOWED_USER_IDS="999",
    )
    missing = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True)
    assert missing.returncode != 0
    assert b"STAGING_API_TOKEN" in missing.stderr

    staging_env.write_text("STAGING_TELEGRAM_BOT_TOKEN=test\nSTAGING_API_TOKEN=test-token\n")
    missing = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True)
    assert missing.returncode != 0
    assert b"Missing tester IDs" in missing.stderr

    with staging_env.open("a") as stream:
        stream.write("STAGING_TELEGRAM_ALLOWED_USER_IDS=42,73\n")
    config = json.loads(subprocess.check_output(command, cwd=tmp_path, env=env))
    assert config["name"] == "stal-staging-bot"
    network = config["networks"]["staging"]
    assert network["name"] == "stal-staging"
    assert network.get("external", False) is True
    for service in config["services"].values():
        assert set(service["networks"]) == {"staging"}
        assert "container_name" not in service and not service.get("ports")
    for volume in config["volumes"].values():
        assert volume["name"].startswith("stal-staging-bot_")
    app = config["services"]["bot"]
    assert app["image"] == env["STAGING_IMAGE"]
    assert app["environment"]["API_TOKEN"] == "test-token"
    assert app["environment"]["API_BASE_URL"] == "http://api:8000"
    assert app["environment"]["TELEGRAM_ALLOWED_USER_IDS"] == "42,73"
