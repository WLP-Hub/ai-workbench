"""Unit tests for ModelManager with faked Ollama/launchd."""

import asyncio

import pytest

from tests.fakes import FakeLaunchd, FakeOllamaClient, make_manager, model_entry
from workbench.core.errors import BadRequestError, ConflictError, NotFoundError


def run(coro):
    return asyncio.run(coro)


def test_status_reports_external_ownership(tmp_path):
    manager = make_manager(
        tmp_path,
        client=FakeOllamaClient(online=True),
        launchd=FakeLaunchd(loaded=True, pid=None, state="spawn scheduled"),
    )
    status = run(manager.service_status())
    assert status.api_online is True
    assert status.ownership == "external"
    assert status.conflict is True
    assert status.message


def test_status_launchd_ownership(tmp_path):
    manager = make_manager(
        tmp_path,
        client=FakeOllamaClient(online=True),
        launchd=FakeLaunchd(loaded=True, pid=4242),
    )
    status = run(manager.service_status())
    assert status.ownership == "launchd"
    assert status.conflict is False


def test_start_refuses_external_port_owner(tmp_path):
    launchd = FakeLaunchd(loaded=True, pid=None, state="spawn scheduled")
    manager = make_manager(tmp_path, client=FakeOllamaClient(online=True), launchd=launchd)
    with pytest.raises(ConflictError):
        run(manager.start_service())
    assert launchd.actions == []  # never touched launchd


def test_stop_reports_external_still_online(tmp_path):
    manager = make_manager(
        tmp_path,
        client=FakeOllamaClient(online=True),
        launchd=FakeLaunchd(loaded=True, pid=None),
    )
    result = run(manager.stop_service())
    assert result.ok is True
    assert "外部进程" in result.message
    assert result.service.api_online is True


def test_start_bootstraps_when_not_loaded(tmp_path):
    client = FakeOllamaClient(online=False)
    launchd = FakeLaunchd(loaded=False, state="not_loaded")
    manager = make_manager(tmp_path, client=client, launchd=launchd)

    async def scenario():
        # API comes online right after bootstrap.
        original = launchd.bootstrap

        async def bootstrap_then_online():
            await original()
            client.online = True

        launchd.bootstrap = bootstrap_then_online
        return await manager.start_service()

    result = run(scenario())
    assert result.ok is True
    assert "bootstrap" in launchd.actions


def test_restart_uses_kickstart_in_place(tmp_path):
    launchd = FakeLaunchd(loaded=True, pid=4242)
    manager = make_manager(tmp_path, client=FakeOllamaClient(online=True), launchd=launchd)
    result = run(manager.restart_service())
    assert result.ok is True
    assert launchd.actions == ["kickstart"]
    assert "bootout" not in launchd.actions


def test_restart_bootstraps_when_not_loaded(tmp_path):
    client = FakeOllamaClient(online=False)
    launchd = FakeLaunchd(loaded=False, state="not_loaded")
    manager = make_manager(tmp_path, client=client, launchd=launchd)

    async def scenario():
        original = launchd.bootstrap

        async def bootstrap_then_online():
            await original()
            client.online = True

        launchd.bootstrap = bootstrap_then_online
        return await manager.restart_service()

    result = run(scenario())
    assert result.ok is True
    assert launchd.actions == ["bootstrap"]


def test_large_model_guard_blocks_second_resident(tmp_path):
    client = FakeOllamaClient(
        models=[model_entry("qwen3:8b", 5.03), model_entry("qwen2.5-coder:7b", 4.68)],
        resident=[{"name": "qwen2.5-coder:7b", "size": int(4.68e9), "size_vram": int(4.68e9)}],
    )
    manager = make_manager(tmp_path, client=client)
    with pytest.raises(ConflictError) as exc:
        run(manager.load_model("qwen3:8b"))
    assert exc.value.details["resident_large"] == ["qwen2.5-coder:7b"]
    assert not any(c[0] == "generate" for c in client.calls)


def test_small_model_load_bypasses_guard(tmp_path):
    client = FakeOllamaClient(
        models=[model_entry("qwen3:4b", 2.5)],
        resident=[{"name": "qwen3:8b", "size": int(5.03e9)}],
    )
    manager = make_manager(tmp_path, client=client)
    result = run(manager.load_model("qwen3:4b"))
    assert result.ok is True
    assert ("generate", "qwen3:4b", "5m") in client.calls


def test_embedding_model_uses_embed_endpoint(tmp_path):
    client = FakeOllamaClient(
        models=[model_entry("bge-m3:latest", 0.44, family="bert", families=["bert"])],
    )
    manager = make_manager(tmp_path, client=client)
    run(manager.load_model("bge-m3:latest"))
    run(manager.unload_model("bge-m3:latest"))
    assert ("embed", "bge-m3:latest", "5m") in client.calls
    assert ("embed", "bge-m3:latest", 0) in client.calls


def test_unload_uses_zero_keep_alive(tmp_path):
    client = FakeOllamaClient(models=[model_entry("qwen3:8b", 5.03)])
    manager = make_manager(tmp_path, client=client)
    run(manager.unload_model("qwen3:8b"))
    assert ("generate", "qwen3:8b", 0) in client.calls


def test_load_unknown_model_404(tmp_path):
    manager = make_manager(tmp_path, client=FakeOllamaClient(models=[]))
    with pytest.raises(NotFoundError):
        run(manager.load_model("missing:1b"))


def test_delete_requires_confirm(tmp_path):
    client = FakeOllamaClient(models=[model_entry("qwen3:4b", 2.5)])
    manager = make_manager(tmp_path, client=client)
    with pytest.raises(BadRequestError):
        run(manager.delete_model("qwen3:4b", confirm=False))
    result = run(manager.delete_model("qwen3:4b", confirm=True))
    assert result.ok is True
    assert ("delete", "qwen3:4b") in client.calls


def test_list_models_merges_resident(tmp_path):
    client = FakeOllamaClient(
        models=[model_entry("qwen3:8b", 5.03)],
        resident=[{"name": "qwen3:8b", "size": int(5.03e9), "size_vram": int(5.03e9),
                   "expires_at": "2026-12-31T23:00:00Z"}],
    )
    manager = make_manager(tmp_path, client=client)
    models = run(manager.list_models())
    assert len(models) == 1
    assert models[0].is_large is True
    assert models[0].resident is not None
    assert models[0].resident.expires_at == "2026-12-31T23:00:00Z"


def test_pull_duplicate_and_cancel(tmp_path):
    client = FakeOllamaClient(pull_block=True)
    manager = make_manager(tmp_path, client=client)

    async def scenario():
        job = await manager.start_pull("qwen3:4b")
        assert job["status"] == "running"
        with pytest.raises(ConflictError):
            await manager.start_pull("qwen3:4b")
        await asyncio.sleep(0.05)
        cancelled = manager.cancel_pull(job["id"])
        assert cancelled["status"] == "cancelled"
        await asyncio.sleep(0.05)
        events = await manager.audit_events(10)
        assert any(e["action"] == "model.pull" and e["status"] == "cancelled" for e in events)

    run(scenario())


def test_pull_success_records_progress(tmp_path):
    client = FakeOllamaClient(
        pull_events=[
            {"status": "pulling manifest", "total": 100, "completed": 40},
            {"status": "success", "total": 100, "completed": 100},
        ]
    )
    manager = make_manager(tmp_path, client=client)

    async def scenario():
        job = await manager.start_pull("qwen3:4b")
        await asyncio.sleep(0.05)
        state = manager.get_pull(job["id"])
        assert state["status"] == "succeeded"
        assert state["progress"]["percent"] == 100.0

    run(scenario())