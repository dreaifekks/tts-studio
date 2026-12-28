"""Character preferences, default/emotion reference selection, and bench fallback tests."""
"""Stage 4 core tests: character prefs & default_ref, aux_ref_ids / fragment_interval / FLAC,
per-engine train_defaults & lora_rank, and LAN worker aux-ref transfer."""
import asyncio
import hashlib
import io
import json
from pathlib import Path

import httpx
import numpy as np
import pytest
import soundfile as sf
from conftest import seed_carol, write_wav
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ttsapi import gateway, settings, synth, train_runner, works
from ttsapi.compute import colab_jobs, registry, remote, worker_api
from ttsapi.models import Engine, GenParams, TrainRequest, TTSParams, WorkCreate, WorkLineIn


@pytest.fixture
def api(lib, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "COMPUTE_FILE", tmp_path / "compute.json")
    monkeypatch.setattr(settings, "SPEEDS_FILE", tmp_path / "speeds.json")
    monkeypatch.setattr(settings, "installed_engines", lambda: ["v2pro", "v2proplus", "v4"])
    monkeypatch.setattr(registry, "_hw", dict(cpu="Apple M6", cores=12, ram_gb=32, accel="mps", gpu=None, os="darwin",
                                              torch="2.11.0"))

    async def local(scope, receive, send):
        await gateway.app(dict(scope, client=("127.0.0.1", 50000)) if scope["type"] == "http" else scope, receive, send)
    return TestClient(local)


@pytest.fixture
def carol_api(api, lib):
    seed_carol(lib, clips=(
        ("14000140", 6.1, "明日の朝は、公園で散歩しようと思います。"),
        ("14200080", 5.9, "手伝ってくれて、ありがとう"),
        ("14300010", 4.2, "おはよう、今日もいい天気だね"),
        ("14000010", 1.0, "おはよう"),
    ))
    gateway.refs.reload()
    return api, lib


def wav_bytes(seconds: float) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.zeros(int(16000 * seconds), dtype="float32"), 16000, format="WAV")
    return buf.getvalue()


# ---------------------------------------------------------------- 1. Character prefs & default_ref

def test_character_prefs_legacy_and_404(carol_api):
    api, lib = carol_api
    # Legacy character file without prefs key
    raw = lib.get("characters/carol.json")
    assert "prefs" not in raw
    r = api.get("/characters/carol/prefs")
    assert r.status_code == 200
    assert r.json() == dict(
        slug="carol",
        default_ref=None,
        synth_params=dict(
            speed=None, fragment_interval=None, top_k=None, top_p=None, temperature=None,
            repetition_penalty=None, text_split_method=None, sample_steps=None, text_lang=None,
        ),
        last_ref_id=None,
        aux_ref_ids=[],
    )
    assert api.get("/characters/nobody/prefs").status_code == 404
    assert api.patch("/characters/nobody/prefs", json=dict(last_ref_id=None)).status_code == 404


def test_character_prefs_default_ref_register_clear_and_validate(carol_api):
    api, lib = carol_api
    assert gateway.refs.default_for("carol") == "carol-14000140"
    assert not lib.has("refs/carol/carol-14200080.json")

    # Setting default_ref registers the candidate (including audio) in library
    r = api.patch("/characters/carol/prefs", json=dict(default_ref="carol-14200080"))
    assert r.status_code == 200, r.text
    assert r.json()["default_ref"] == "carol-14200080"
    assert lib.has("refs/carol/carol-14200080.json")
    assert lib.path("refs/carol/carol-14200080.wav").is_file()
    assert lib.get("characters/carol.json")["default_ref"] == "carol-14200080"
    assert gateway.refs.default_for("carol") == "carol-14200080"

    # GET /models exposes both effective default_ref and prefs
    m = api.get("/models").json()
    carol_info = next(c for c in m["characters"] if c["slug"] == "carol")
    assert carol_info["default_ref"] == "carol-14200080"
    assert carol_info["prefs"]["default_ref"] == "carol-14200080"

    # Clear with null restores automatic default
    r = api.patch("/characters/carol/prefs", json=dict(default_ref=None))
    assert r.status_code == 200 and r.json()["default_ref"] is None
    assert gateway.refs.default_for("carol") == "carol-14000140"

    # Set again then clear with empty string
    assert api.patch("/characters/carol/prefs", json=dict(default_ref="carol-14300010")).status_code == 200
    r = api.patch("/characters/carol/prefs", json=dict(default_ref=""))
    assert r.status_code == 200 and r.json()["default_ref"] is None
    assert gateway.refs.default_for("carol") == "carol-14000140"

    # Missing ref -> 404
    assert api.patch("/characters/carol/prefs", json=dict(default_ref="carol-nope")).status_code == 404

    # Ref belonging to another character -> 422
    other = gateway.refs.add_upload(wav_bytes(5.0), ".wav", "hello", "ja", "custom")
    r = api.patch("/characters/carol/prefs", json=dict(default_ref=other["id"]))
    assert r.status_code == 422

    # Ref with duration outside [3, 10]s -> 422
    short_ref = gateway.refs.add_upload(wav_bytes(2.0), ".wav", "short", "ja", "carol")
    long_ref = gateway.refs.add_upload(wav_bytes(11.0), ".wav", "long", "ja", "carol")
    assert api.patch("/characters/carol/prefs", json=dict(default_ref=short_ref["id"])).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(default_ref=long_ref["id"])).status_code == 422
    assert lib.get("characters/carol.json")["default_ref"] is None


def test_character_prefs_synth_params_last_ref_and_aux_refs(carol_api):
    api, lib = carol_api

    # Partial update merges synth_params and saves last_ref_id / aux_ref_ids (deduped, empty skipped)
    r = api.patch("/characters/carol/prefs", json=dict(
        synth_params=dict(speed=1.15, fragment_interval=0.5, top_k=20, text_lang="ja"),
        last_ref_id="carol-14000140",
        aux_ref_ids=["carol-14200080", "", "carol-14200080", "carol-14300010"],
    ))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["synth_params"]["speed"] == 1.15
    assert body["synth_params"]["fragment_interval"] == 0.5
    assert body["synth_params"]["top_k"] == 20
    assert body["synth_params"]["text_lang"] == "ja"
    assert body["last_ref_id"] == "carol-14000140"
    assert body["aux_ref_ids"] == ["carol-14200080", "carol-14300010"]

    # Subsequent partial merge preserves speed/fragment_interval/text_lang and unsets top_k via null
    r = api.patch("/characters/carol/prefs", json=dict(
        synth_params=dict(top_k=None, temperature=0.8, text_split_method="cut3", sample_steps=16),
    ))
    assert r.status_code == 200, r.text
    sp = r.json()["synth_params"]
    assert (sp["speed"], sp["fragment_interval"], sp["top_k"], sp["temperature"]) == (1.15, 0.5, None, 0.8)
    assert (sp["text_split_method"], sp["sample_steps"], sp["text_lang"]) == ("cut3", 16, "ja")

    # reset_synth_params clears all synth_params
    r = api.patch("/characters/carol/prefs", json=dict(reset_synth_params=True))
    assert r.status_code == 200
    assert all(v is None for v in r.json()["synth_params"].values())
    assert r.json()["last_ref_id"] == "carol-14000140"

    # Unknown synth_params key or out-of-range value -> 422
    assert api.patch("/characters/carol/prefs", json=dict(synth_params=dict(unknown_field=1))).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(synth_params=dict(speed=5.0))).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(synth_params=dict(fragment_interval=0.0))).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(synth_params=dict(top_k=0))).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(synth_params=dict(text_lang="invalid"))).status_code == 422

    # Validation for last_ref_id and aux_ref_ids: missing -> 404, wrong char -> 422
    other = gateway.refs.add_upload(wav_bytes(4.0), ".wav", "other", "ja", "custom")
    assert api.patch("/characters/carol/prefs", json=dict(last_ref_id="nope")).status_code == 404
    assert api.patch("/characters/carol/prefs", json=dict(last_ref_id=other["id"])).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(aux_ref_ids=["nope"])).status_code == 404
    assert api.patch("/characters/carol/prefs", json=dict(aux_ref_ids=[other["id"]])).status_code == 422

    # Clearing last_ref_id and aux_ref_ids
    r = api.patch("/characters/carol/prefs", json=dict(last_ref_id=None, aux_ref_ids=[]))
    assert r.status_code == 200 and r.json()["last_ref_id"] is None and r.json()["aux_ref_ids"] == []

    # Legacy/hand-edited JSON with unknown key in prefs.synth_params is ignored on read
    doc = lib.get("characters/carol.json")
    doc["prefs"]["synth_params"] = dict(speed=1.1, legacy_ignored=999)
    lib.put("characters/carol.json", doc)
    assert api.get("/characters/carol/prefs").json()["synth_params"]["speed"] == 1.1


def test_character_prefs_patch_requires_owned_library(carol_api):
    api, lib = carol_api
    lib.info["owner"] = dict(machine_id="other-machine", name="other")
    r = api.patch("/characters/carol/prefs", json=dict(last_ref_id="carol-14000140"))
    assert r.status_code == 409 and r.json()["code"] == "library_not_owned"



def test_default_ref_rejects_rounded_boundary_and_missing_file(carol_api, tmp_path):
    """2.997s (rounds to 3.00s), 10.004s (rounds to 10.00s), and missing audio files are rejected with 422."""
    from ttsapi.refs import _index_list
    api, lib = carol_api

    def exact_wav(n_samples: int, sr: int = 16000) -> bytes:
        buf = io.BytesIO()
        sf.write(buf, np.zeros(n_samples, dtype="float32"), sr, format="WAV")
        return buf.getvalue()

    near_short = gateway.refs.add_upload(exact_wav(47952), ".wav", "2.997s", "ja", "carol")
    near_long = gateway.refs.add_upload(exact_wav(160064), ".wav", "10.004s", "ja", "carol")
    exact_min = gateway.refs.add_upload(exact_wav(48000), ".wav", "3.000s", "ja", "carol")
    exact_max = gateway.refs.add_upload(exact_wav(160000), ".wav", "10.000s", "ja", "carol")
    assert near_short["duration"] == 3.0 and near_long["duration"] == 10.0

    assert api.patch("/characters/carol/prefs", json=dict(default_ref=near_short["id"])).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(default_ref=near_long["id"])).status_code == 422
    assert api.patch("/characters/carol/prefs", json=dict(default_ref=exact_min["id"])).status_code == 200
    assert api.patch("/characters/carol/prefs", json=dict(default_ref=exact_max["id"])).status_code == 200

    # _index_list also enforces unrounded sample-count bounds (excludes 2.997s and 10.004s)
    d = tmp_path / "ds"
    (d / "audio").mkdir(parents=True)
    for name, n in (("short", 47952), ("ok", 48000), ("long", 160064)):
        (d / "audio" / f"{name}.wav").write_bytes(exact_wav(n))
    lst = d / "a.list"
    lst.write_text("\n".join(f"{d / 'audio' / f'{n}.wav'}|carol|ja|text" for n in ("short", "ok", "long")), encoding="utf-8")
    indexed = _index_list("carol", lst)
    assert list(indexed) == ["carol-ok"]

    # Missing backing audio file (JSON present, audio deleted) -> 422
    vanished = gateway.refs.add_upload(exact_wav(80000), ".wav", "5.0s", "ja", "carol")
    Path(gateway.refs.index[vanished["id"]]["path"]).unlink()
    assert api.patch("/characters/carol/prefs", json=dict(default_ref=vanished["id"])).status_code == 422


def test_bench_works_after_clearing_carol_default_ref(carol_api, monkeypatch):
    """Clearing carol's explicit default_ref does not break bench_ref() (CLI) or POST /bench."""
    from ttsapi.bench import bench_ref
    api, lib = carol_api

    assert api.patch("/characters/carol/prefs", json=dict(default_ref="carol-14200080")).status_code == 200
    assert api.patch("/characters/carol/prefs", json=dict(default_ref=None)).status_code == 200
    assert lib.get("characters/carol.json")["default_ref"] is None

    # CLI path (refs=None) and gateway path (refs=gateway.refs) both resolve automatic default
    r_cli = bench_ref()
    r_gw = bench_ref(gateway.refs)
    assert r_cli["id"] == r_gw["id"] == "carol-14000140"
    assert Path(r_cli["path"]).is_file()

    seen = []

    async def fake_run_bench(ref, engines, quick, progress):
        seen.append(ref)
        return dict(machine="mini", at="2026-11-21T00:00:00+09:00", engines={}, scorer=None)

    monkeypatch.setattr(gateway, "run_bench", fake_run_bench)
    r = api.post("/bench", json=dict(device="local", quick=True))
    assert r.status_code == 200, r.text
    assert seen and seen[0]["id"] == "carol-14000140"



def test_auto_default_ref_skips_missing_and_unrounded_boundary_files(carol_api):
    """Automatic default_for/default_or_none skips missing files and 2.997s/10.004s boundary files."""
    api, lib = carol_api

    def exact_wav(n_samples: int, sr: int = 16000) -> bytes:
        buf = io.BytesIO()
        sf.write(buf, np.zeros(n_samples, dtype="float32"), sr, format="WAV")
        return buf.getvalue()

    # Delete the closest-to-6s ref's audio file and add a 2.997s upload claiming 6.0s display duration
    Path(gateway.refs.index["carol-14000140"]["path"]).unlink()
    near_short = gateway.refs.add_upload(exact_wav(47952), ".wav", "これは短いテスト文です", "ja", "carol")
    gateway.refs.index[near_short["id"]]["duration"] = 6.0  # closer to 6.0 than carol-14200080 (5.9s)

    # Should skip both vanished carol-14000140 and 2.997s near_short, picking valid carol-14200080
    assert gateway.refs.default_for("carol") == "carol-14200080"

    # If all remaining carol refs vanish, default_or_none returns None
    for rid in ("carol-14200080", "carol-14300010"):
        Path(gateway.refs.index[rid]["path"]).unlink()
    assert gateway.refs.default_or_none("carol") is None


def test_resolve_aux_refs_rejects_unsynced_missing_file(carol_api):
    """Auxiliary ref whose metadata exists in index but audio file is missing locally returns 409."""
    api, _ = carol_api
    Path(gateway.refs.index["carol-14200080"]["path"]).unlink()

    with pytest.raises(synth.AuxRefUnavailable):
        synth.resolve_aux_refs(["carol-14200080"], "carol-14000140")

    r = api.post("/tts", json=dict(text="hi", character="carol", engine="v2pro", aux_ref_ids=["carol-14200080"]))
    assert r.status_code == 409 and r.json()["code"] == "aux_ref_unavailable"


# ---------------------------------------------------------------- 6. Review regressions (cross-client round)

def test_emotion_pick_filters_out_short_and_unreadable_refs(carol_api):
    """RefLibrary.pick(..., emotion=...) only picks readable 3-10s primary refs and raises cleanly if none."""
    api, _ = carol_api

    def exact_wav(n_samples: int, sr: int = 16000) -> bytes:
        buf = io.BytesIO()
        sf.write(buf, np.zeros(n_samples, dtype="float32"), sr, format="WAV")
        return buf.getvalue()

    short_aux = gateway.refs.add_upload(exact_wav(int(1.4 * 16000)), ".wav", "short", "ja", "carol")
    near_min = gateway.refs.add_upload(exact_wav(47952), ".wav", "2.997s", "ja", "carol")
    vanished = gateway.refs.add_upload(exact_wav(80000), ".wav", "gone", "ja", "carol")
    valid = gateway.refs.add_upload(exact_wav(81600), ".wav", "valid 5.1s", "ja", "carol")

    for r in (short_aux, near_min, vanished, valid):
        gateway.refs.set_tags(r["id"], ["sad"])
    Path(gateway.refs.index[vanished["id"]]["path"]).unlink()

    for _ in range(20):
        assert gateway.refs.pick("carol", emotion="sad")["id"] == valid["id"]

    gateway.refs.set_tags(short_aux["id"], ["aux_only"])
    with pytest.raises(KeyError, match="可用的主参考"):
        gateway.refs.pick("carol", emotion="aux_only")
    res = api.post("/tts", json=dict(text="hi", character="carol", engine="v2pro", emotion="aux_only"))
    assert res.status_code == 404 and "可用的主参考" in res.json()["detail"]


def test_cross_engine_default_remembers_latest_engine_and_falls_back(carol_api, tmp_path):
    """Setting manual default on a later engine (v4 after v2pro) persists default_engine so versions()
    recommends v4, and clearing/deleting v4's manual default falls back cleanly."""
    from ttsapi.catalog import Catalog, versions

    api, lib = carol_api
    cat = Catalog()

    def make_w(name: str) -> Path:
        p = tmp_path / "w" / name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(name.encode() * 10)
        return p

    cat.register_run("carol", "SAMPLE_DS.sp0001", dict(run_name="carol-v2p", engine="v2pro",
                                                        created="2026-11-01T00:00:00+09:00"),
                     dict(gpt=[make_w("v2p-e5.ckpt")], sovits=[make_w("v2p_e4.pth")]))
    cat.register_run("carol", "SAMPLE_DS.sp0001", dict(run_name="carol-v4", engine="v4",
                                                        created="2026-11-02T00:00:00+09:00"),
                     dict(gpt=[make_w("v4-e5.ckpt")], sovits=[make_w("v4_e2.pth")]))

    # Set manual default on v2pro first, then v4 -> v4 must become recommended
    cat.set_default("v2pro", "carol", "gpt", "v2p-e5.ckpt")
    assert lib.get("characters/carol.json")["default_engine"] == "v2pro"
    assert next(v for v in versions(cat, "carol") if v["recommended"])["engine"] == "v2pro"

    cat.set_default("v4", "carol", "gpt", "v4-e5.ckpt")
    assert lib.get("characters/carol.json")["default_engine"] == "v4"
    vs = api.get("/characters/carol/versions").json()
    assert next(v for v in vs if v["recommended"])["id"] == "v4/v4-e5.ckpt/v4_e2.pth"

    # Clearing v4 manual default clears default_engine and falls back to remaining manual default (v2pro)
    cat.set_default("v4", "carol", "gpt", None)
    assert lib.get("characters/carol.json")["default_engine"] is None
    assert next(v for v in versions(cat, "carol") if v["recommended"])["engine"] == "v2pro"

    # Deleting a manual default weight on default_engine also falls back cleanly
    cat.set_default("v4", "carol", "gpt", "v4-e5.ckpt")
    assert next(v for v in versions(cat, "carol") if v["recommended"])["engine"] == "v4"
    cat.delete_weight(cat.find("v4:v4-e5.ckpt"))
    assert lib.get("characters/carol.json")["default_engine"] is None
    assert next(v for v in versions(cat, "carol") if v["recommended"])["engine"] == "v2pro"

    # Legacy character JSON without default_engine key remains compatible
    doc = dict(lib.get("characters/carol.json"))
    doc.pop("default_engine", None)
    lib.put("characters/carol.json", doc)
    assert next(v for v in versions(cat, "carol") if v["recommended"])["engine"] == "v2pro"



