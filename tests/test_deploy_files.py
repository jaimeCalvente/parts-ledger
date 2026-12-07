"""The deployment files: the image, the local demo, the plant server's compose file, its settings and the workflows."""
import ipaddress
import re

import yaml

from app import ROOT


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def test_the_image_is_small_pinned_and_runs_as_a_user():
    dockerfile = read("Dockerfile")
    assert re.search(r"^FROM python:\d+\.\d+\.\d+-slim$", dockerfile, re.MULTILINE)
    assert re.search(r"^COPY --from=ghcr\.io/astral-sh/uv:\d+\.\d+\.\d+ ", dockerfile, re.MULTILINE)
    assert "uv sync --locked --no-dev" in dockerfile
    # Dependencies first, so a code change does not reinstall them.
    assert dockerfile.index("COPY pyproject.toml uv.lock") < dockerfile.index("COPY app.py")
    assert "--uid 10001" in dockerfile and re.search(r"^USER partsledger$", dockerfile, re.MULTILINE)
    # The data directory, not a workspace path: the demo and a live workspace both run from this image.
    assert "PARTS_LEDGER_DATA_DIR=/data" in dockerfile and "PARTS_LEDGER_CONFIG=" not in dockerfile
    assert re.search(r"^HEALTHCHECK .*http://127\.0\.0\.1:8112/health", dockerfile, re.MULTILINE)


def test_the_image_leaves_out_secrets_databases_and_tests():
    ignored = set(read(".dockerignore").split())
    assert {".env", ".git", "tests", "instance", "*.sqlite3", "*.sqlite3-*", ".venv", "server"} <= ignored


def test_the_local_demo_builds_the_image_and_stays_on_this_machine():
    local = yaml.safe_load(read("compose.yml"))
    service = local["services"]["parts-ledger"]
    assert "build" in service and service["environment"]["PARTS_LEDGER_DEMO"] == "industrial"
    for each in local["services"].values():
        assert all(port.startswith("127.0.0.1:") for port in each.get("ports", [])), each


def test_the_server_runs_the_published_image_by_commit_and_behind_the_plants_proxy():
    prod = yaml.safe_load(read("compose.prod.yml"))
    assert set(prod["services"]) == {"parts-ledger"}  # no proxy of our own: the plant's proxy is the way in
    service = prod["services"]["parts-ledger"]
    assert "build" not in service and service["restart"] == "unless-stopped"
    assert "PARTS_LEDGER_IMAGE" in service["image"] and "PARTS_LEDGER_TAG" in service["image"]
    assert service["ports"] == ["${PARTS_LEDGER_PUBLISH:-127.0.0.1:8112}:8112"]
    assert service["volumes"] == ["./data:/data"] and service["read_only"] is True
    assert "no-new-privileges:true" in service["security_opt"]


def test_the_trusted_proxy_default_is_the_compose_networks_gateway():
    prod = yaml.safe_load(read("compose.prod.yml"))
    default = re.fullmatch(r"\$\{PARTS_LEDGER_SUBNET:-([0-9./]+)\}", prod["networks"]["internal"]["ipam"]["config"][0]["subnet"])
    subnet = ipaddress.ip_network(default.group(1))
    # Outside the 172.17-31 range Docker gives its own networks, so the fixed subnet does not collide with them.
    assert not subnet.overlaps(ipaddress.ip_network("172.16.0.0/12"))
    for text in (read("deploy", "env.example"), read("server", "first-start.sh")):
        proxy = re.search(r"PARTS_LEDGER_TRUSTED_PROXIES=([0-9.]+)", text).group(1)
        assert ipaddress.ip_address(proxy) == next(subnet.hosts())


def test_the_env_example_names_every_setting_and_holds_no_secret():
    text = read("deploy", "env.example")
    documented = set(re.findall(r"^#?\s*(PARTS_LEDGER_[A-Z_]+)=", text, re.MULTILINE))
    composed = set(re.findall(r"\$\{(PARTS_LEDGER_[A-Z_]+)", read("compose.prod.yml")))
    in_app = set(re.findall(r"env\(\"(PARTS_LEDGER_[A-Z_]+)\"", read("app.py")))
    assert composed and in_app and (composed | in_app) - documented == set(), (composed | in_app) - documented
    assert not re.search(r"^[A-Z_]*(TOKEN|PASSWORD|SECRET|KEY)[A-Z_]*=", text, re.MULTILINE)
    assert re.search(r"^PARTS_LEDGER_PUBLISH=127\.0\.0\.1:", text, re.MULTILINE)


def test_ci_checks_every_push_and_builds_the_image():
    ci = yaml.safe_load(read(".github", "workflows", "ci.yml"))
    triggers = ci[True]  # YAML reads the key `on` as true
    assert triggers["push"] is None  # every branch
    steps = [step.get("run", "") for step in ci["jobs"]["python"]["steps"]]
    assert {"uv sync --locked", "uv run ruff check .", "uv run pytest -q"} <= set(steps)
    assert any(step.get("run", "").startswith("docker build") for step in ci["jobs"]["docker"]["steps"])


def test_only_a_green_commit_on_main_becomes_an_image_tagged_with_its_hash():
    release = yaml.safe_load(read(".github", "workflows", "release.yml"))
    trigger = release[True]["workflow_run"]
    assert trigger == {"workflows": ["CI"], "types": ["completed"], "branches": ["main"]}
    assert release["concurrency"]["cancel-in-progress"] is False
    assert set(release["jobs"]) == {"image"}  # client-run: nothing deploys into a plant from outside
    job = release["jobs"]["image"]
    assert job["if"] == "github.event.workflow_run.conclusion == 'success'"
    assert job["steps"][0]["with"]["ref"] == "${{ github.event.workflow_run.head_sha }}"
    push = next(step for step in job["steps"] if step.get("uses", "").startswith("docker/build-push-action"))
    assert "${{ env.IMAGE }}:${{ github.event.workflow_run.head_sha }}" in push["with"]["tags"]
