"""Independently observe a Git-held research capsule and issue bounded proof.

No original P0 Pages ZIP is needed. The same observer run's ACK artifact must
still be available (currently 90-day retention): this is not permanent offline
attestation. An injected client never issues the private proof class.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import weakref
import zipfile
import zlib

ROOT = Path(__file__).absolute().parents[2]
CAPTURE_PATH = "work/profit_1000_upgrade/candidate_natural_evidence.py"
CAPTURE_SHA = '0d4b89513e27c88a839d478305eb8f3b9fee5aead338e49b3a8262730d77f857'
WORKFLOW_PATH = ".github/workflows/research_candidate_natural_observer.yml"
WORKFLOW_NAME = "DC20 · Preserve natural candidate publication (research)"
OBSERVER_PATH = "work/profit_1000_upgrade/candidate_natural_observer.py"
WRITER_PATH = "work/profit_1000_upgrade/candidate_natural_evidence_git.py"
OBSERVER_SHA = '04d01eadab253ed2f39bc6574e34d9ab6c5cecf12c0d41acd5a10881a8a997be'
WORKFLOW_SHA = "6d9b48e1a74e8b1bca8edfb00395b125c86095df946567742b5cde73a7994b4b"
WRITER_SHA = '87c2412ba43bc74d9dd002a260b5ba575e78260c536a4aa36ebfc612167e3f8e'
JOBS = ("Validate publication evidence preservation", "Verify and preserve original publication evidence")
PREFIX = "work/profit_1000_upgrade/candidate_natural_evidence/"
SCHEMA = "dc20_independently_observed_durable_research_publication_v1"
MAX_ZIP_BYTES, MAX_EXPANDED_BYTES, MAX_MEMBERS = 96 * 1024**2, 65 * 1024**2, 170
LEGACY_OBSERVER_SHA = "d96a5c349ceea76a3fe2f74111f75bfa87a652bdb556883bf97d761bb9345774"
PRE_ELIGIBLE_OBSERVER_SHA = "245ded4b5c0ac0df3b8d07249f91078998c26184ea97ef5b815acf59f6f43f80"
PRE_ELIGIBLE_OBSERVER_BLOBS = {
    CAPTURE_PATH: "d730b2d4be8bbe92704ccbb24df0bd8ef944470e",
    OBSERVER_PATH: "04476f11d375c9554d54bc698f22d5ddac2993d1",
}
LEGACY_OBSERVER_BLOBS = {
    ".github/workflows/research_candidate_natural_forward.yml": "a9076078b15724baf31966ebb8b7e9118a7c3208",
    CAPTURE_PATH: "6b3f240d3ce79a2d8b3b23edbc3ff6487322dc14",
    OBSERVER_PATH: "fd74a5248777f25a1765bf2bf3cc755fae019484",
    WORKFLOW_PATH: "10d2870fd7a032430544ca111821b36bd78df28a",
}


HISTORICAL_OBSERVER_PROFILE = ('4a2372ae03b64239d4924c1159d0f31114c34da22556ed213ca38faf6f627e68',
 {'work/profit_1000_upgrade/candidate_natural_evidence.py': 'c31a3ce6979de8fe2b105ebaa841df1e5c44eb8b',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '48ac8c1afe11d83a6cb972bb414dcde1e10bda05',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'c69bd32b0c799fd3f3b64d1d37e44f88a93dbd10'})
HISTORICAL_OBSERVER_WRITER_SHA = 'e876d5865d72e8dddef1e920a68dfdf9d24e26d7b647b96672a7ff89c6358a76'
HISTORICAL_OBSERVER_WRITER_BLOB = 'c69bd32b0c799fd3f3b64d1d37e44f88a93dbd10'

def require(ok, reason):
    if not ok: raise ValueError(reason)


def sha(raw): return hashlib.sha256(raw).hexdigest()


_p = ROOT / CAPTURE_PATH
require(_p.is_file() and _p.stat().st_nlink == 1 and not any(p.is_symlink() for p in (_p, *_p.parents))
    and sha(_p.read_bytes()) == CAPTURE_SHA, "FROZEN_EVIDENCE_CAPTURE_REQUIRED")
from work.profit_1000_upgrade import candidate_natural_evidence as capture
gh, publication = capture.gh, capture.publication
SELF_SHA = sha(gh.read(Path(__file__).absolute())[0])


def code_guard():
    require(Path(capture.__file__).absolute() == ROOT / CAPTURE_PATH, "EXACT_CAPTURE_IMPORT_ORIGIN_REQUIRED")
    local, state = publication.code_guard()
    states = []
    for relative, expected in ((CAPTURE_PATH, CAPTURE_SHA), (OBSERVER_PATH, OBSERVER_SHA),
            (WORKFLOW_PATH, WORKFLOW_SHA), (WRITER_PATH, WRITER_SHA)):
        require(expected != "0" * 64, "OBSERVER_REGISTRATION_NOT_ACTIVE")
        raw, identity = gh.read(ROOT / relative)
        require(sha(raw) == expected, "OBSERVER_CODE_OR_POLICY_CHANGED")
        local[relative] = raw; states.append(identity)
    own, own_id = gh.read(Path(__file__).absolute())
    require(sha(own) == SELF_SHA, "PUBLICATION_ISSUER_CODE_CHANGED")
    return local, (state, tuple(states), own_id, capture.code_guard())


def _run(run, registration, run_id):
    require(type(registration.get("id")) is int and registration["id"] > 0
        and registration.get("path") == WORKFLOW_PATH and registration.get("name") == WORKFLOW_NAME
        and registration.get("state") == "active", "REGISTERED_OBSERVER_WORKFLOW_REQUIRED")
    require(type(run.get("id")) is int and run["id"] == int(run_id)
        and type(run.get("workflow_id")) is int and run["workflow_id"] == registration["id"]
        and run.get("path") == WORKFLOW_PATH and run.get("name") == WORKFLOW_NAME
        and run.get("head_branch") == "main" and type(run.get("run_attempt")) is int and run["run_attempt"] == 1
        and run.get("status") == "completed" and run.get("conclusion") in ("success", "failure")
        and run.get("event") in ("workflow_run", "workflow_dispatch")
        and run.get("repository", {}).get("full_name") == gh.REPOSITORY
        and run.get("head_repository", {}).get("full_name") == gh.REPOSITORY,
        "SUCCESSFUL_FIRST_MAIN_OBSERVER_REQUIRED")
    gh.exact_sha(run.get("head_sha"), 40)
    require(gh.utc(run.get("created_at")) <= gh.utc(run.get("run_started_at")) <= gh.utc(run.get("updated_at")),
        "OBSERVER_RUN_TIME_INVALID")


def observer_tail_failure_only(job):
    """A complete same-run ACK is still mandatory; this grants no authority.

    Failure of computation, immutable append, or untouched-files validation
    remains fatal. Only the redundant artifact/post-checkout tail can fail.
    """
    steps = job.get("steps")
    require(type(steps) is list and all(type(x) is dict and type(x.get("number")) is int
        and x["number"] > 0 and type(x.get("name")) is str and x.get("status") == "completed" for x in steps)
        and len({x["name"] for x in steps}) == len(steps)
        and len({x["number"] for x in steps}) == len(steps), "OBSERVER_COMPLETE_STEPS_REQUIRED")
    by_name = {x["name"]: x for x in steps}
    core = ("Checkout exact validated code without persisted credentials", "Python pinned runtime",
        "Install hash-locked runtime", "Verify original publication and append isolated evidence capsule",
        "Check formal files remain untouched")
    tail = {"Retain capsule and non-authoritative Git acknowledgement",
        "Post Checkout exact validated code without persisted credentials", "Post Python pinned runtime"}
    require(all(by_name.get(name, {}).get("conclusion") == "success" for name in core),
        "OBSERVER_CORE_STEPS_NOT_SUCCESSFUL")
    failed = [x for x in steps if x.get("conclusion") == "failure"]
    require(failed and all(x["name"] in tail for x in failed)
        and all(x.get("conclusion") in ("success", "skipped", "failure") for x in steps)
        and all(x["number"] > max(by_name[n]["number"] for n in core) for x in failed),
        "OBSERVER_ONLY_VERIFIED_TAIL_MAY_FAIL")
    require("Retain capsule and non-authoritative Git acknowledgement" in by_name,
        "OBSERVER_ARTIFACT_STEP_REQUIRED")


def _jobs(document, run):
    jobs = document.get("jobs")
    require(type(jobs) is list and type(document.get("total_count")) is int and document["total_count"] == len(jobs) == 2,
        "EXACT_OBSERVER_JOB_PAIR_REQUIRED")
    found, ids = {}, set()
    for job in jobs:
        require(type(job) is dict and type(job.get("id")) is int and job["id"] > 0 and job["id"] not in ids
            and type(job.get("run_id")) is int and job["run_id"] == run["id"]
            and job.get("name") in JOBS and job["name"] not in found
            and job.get("status") == "completed" and (job.get("conclusion") == "success"
                or (run.get("conclusion") == "failure" and job.get("name") == JOBS[1]
                    and job.get("conclusion") == "failure")), "OBSERVER_JOB_NOT_SUCCESSFUL")
        if job.get("conclusion") == "failure":
            observer_tail_failure_only(job)
        require(gh.utc(run["run_started_at"]) <= gh.utc(job.get("started_at")) <= gh.utc(job.get("completed_at"))
            <= gh.utc(run["updated_at"]), "OBSERVER_JOB_TIME_INVALID")
        found[job["name"]] = {k: job[k] for k in ("id", "run_id", "name", "status", "conclusion", "started_at", "completed_at")}
        ids.add(job["id"])
    ordered = [found[name] for name in JOBS]
    require((run.get("conclusion") == "success" and all(j["conclusion"] == "success" for j in ordered))
        or (run.get("conclusion") == "failure" and ordered[0]["conclusion"] == "success"
            and ordered[1]["conclusion"] == "failure"), "OBSERVER_RUN_AND_JOB_OUTCOMES_DISAGREE")
    require(gh.utc(ordered[0]["completed_at"]) <= gh.utc(ordered[1]["started_at"]), "OBSERVER_VALIDATION_MUST_PRECEDE_CAPTURE")
    return ordered


def _artifact(document, run):
    entries = document.get("artifacts")
    require(type(entries) is list and type(document.get("total_count")) is int and document["total_count"] == len(entries) <= 100
        and all(type(e) is dict for e in entries), "COMPLETE_OBSERVER_ARTIFACT_LIST_REQUIRED")
    chosen = [a for a in entries if a.get("name") == f"dc20-candidate-observer-{run['id']}-1"]
    require(len(chosen) == 1, "UNIQUE_SAME_OBSERVER_ARTIFACT_REQUIRED")
    a = chosen[0]; origin = a.get("workflow_run", {})
    require(type(a.get("id")) is int and a["id"] > 0 and a.get("expired") is False
        and type(a.get("size_in_bytes")) is int and 0 < a["size_in_bytes"] <= MAX_ZIP_BYTES
        and type(origin.get("id")) is int and origin["id"] == run["id"]
        and origin.get("head_branch") == "main" and origin.get("head_sha") == run["head_sha"], "UNEXPIRED_SAME_RUN_ACK_REQUIRED")
    require(type(a.get("digest")) is str and a["digest"].startswith("sha256:"), "EXTERNAL_OBSERVER_ARCHIVE_DIGEST_REQUIRED")
    gh.exact_sha(a["digest"][7:])
    require(gh.utc(run["run_started_at"]) <= gh.utc(a.get("created_at")) <= gh.utc(a.get("updated_at")) <= gh.utc(run["updated_at"]),
        "OBSERVER_ARTIFACT_TIME_INVALID")
    return {k: a[k] for k in ("id", "name", "size_in_bytes", "digest", "expired", "created_at", "updated_at")}


def read_observer_archive(raw):
    """Read only a rootless or one exact observer root; never scan for evidence."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_ZIP_BYTES, "OBSERVER_ARCHIVE_SIZE_LIMIT")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries, directories, total = {}, set(), 0
            infos = archive.infolist()
            require(0 < len(infos) <= MAX_MEMBERS + gh.adapter.suspension_registry.MAX_FILES + 2, "OBSERVER_ARCHIVE_MEMBER_LIMIT")
            for info in infos:
                name = gh.relative(info.filename[:-1] if info.is_dir() else info.filename)
                require(name not in entries and name not in directories and not info.flag_bits & 1, "DUPLICATE_OR_ENCRYPTED_OBSERVER_MEMBER")
                mode = (info.external_attr >> 16) & 0o170000
                require(mode in ((0, stat.S_IFDIR) if info.is_dir() else (0, stat.S_IFREG)), "REGULAR_OBSERVER_MEMBERS_ONLY")
                require(0 <= info.file_size <= capture.MAX_FILE_BYTES, "OBSERVER_MEMBER_SIZE_LIMIT")
                total += info.file_size
                require(total <= MAX_EXPANDED_BYTES, "OBSERVER_EXPANSION_LIMIT")
                if info.is_dir(): directories.add(name)
                else: entries[name] = info
            roots = {p.split("/", 1)[0] for p in (*entries, *directories) if p.startswith("dc20-candidate-observer-")}
            require(len(roots) <= 1, "ONE_OBSERVER_ARCHIVE_ROOT_REQUIRED")
            root = next(iter(roots)) + "/" if roots else ""
            require(not root or re.fullmatch(r"dc20-candidate-observer-[A-Za-z0-9_-]+/", root), "EXACT_OBSERVER_ROOT_REQUIRED")
            normalized = {}
            for name, info in entries.items():
                require(name.startswith(root), "MIXED_OBSERVER_ROOTS")
                relative = name[len(root):]
                require(relative in ("publication.json", "context.json", "capture.json", "capsule/manifest.json")
                    or re.fullmatch(r"capsule/bodies/[0-9a-f]{64}\.bin", relative), "UNKNOWN_OBSERVER_MEMBER_NOT_READ")
                require(relative not in normalized, "DUPLICATE_NORMALIZED_OBSERVER_MEMBER")
                normalized[relative] = info
            allowed_dirs = {root[:-1]} if root else set()
            allowed_dirs |= {root + "capsule", root + "capsule/bodies"}
            require(directories <= allowed_dirs, "UNKNOWN_OBSERVER_DIRECTORY_NOT_READ")
            require(not any(str(parent) in entries for name in entries for parent in PurePosixPath(name).parents if str(parent) != "."),
                "OBSERVER_FILE_DIRECTORY_CONFLICT")
            require({"publication.json", "context.json", "capture.json", "capsule/manifest.json"} <= set(normalized),
                "COMPLETE_OBSERVER_OUTPUT_REQUIRED")
            manifest_raw = archive.read(normalized["capsule/manifest.json"])
            preview = capture._safe_body(manifest_raw)
            require(len(infos) <= MAX_MEMBERS + capture._registry_allowance(preview), "OBSERVER_ARCHIVE_MEMBER_LIMIT")
            require(type(preview.get("files")) is list and len(preview["files"]) < capture._file_limit(preview),
                "BOUNDED_ORIGINAL_CAPSULE_INDEX_REQUIRED")
            indexed = set()
            for binding in preview["files"]:
                require(type(binding) is dict and binding.get("path") == "bodies/" + gh.exact_sha(binding.get("sha256")) + ".bin"
                    and binding["path"] not in indexed, "EXACT_CAPSULE_MEMBER_INDEX_REQUIRED")
                indexed.add(binding["path"])
            require(set(normalized) == {"publication.json", "context.json", "capture.json", "capsule/manifest.json"}
                | {"capsule/"+p for p in indexed}, "UNREGISTERED_HASH_BODY_NOT_READ")
            result = {"capsule/manifest.json": manifest_raw}
            for path, info in normalized.items():
                if path == "capsule/manifest.json": continue
                raw_body = archive.read(info)
                require(len(raw_body) == info.file_size, "OBSERVER_ARCHIVE_BODY_CHANGED")
                capture._safe_body(raw_body)
                result[path] = raw_body
            return result
    except (zipfile.BadZipFile, RuntimeError, OSError, EOFError, zlib.error):
        raise ValueError("INVALID_OBSERVER_ARCHIVE") from None


PRE_BOUNDARY_OBSERVER_PROFILE = ('7ffd3826814b64b36903e646b684a2ced28c0a2ce2fa97bacf0ebfca2e5355d2', {'work/profit_1000_upgrade/candidate_natural_p0_github.py': '46cbb2a01a5535e7b817b400e250c5292454faca', 'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '4fef6088fbe25cdfad6e6d19243eed375c27d1da', 'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': 'aec9f7eda757e6ab784e9d591da41f7abc43819d', 'work/profit_1000_upgrade/candidate_natural_workflow.py': '72ad86bc59d63d2b6272a75f7c0c147d0ec74609', '.github/workflows/research_candidate_natural_forward.yml': 'e35031a9c899cfe68260bddaccd4c7cfe7adb6e8', 'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136', 'work/profit_1000_upgrade/candidate_natural_forward.py': '15ad20fa489eccf86be313478760b4ff3f776721', 'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '2c21163392acabaaf6c1f2919a0454df48223b4d', 'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0', 'work/profit_1000_upgrade/candidate_eligible_forward.py': '8d77cbf477ddf96ec9ecde03e4f14d16b3c2bbbe', 'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '7072d235220ecdfa139cd030c147ba5328694dde', 'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273', 'work/profit_1000_upgrade/candidate_snapshot_versions.py': '0aee931fea4fbf66631c3963dac6cc88c9c66c9d', 'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'f45464afe541c80b9c3c632bfd4519069a0845b4', 'work/profit_1000_upgrade/candidate_d_source_adapter.py': '838f8b10958fdcad09b896c5e75d7f635ccf281d', 'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c', 'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe', 'scripts/publish_primary_three_rank.py': 'a9e4a67d2458309d0faed75f04dafc913a8b68ea', 'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe', 'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04', 'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7', 'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f', 'work/profit_1000_upgrade/candidate_natural_evidence.py': '5c15bbb52f031975de978f2862c4d18e916fa105', 'work/profit_1000_upgrade/candidate_natural_observer.py': '71d77fd770a9e436f97ec294fb27cb25fc7cbd25', '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130', 'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'a6eb77d005f282afc768d6299f5bb61d01570a89'})

PRE_CONTINUATION_OBSERVER_PROFILE = ('df6dc5c44116c037e46f48a3e0dc3a2ca2e2b12e95905038ca1f3a593b25cbae', {'work/profit_1000_upgrade/candidate_natural_evidence.py': '8d1e1522e895b0772f8122fb0d1361657a2143f7', 'work/profit_1000_upgrade/candidate_natural_observer.py': 'b9b96bd75e3900dd9648885053355763457fdd2c'})


PRE_CONTROLLED_OBSERVER_PROFILE = ('0dfb050f23222eadfbd1eee19a39ca52f46a74a0178d3e12f21ca5365f00196b', {'work/profit_1000_upgrade/candidate_natural_p0_github.py': '2f433fa22251a3712c83bbfc6770746a7d89b550', 'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '4fef6088fbe25cdfad6e6d19243eed375c27d1da', 'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': 'aec9f7eda757e6ab784e9d591da41f7abc43819d', 'work/profit_1000_upgrade/candidate_natural_workflow.py': '1c3b7a44fdea71e6dfa362e70b91ce63166cd125', '.github/workflows/research_candidate_natural_forward.yml': 'e35031a9c899cfe68260bddaccd4c7cfe7adb6e8', 'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136', 'work/profit_1000_upgrade/candidate_natural_forward.py': '1952b8d3478f5d9f1d2a08e0125af337edcbacfe', 'work/profit_1000_upgrade/candidate_natural_forward_registration.json': 'aa7153d610791583e412bf38c30609b92fe0d682', 'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0', 'work/profit_1000_upgrade/candidate_eligible_forward.py': '7f0172e742a63185f1d2643746c0bd9469c3da69', 'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '0982d8c7af52359165e259fd0e4748896d3fd6df', 'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273', 'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'b3362b2a10113b545b93aa53ed5c1e5a9c46e534', 'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'ae71bcdde038132939160f9c0720186f14f90f08', 'work/profit_1000_upgrade/candidate_d_source_adapter.py': 'dcae72da6b8ac93060a487470f6b648780e6ef1d', 'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c', 'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe', 'scripts/publish_primary_three_rank.py': '54cc956de2996663b170ed6e09ce9fef812e2221', 'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe', 'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04', 'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7', 'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f', 'work/profit_1000_upgrade/candidate_natural_evidence.py': '1f58a415b43f97b60344c745ffcc6e712efa3c6a', 'work/profit_1000_upgrade/candidate_natural_observer.py': 'f586e37a4844168ae48a92459b897abb2e85cd0a', '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130', 'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'a6eb77d005f282afc768d6299f5bb61d01570a89'})

PRE_HARDENING_OBSERVER_PROFILE = ('e12088cf9eec97d91af4c6e731ffabb4845342fe3d44f7ec6abe2e7130876db5',
 {'.github/workflows/research_candidate_natural_forward.yml': 'e35031a9c899cfe68260bddaccd4c7cfe7adb6e8',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/publish_primary_three_rank.py': '54cc956de2996663b170ed6e09ce9fef812e2221',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': 'dcae72da6b8ac93060a487470f6b648780e6ef1d',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '7f0172e742a63185f1d2643746c0bd9469c3da69',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '0982d8c7af52359165e259fd0e4748896d3fd6df',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': '4483198de5204d757973b24c87c90534b059477f',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': '5addcaae208374074ea4a12e59d062c418d4235e',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'a6eb77d005f282afc768d6299f5bb61d01570a89',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '1952b8d3478f5d9f1d2a08e0125af337edcbacfe',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': 'aa7153d610791583e412bf38c30609b92fe0d682',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '345c8b040a0c31002041ec23b9d056a04c6d1c1a',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '53c53006c6f11e0d39a934704b5e5d43bb54927f',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': '8aa3e64b65707681f49a1dbf01316307ea7de5e5',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '893c8861a6f552581f2b349aee79a848566d031a',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': 'aec9f7eda757e6ab784e9d591da41f7abc43819d',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'b3362b2a10113b545b93aa53ed5c1e5a9c46e534'})

PRE_NEXT_DAY_OBSERVER_PROFILE = ('6507ea37a62e6b17c3292708e6832038ad9f282323baec379c3976d3146bf27d',
 {'.github/workflows/research_candidate_natural_forward.yml': 'e35031a9c899cfe68260bddaccd4c7cfe7adb6e8',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/publish_primary_three_rank.py': '54cc956de2996663b170ed6e09ce9fef812e2221',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': 'dcae72da6b8ac93060a487470f6b648780e6ef1d',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '7f0172e742a63185f1d2643746c0bd9469c3da69',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '0982d8c7af52359165e259fd0e4748896d3fd6df',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'c83784a021e8b6631568d5037c08eeb1ec381ab1',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': 'b460602e619e772e11764e5947cc8b7a06c37a3e',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'a6eb77d005f282afc768d6299f5bb61d01570a89',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '1952b8d3478f5d9f1d2a08e0125af337edcbacfe',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': 'aa7153d610791583e412bf38c30609b92fe0d682',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '522174c0153b20e515834222a055368d1e42270e',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': 'd94680bc51480932d06502fe8a7cc6e28394a851',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': '223620fcd1d5748c1f1dea0e27c878e1385e62cf',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '3b52a3e02426d199c152b249c5aebbc87ade79b1',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'b3362b2a10113b545b93aa53ed5c1e5a9c46e534'})

PRE_SUSPENSION_OBSERVER_PROFILE = ('178b42437200e3b4351dbc08e0c9b5af454cd543d0caf7ababbc0f022ff52844',
 {'.github/workflows/research_candidate_natural_forward.yml': 'e35031a9c899cfe68260bddaccd4c7cfe7adb6e8',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/publish_primary_three_rank.py': '54cc956de2996663b170ed6e09ce9fef812e2221',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': 'dcae72da6b8ac93060a487470f6b648780e6ef1d',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '7f0172e742a63185f1d2643746c0bd9469c3da69',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '0982d8c7af52359165e259fd0e4748896d3fd6df',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'd819618d3dc12123cf2bc0003203c87af1fd23b6',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': 'a64edf4f6bd70fc45ad55d2b81427dbdeab0fd15',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'a6eb77d005f282afc768d6299f5bb61d01570a89',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '1952b8d3478f5d9f1d2a08e0125af337edcbacfe',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': 'aa7153d610791583e412bf38c30609b92fe0d682',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '16659894cbb187a157c28b7e876775a2cbb5b0ab',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '2b18dddacd116e63511835ed582d77d2120dabee',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': 'dc022607f04a98d110a8c830ccd1678486a2b0f7',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '0c0edd9f37567dd289128d49ef9054672c4bda40',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'b3362b2a10113b545b93aa53ed5c1e5a9c46e534'})

PRE_RELIABILITY_OBSERVER_PROFILE = ('d879dffd4c29646c8b7f654321490d8dc87331e0a973bdad99e10c566b79f337',
 {'.github/workflows/research_candidate_natural_forward.yml': 'e35031a9c899cfe68260bddaccd4c7cfe7adb6e8',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/publish_primary_three_rank.py': '54cc956de2996663b170ed6e09ce9fef812e2221',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': 'dcae72da6b8ac93060a487470f6b648780e6ef1d',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '7f0172e742a63185f1d2643746c0bd9469c3da69',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '0982d8c7af52359165e259fd0e4748896d3fd6df',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'd524f58f358dd63f5e9296a47939902632dc4d90',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': '23be68d9c1a64c6f0737fb95cdfc4142f1423697',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'a6eb77d005f282afc768d6299f5bb61d01570a89',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '1952b8d3478f5d9f1d2a08e0125af337edcbacfe',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': 'aa7153d610791583e412bf38c30609b92fe0d682',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': 'ca979ed151316af4bddb0edab9d87fd7a3edb2b3',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '5ba4ec8a33cce189ee99e9dc436f429ed792a123',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': '4b147b2ab8ec1d3c5ad5244c492cb5c8b1c0c92c',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': 'f6806b270bf1c4b9ac55555bd7c324054e5b1ae4',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'b3362b2a10113b545b93aa53ed5c1e5a9c46e534'})

D11_OBSERVER_PROFILE = (
    '5cc7884b8af3303edc11d1597f0a33b51908398c1e7ff1c0f37047b61f15c9ed',
    {
        CAPTURE_PATH: '4c198901a79c90d48ebace404eedfb821c6d3b77',
        OBSERVER_PATH: 'fdb02fb4a8ee0a15d92e21775fac748a8460a08b',
        WORKFLOW_PATH: 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
        WRITER_PATH: 'b6676d6c500fab8a721848de70ce2adcac91e920',
    },
)


PRE_UI_OBSERVER_PROFILE = ('55ca10c69c1910fe80ac0c51f77aa9195e551869a0804424534bd1b9a8c179c7',
 {'.github/workflows/research_candidate_natural_forward.yml': 'ba3f91743a26ae9bd7946e8de3f88f65b19db339',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'd15a1d6651751b2011466a84000d7079d48825f3',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': 'ffbf8aea207e5cc951e76fe7d0d1621b220ef058',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '216435a40c4f3a2e28daea03d70487b8037e9bb1',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': 'ad7366f27ff27890b43a20afd573a40534ac3077',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': '82ebcd2679c29c9f6a6ee52c16b549a300dea3b5',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '3a888d78055379a2d06c9fadeb5a9d81d9623a63',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e'})


PRE_DETAIL_OBSERVER_PROFILE = ('fbc1aa8ef64b7ba3df007d7db8a87dabe2c40ddc1fd58c45ae0d65989b5714b2',
 {'.github/workflows/research_candidate_natural_forward.yml': 'ba3f91743a26ae9bd7946e8de3f88f65b19db339',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': '2ff22d5b056e6220bf890ded2677a9cdf20d52a8',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': '0d156438f972d7a69546978238951b1d782c934b',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '4a35f93bc47cfa42ab2fec56e3d21a75de4e5728',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': 'd45097a008d033654baaf09046d3864ab7332369',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': 'ab8caedf1b90a2bcc585e2313ec11b7d93954ad6',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '36f656ea454988c2f0a6582d7b389f9e840e4a6c',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e'})


PRE_PAGES_OBSERVER_PROFILE = ('a37705ad3fa111f263f72ac8d6ad15595c8dc5a48bc08714400694695d2554f0',
 {'.github/workflows/research_candidate_natural_forward.yml': 'ba3f91743a26ae9bd7946e8de3f88f65b19db339',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'bea175d99f6a6a2bcb399056e7ab35430a352134',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': 'b6eb722b67fe6dd092525cfe3382d4b7881a4f8f',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '3511d88764eaaa0522dc0315ff3ab2afeb2c02bc',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '44aeff34f6f52f05075e3ffb2df7864f3f10fe90',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': '07ef8193457ab78a88c0978b6f16ee96b8f3025f',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '61348161e14f4860b942651e909eb0afc67879c9',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e'})


PRE_READINESS_OBSERVER_PROFILE = ('169804ab105c75172afce737452e9a17fe9858d717e2b12cb396613ceada33a2',
 {'.github/workflows/research_candidate_natural_forward.yml': 'ba3f91743a26ae9bd7946e8de3f88f65b19db339',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': '738498c155049f1b3abe7e3056bde62aa1afe4f7',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': 'b60f897bc45666411d44ffa41319f8f8cf9da82a',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '037af155ba51381824645b8664b12fa97d631316',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': 'e9c54fa5120a867cfe1bed72b2fbbe7cfbf1c1d4',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': '778f54ec58895ca0e536cba676f42347bc4b03fb',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '2a8c7fb12e9115410b9d6836bce4826a9c8c8bf9',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e'})


PRE_RANK_LEDGER_OBSERVER_PROFILE = ('e285a47db5e3d7fc5ae8f7dea12741bd9a8d092ff2c2a120592ea7f7c42ba298',
 {'.github/workflows/research_candidate_natural_forward.yml': 'cf76a94754adc75d9dfe6aa29a801c473c905b58',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': '71a9e035d5f8b75c6416141d5b45ceb2b8158cb8',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': '45b871e441d499dc3d95006730f9a9361cdac497',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '7304f9c6557efcdf3b2e6bc4abad371335e60e41',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': 'dbc814e2520ef9275d54dfeea38d1741adc4be4b',
  'work/profit_1000_upgrade/candidate_natural_p0_github.py': '2077096c93a38639b4bb184f728a8172f46a6bc9',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '0dc29fb01a2106165ed9f18cf6d7fc5b373c85ff',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e'})


PRE_PATH_QUERY_OBSERVER_PROFILE = ('9bb2acfe1e58a7d850a05169a94162e640fac54859237d235c9ae994917c92bc', {'work/profit_1000_upgrade/candidate_natural_p0_github.py': 'a42ec38ba346aa9f9e80ffae0778036a4f2ef466', 'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '3d6c4d156e9817cdf2770954bebe78370f878a8e', 'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f', 'work/profit_1000_upgrade/candidate_natural_workflow.py': '1aa3c66ab0c4d143a1082cd5325006f937949c29', '.github/workflows/research_candidate_natural_forward.yml': 'cf76a94754adc75d9dfe6aa29a801c473c905b58', 'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136', 'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648', 'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219', 'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0', 'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0', 'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12', 'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273', 'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e', 'work/profit_1000_upgrade/candidate_legacy_workflow.py': '2d07aa2963e637a5b5e8c7384cd73165da9d4b17', 'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7', 'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a', 'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c', 'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe', 'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8', 'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe', 'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04', 'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7', 'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f', 'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8', 'work/profit_1000_upgrade/candidate_natural_evidence.py': '0578914213fdc20ca078ba772d3e2a868fba28a1', 'work/profit_1000_upgrade/candidate_natural_observer.py': '40739af9709b6e015169547fa6299f836235e316', '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130', 'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920'})

PRE_PAGES_QUEUE_OBSERVER_PROFILE = ('7392a02498421f24cf5503262427833f862e348f170d85c6bd569fc4f79dec2d',
 {'work/profit_1000_upgrade/candidate_natural_p0_github.py': '204b2c1cecbaea9eb21cf45ab68a883bd00c0a6b',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '3d6c4d156e9817cdf2770954bebe78370f878a8e',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '56f843022f7cfd29f69f166d80ee7720773558a4',
  '.github/workflows/research_candidate_natural_forward.yml': 'cf76a94754adc75d9dfe6aa29a801c473c905b58',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'af5c9966d5e432cbbd556d94f589940d80c2bb25',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': '948e7a5833dd4d8e51176ab1547a9f135c055816',
  'work/profit_1000_upgrade/candidate_natural_observer.py': 'e5ca637c91b167096a9c355d03c77f487006e480',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920'})

PRE_SCHEDULE_OBSERVER_PROFILE = ('4cfbc8fb9d3e5d0b8b5d0f929a9591d02028e3f4905932bf604d7e4faec60123',
 {'work/profit_1000_upgrade/candidate_natural_p0_github.py': 'a5cd24f238101d44bd9ed1ed31c19aca0e182a8a',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '5fa5f1b62848208fd6028654a980504adcbb80e3',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': '71bbfeafb33fcb600ef7f2fe64de2a12e386792b',
  '.github/workflows/research_candidate_natural_forward.yml': 'cf76a94754adc75d9dfe6aa29a801c473c905b58',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'a460b3f9c2148dd5320a1898565156f0460fe01b',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': 'cbb40a8c1c5af9e036375ad9b10cf6c2416fba2a',
  'work/profit_1000_upgrade/candidate_natural_observer.py': '2c386554dddc1dd67cb4046c05390d1cbba96dc8',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920'})


PRE_CALENDAR_OBSERVER_PROFILE = ('4ca7038f2ad4f08e2392fa101d4649ae115d7a7c922a71872fad85e7d4faca8e',
 {'work/profit_1000_upgrade/candidate_natural_p0_github.py': 'a59896832ca0ea30694e04a21dafa9bb622f0300',
  'work/profit_1000_upgrade/candidate_natural_p0_continuation.py': '56642d455b181664118fb12ca4c765e3baabfa35',
  'work/profit_1000_upgrade/candidate_p0_generation_artifact.py': '9b5a1b9f20f284a4881595bfcc791a4633ed677f',
  'work/profit_1000_upgrade/candidate_natural_workflow.py': 'fa6c7a93015593c3a33e2d3ce12be5b3dcd48931',
  '.github/workflows/research_candidate_natural_forward.yml': 'cf76a94754adc75d9dfe6aa29a801c473c905b58',
  'requirements-dev.lock': '892183b9e5c4ed2e1c1899589b8793f556b32136',
  'work/profit_1000_upgrade/candidate_natural_forward.py': '93d685b99cb0e94a78ab47dd2d055ad571b21648',
  'work/profit_1000_upgrade/candidate_natural_forward_registration.json': '5a81dad5e229b0c19d744ece4b984acf1db3a219',
  'work/profit_1000_upgrade/candidate_natural_model/evaluation.json': '2546af3bfab7ece915d43c86ffa5779b3e19e2a0',
  'work/profit_1000_upgrade/candidate_eligible_forward.py': '5c64354ec32d9cf55a1b90f0e430b388eceea7c0',
  'work/profit_1000_upgrade/candidate_eligible_forward_registration.json': '9affd7b1ec43f11ea4b760df0a6f233fddb95b12',
  'work/profit_1000_upgrade/candidate_eligible_pool.py': '3855dbedf6e4b6c85454c50d95a22cc128d52273',
  'work/profit_1000_upgrade/candidate_snapshot_versions.py': 'd33896a270c9359fc4fa00dc192005906903061e',
  'work/profit_1000_upgrade/candidate_legacy_workflow.py': 'af40792e034d8e1ff7d5298fc2ba5103ddcf33e6',
  'scripts/candidate_runtime_preflight.py': 'dfa65d534b65a3b9f00d7dfff2f6c5c0fee281d7',
  'work/profit_1000_upgrade/candidate_d_source_adapter.py': '13efdec85080f2a5ae25a98ab0251a24ee613f3a',
  'work/profit_1000_upgrade/candidate_forward_predict.py': 'e69a1792ca8c35cd73deffac53f772d47bcb432c',
  'forward/storage.py': '7e622895c32455123d71244ae491a7302b9b2abe',
  'scripts/publish_primary_three_rank.py': '2a730786322ffa4d697804c9d17f5c55d3c5a0a8',
  'work/profit_1000_upgrade/candidate_d_feature_projection.py': '0e11d8291ef7fde857ea3dd0afb1aadd7f277dbe',
  'work/profit_1000_upgrade/candidate_live_feature_math.py': '4c38f38adae98d8f3a8a9eb4bd0c72b0e2bd5e04',
  'src/top10decision/decision/d_close_features.py': 'caf8bb44beb93f2d78f9e24af706bbf0b1157ee7',
  'src/top10decision/decision/three_rank.py': 'cf18b86656e71eff5a38e0e57d35494db172528f',
  'src/top10decision/decision/suspension_evidence_registry.py': 'ff88c1442dee7586adb14e6d00047408aeac53f8',
  'work/profit_1000_upgrade/candidate_natural_evidence.py': '7bf944a4908dc943bd9d79d0d7248dc50e974bb9',
  'work/profit_1000_upgrade/candidate_natural_observer.py': 'fd03f8a344fbf56904573117b118bd4123d5b3bd',
  '.github/workflows/research_candidate_natural_observer.yml': 'bed0f4ffccc979e2f8a18bb8f9f96e2234971130',
  'work/profit_1000_upgrade/candidate_natural_evidence_git.py': 'b6676d6c500fab8a721848de70ce2adcac91e920'})


def _observer_profile(manifest):
    contract = (manifest.get("capture_code_sha256"), manifest.get("publication_verifier_sha256"))
    require(contract in capture.capture_contracts(), "EXACT_CAPTURE_PROFILE_REQUIRED")
    if contract == capture.PRE_CALENDAR_CAPTURE_CONTRACT:
        require("20261222" <= gh.date(manifest.get("signal_date")) <= "20261225", "PRE_CALENDAR_OBSERVER_DATE_CHANGED")
        return PRE_CALENDAR_OBSERVER_PROFILE
    if contract == capture.PRE_SCHEDULE_CAPTURE_CONTRACT:
        require("20261214" <= gh.date(manifest.get("signal_date")) <= "20261221", "PRE_SCHEDULE_OBSERVER_DATE_CHANGED")
        return PRE_SCHEDULE_OBSERVER_PROFILE
    if contract == capture.PRE_PAGES_QUEUE_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) == "20261211", "PRE_PAGES_QUEUE_OBSERVER_DATE_CHANGED")
        return PRE_PAGES_QUEUE_OBSERVER_PROFILE
    if contract == capture.PRE_PATH_QUERY_CAPTURE_CONTRACT:
        require("20261125" <= gh.date(manifest.get("signal_date")) <= "20261210", "PRE_PATH_QUERY_OBSERVER_DATE_CHANGED")
        return PRE_PATH_QUERY_OBSERVER_PROFILE
    if contract == capture.PRE_RANK_LEDGER_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) == "20261124", "PRE_RANK_LEDGER_OBSERVER_DATE_CHANGED")
        return PRE_RANK_LEDGER_OBSERVER_PROFILE
    if contract == capture.PRE_READINESS_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) == "20261124", "PRE_READINESS_OBSERVER_DATE_CHANGED")
        return PRE_READINESS_OBSERVER_PROFILE
    if contract == capture.PRE_PAGES_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261123", "PRE_PAGES_OBSERVER_DATE_CHANGED")
        return PRE_PAGES_OBSERVER_PROFILE
    if contract == capture.PRE_DETAIL_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261119", "PRE_DETAIL_OBSERVER_DATE_CHANGED")
        return PRE_DETAIL_OBSERVER_PROFILE
    if contract == capture.PRE_UI_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261118", "PRE_UI_OBSERVER_DATE_CHANGED")
        return PRE_UI_OBSERVER_PROFILE
    if contract == capture.D11_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) == "20261111", "D11_OBSERVER_DATE_CHANGED")
        return D11_OBSERVER_PROFILE
    if contract == capture.PRE_RELIABILITY_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261110", "PRE_RELIABILITY_OBSERVER_DATE_CHANGED")
        return PRE_RELIABILITY_OBSERVER_PROFILE
    if contract == capture.PRE_SUSPENSION_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261109", "PRE_SUSPENSION_OBSERVER_DATE_CHANGED")
        return PRE_SUSPENSION_OBSERVER_PROFILE
    if contract == capture.PRE_NEXT_DAY_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261106", "PRE_NEXT_DAY_OBSERVER_DATE_CHANGED")
        return PRE_NEXT_DAY_OBSERVER_PROFILE
    if contract == capture.PRE_HARDENING_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261106", "PRE_HARDENING_OBSERVER_DATE_CHANGED")
        return PRE_HARDENING_OBSERVER_PROFILE
    if contract == capture.PRE_CONTROLLED_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) < "20261106", "PRE_CONTROLLED_OBSERVER_DATE_CHANGED")
        return PRE_CONTROLLED_OBSERVER_PROFILE
    if contract == capture.PRE_CONTINUATION_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) <= "20261028", "PRE_CONTINUATION_OBSERVER_DATE_CHANGED")
        return PRE_CONTINUATION_OBSERVER_PROFILE
    if contract == capture.PRE_BOUNDARY_CAPTURE_CONTRACT:
        require(gh.date(manifest.get("signal_date")) < "20261028", "PRE_BOUNDARY_OBSERVER_DATE_CHANGED")
        return PRE_BOUNDARY_OBSERVER_PROFILE
    if contract == capture.LEGACY_CAPTURE_CONTRACT:
        return LEGACY_OBSERVER_SHA, {**LEGACY_OBSERVER_BLOBS, WRITER_PATH: HISTORICAL_OBSERVER_WRITER_BLOB}
    if contract == capture.PRE_ELIGIBLE_CAPTURE_CONTRACT:
        return PRE_ELIGIBLE_OBSERVER_SHA, {**PRE_ELIGIBLE_OBSERVER_BLOBS, WRITER_PATH: HISTORICAL_OBSERVER_WRITER_BLOB}
    if contract == capture.HISTORICAL_CAPTURE_CONTRACT:
        return HISTORICAL_OBSERVER_PROFILE
    return OBSERVER_SHA, {}


PRE_RELIABILITY_OBSERVER_WRITER_SHA = "407ec6b9c7fbf36127b9453b15e0c7f25a6c7ea04f7547de5ac8f5310595fc2c"


def _context(context, run, manifest, observation):
    contract = (manifest.get("capture_code_sha256"), manifest.get("publication_verifier_sha256"))
    historical = contract in (capture.LEGACY_CAPTURE_CONTRACT, capture.PRE_ELIGIBLE_CAPTURE_CONTRACT,
        capture.HISTORICAL_CAPTURE_CONTRACT)
    if contract == capture.D11_CAPTURE_CONTRACT:
        writer_sha = '87c2412ba43bc74d9dd002a260b5ba575e78260c536a4aa36ebfc612167e3f8e'
    elif historical:
        writer_sha = HISTORICAL_OBSERVER_WRITER_SHA
    elif contract in ((capture.SELF_SHA, capture.PUBLICATION_SHA), capture.PRE_CALENDAR_CAPTURE_CONTRACT, capture.PRE_SCHEDULE_CAPTURE_CONTRACT, capture.PRE_PAGES_QUEUE_CAPTURE_CONTRACT, capture.PRE_PATH_QUERY_CAPTURE_CONTRACT, capture.PRE_RANK_LEDGER_CAPTURE_CONTRACT, capture.PRE_READINESS_CAPTURE_CONTRACT, capture.PRE_PAGES_CAPTURE_CONTRACT, capture.PRE_DETAIL_CAPTURE_CONTRACT, capture.PRE_UI_CAPTURE_CONTRACT):
        writer_sha = WRITER_SHA
    else:
        writer_sha = PRE_RELIABILITY_OBSERVER_WRITER_SHA
    expected = {"observer_workflow_path": WORKFLOW_PATH, "observer_run_id": run["id"], "run_attempt": 1,
        "code_head_sha": run["head_sha"], "repository": gh.REPOSITORY, "branch": "main",
        "schema_version": "dc20_candidate_natural_observer_context_v1", "signal_date": manifest["signal_date"],
        "freeze_run_id": int(manifest["freeze_run_id"]), "snapshot_file_sha256": manifest["snapshot_file_sha256"],
        "manifest_sha256": None, "publication_observation_sha256": manifest["native_observation"]["sha256"],
        "capture_module_sha256": manifest["capture_code_sha256"],
        "coordinator_sha256": _observer_profile(manifest)[0], "writer_sha256": writer_sha,
        "created_at_host_utc": context.get("created_at_host_utc"), "original_prospective_publication_observed": True,
        "evidence_natural_admission_issued": False, "production_activation_allowed": False, "actual_execution_claimed": False}
    expected["manifest_sha256"] = context["manifest_sha256"]
    gh.exact_sha(expected["manifest_sha256"])
    publication.natural.scorer._exact(context, expected, "EXACT_OBSERVER_CONTEXT_BINDING_REQUIRED")
    require(observation["model_canonical_sha256"] == publication.natural.MODEL_SHA
        and observation["model_evaluation_sha256"] == publication.natural.EVALUATION_SHA, "FROZEN_REAL_MODEL_BINDING_REQUIRED")


def match_observer_code(code_tree, published_tree, local, manifest):
    """An old capsule keeps its exact old observer contract, without rewriting it."""
    _, overrides = _observer_profile(manifest)
    if overrides and (manifest.get("capture_code_sha256"), manifest.get("publication_verifier_sha256")) not in (capture.PRE_CALENDAR_CAPTURE_CONTRACT, capture.PRE_SCHEDULE_CAPTURE_CONTRACT, capture.PRE_PAGES_QUEUE_CAPTURE_CONTRACT, capture.PRE_PATH_QUERY_CAPTURE_CONTRACT, capture.PRE_RANK_LEDGER_CAPTURE_CONTRACT, capture.PRE_READINESS_CAPTURE_CONTRACT, capture.PRE_PAGES_CAPTURE_CONTRACT, capture.PRE_DETAIL_CAPTURE_CONTRACT, capture.PRE_UI_CAPTURE_CONTRACT, capture.D11_CAPTURE_CONTRACT, capture.PRE_RELIABILITY_CAPTURE_CONTRACT, capture.PRE_SUSPENSION_CAPTURE_CONTRACT, capture.PRE_NEXT_DAY_CAPTURE_CONTRACT, capture.PRE_HARDENING_CAPTURE_CONTRACT, capture.HISTORICAL_CAPTURE_CONTRACT, capture.PRE_BOUNDARY_CAPTURE_CONTRACT, capture.PRE_CONTINUATION_CAPTURE_CONTRACT, capture.PRE_CONTROLLED_CAPTURE_CONTRACT):
        require(code_tree.get(publication.COORDINATOR_PATH, {}).get("sha")
            == publication.LEGACY_COORDINATOR_BINDING["git_blob_sha1"],
            "HISTORICAL_CAPTURE_REQUIRES_ORIGINAL_COORDINATOR")
    contract = (manifest.get("capture_code_sha256"), manifest.get("publication_verifier_sha256"))
    current = contract in ((capture.SELF_SHA, capture.PUBLICATION_SHA), capture.PRE_CONTINUATION_CAPTURE_CONTRACT)
    old_importer = next(b["git_blob_sha1"] for b in publication.HISTORICAL_CODE_BINDINGS
        if b["path"] == publication.IMPORTER_PATH)
    expected_importer = (PRE_CALENDAR_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_CALENDAR_CAPTURE_CONTRACT else PRE_SCHEDULE_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_SCHEDULE_CAPTURE_CONTRACT else PRE_PAGES_QUEUE_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_PAGES_QUEUE_CAPTURE_CONTRACT else PRE_PATH_QUERY_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_PATH_QUERY_CAPTURE_CONTRACT else PRE_RANK_LEDGER_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_RANK_LEDGER_CAPTURE_CONTRACT else PRE_READINESS_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_READINESS_CAPTURE_CONTRACT else PRE_PAGES_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_PAGES_CAPTURE_CONTRACT else PRE_DETAIL_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_DETAIL_CAPTURE_CONTRACT else PRE_UI_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_UI_CAPTURE_CONTRACT else publication.D11_IMPORTER_BLOB if contract == capture.D11_CAPTURE_CONTRACT else
        PRE_RELIABILITY_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_RELIABILITY_CAPTURE_CONTRACT else PRE_SUSPENSION_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_SUSPENSION_CAPTURE_CONTRACT else PRE_NEXT_DAY_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_NEXT_DAY_CAPTURE_CONTRACT else PRE_HARDENING_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_HARDENING_CAPTURE_CONTRACT else PRE_CONTROLLED_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract in (capture.PRE_CONTROLLED_CAPTURE_CONTRACT, capture.PRE_CONTINUATION_CAPTURE_CONTRACT) else
        gh.git_blob(local[publication.IMPORTER_PATH]) if current else
        PRE_BOUNDARY_OBSERVER_PROFILE[1][publication.IMPORTER_PATH]
        if contract == capture.PRE_BOUNDARY_CAPTURE_CONTRACT else old_importer)
    require(code_tree.get(publication.IMPORTER_PATH, {}).get("sha") == expected_importer,
        "OBSERVER_PUBLICATION_PROFILE_MISMATCH")
    observer_paths = {CAPTURE_PATH, OBSERVER_PATH, WORKFLOW_PATH, WRITER_PATH}
    publication.match_publication_code(code_tree, published_tree,
        {p: raw for p, raw in local.items() if p not in observer_paths}, day=manifest["signal_date"])
    for path in observer_paths:
        raw = local[path]
        expected = overrides.get(path, gh.git_blob(raw))
        for tree in (code_tree, published_tree):
            entry = tree.get(path, {})
            require(entry.get("type") == "blob" and entry.get("mode") == "100644" and entry.get("sha") == expected,
                "REVIEWED_OBSERVER_CODE_VERSION_CHANGED")


_KEY, _ISSUED = object(), weakref.WeakKeyDictionary()


class VerifiedResearchPublication:
    """Private immutable observer-bound research proof, not an order or fill."""
    __slots__ = ("_raw", "_guard", "__weakref__")
    def __init__(self, key=None, report=None, guard=None):
        require(key is _KEY and type(self) is VerifiedResearchPublication, "PRIVATE_PUBLICATION_ISSUER_REQUIRED")
        object.__setattr__(self, "_raw", gh.json_bytes(report))
        object.__setattr__(self, "_guard", sha(repr(guard).encode()))
        _ISSUED[self] = (sha(self._raw), self._guard)
    def __setattr__(self, name, value): raise AttributeError("IMMUTABLE_RESEARCH_PUBLICATION")
    def __getattr__(self, name):
        if name in ("signal_date", "snapshot_file_sha256", "publication_observation_sha256", "evidence_manifest_sha256",
                "observer_run_id", "evidence_commit"):
            return gh.parse_json(self._raw)[name]
        raise AttributeError(name)
    @property
    def report(self): return gh.parse_json(self._raw)
    def assert_unchanged(self):
        require(type(self) is VerifiedResearchPublication and _ISSUED.get(self) == (sha(self._raw), self._guard), "UNISSUED_OR_MUTATED_RESEARCH_PUBLICATION")
        require(sha(repr(code_guard()).encode()) == self._guard, "PUBLICATION_PROOF_CODE_CHANGED")


def verify_published_evidence(*, evidence_commit, observer_run_id, github_client):
    evidence_commit = gh.exact_sha(evidence_commit, 40); observer_run_id = gh.exact_id(observer_run_id)
    local, before = code_guard()
    reads = publication._Reads(github_client)
    workflow_api = "/actions/workflows/research_candidate_natural_observer.yml"
    run_api = "/actions/runs/" + observer_run_id
    registration = reads.json(workflow_api)
    run = reads.json(run_api); _run(run, registration, observer_run_id)
    jobs = _jobs(reads.json(run_api + "/attempts/1/jobs?per_page=100"), run)
    artifact = _artifact(reads.json(run_api + "/artifacts?per_page=100"), run)
    archive = read_observer_archive(reads.archive(artifact))
    ack, context, captured = (gh.parse_json(archive[p]) for p in ("publication.json", "context.json", "capture.json"))
    require(ack.get("schema_version") == "dc20_candidate_natural_evidence_git_ack_v1"
        and ack.get("status") == "EVIDENCE_GIT_ACKNOWLEDGED" and ack.get("commit_sha") == evidence_commit,
        "SAME_OBSERVER_ACK_COMMIT_REQUIRED")
    manifest_raw = archive["capsule/manifest.json"]
    bodies = {p.removeprefix("capsule/"): b for p, b in archive.items() if p.startswith("capsule/bodies/")}
    manifest = capture.verify_materials(manifest_raw, bodies, expected_manifest_sha256=context["manifest_sha256"])
    require(manifest["test_transport_injected"] is False, "SYNTHETIC_CAPSULE_CANNOT_ISSUE_PUBLICATION")
    if reads.actual and (manifest["capture_code_sha256"], manifest["publication_verifier_sha256"]) == (capture.SELF_SHA, capture.PUBLICATION_SHA):
        require(gh.date(manifest["signal_date"]) >= "20261228", "CALENDAR_OBSERVER_DATE_CHANGED")
    observation = gh.parse_json(bodies[manifest["native_observation"]["path"]])
    _context(context, run, manifest, observation)
    day = manifest["signal_date"]; require(ack.get("signal_date") == day, "ACK_DAY_CHANGED")
    for key, value in {"independent_observer_job_check_required": True, "natural_forward_admission_issued": False,
            "production_activation_allowed": False, "actual_execution_claimed": False, "existing_files_modified": False}.items():
        publication.natural.scorer._exact(ack.get(key), value, "ACK_QUALIFICATION_CHANGED")
    wanted_result = capture._result(Path(captured["output_root"]), manifest, manifest_raw)
    publication.natural.scorer._exact(captured, wanted_result, "ORIGINAL_CAPTURE_RESULT_CHANGED")
    cutoff = publication.workflow.aware(observation["publication_deadline"])
    created, acknowledged = publication.workflow.aware(context["created_at_host_utc"]), publication.workflow.aware(ack["acknowledged_at_host_utc"])
    require(gh.utc(observation["latest_publication_bound_utc"]) <= gh.utc(jobs[1]["started_at"]) <= created <= acknowledged
        <= gh.utc(jobs[1]["completed_at"]) < cutoff, "INDEPENDENT_OBSERVER_MISSES_PRE_AUCTION_DEADLINE")
    require((cutoff - acknowledged).total_seconds() > 300, "ORIGINAL_OBSERVER_T0920_SAFETY_BOUNDARY")
    commit, tree = reads.tree(evidence_commit)
    require(commit["tree"]["sha"] == ack["tree_sha"] and [p["sha"] for p in commit.get("parents", [])] == [ack["parent_sha"]],
        "OBSERVER_ACK_GIT_COMMIT_CHANGED")
    _, parent_tree = reads.tree(gh.exact_sha(ack["parent_sha"], 40))
    _, code_tree = reads.tree(run["head_sha"])
    match_observer_code(code_tree, tree, local, manifest)
    prefix = PREFIX + day + "/"
    files = {prefix + "manifest.json": manifest_raw, prefix + "context.json": archive["context.json"],
        **{prefix + p: raw for p, raw in bodies.items()}}
    expected_ack = [{"path": p, "sha256": sha(raw), "git_blob_sha1": gh.git_blob(raw), "bytes": len(raw)} for p, raw in sorted(files.items())]
    publication.natural.scorer._exact(ack.get("files"), expected_ack, "ORIGINAL_CAPSULE_GIT_ACK_FILES_CHANGED")
    for path, raw in files.items(): publication._blob_matches(tree, path, raw)
    require(prefix.rstrip("/") not in parent_tree, "ONLY_FRESH_SINGLE_DAY_CAPSULE_ADDITIONS_ALLOWED")
    from work.profit_1000_upgrade.authenticated_git_paths import verify_only_additions
    verify_only_additions(parent_tree, tree, {p: gh.git_blob(b) for p, b in files.items()})
    for route in (workflow_api, run_api, run_api + "/attempts/1/jobs?per_page=100", run_api + "/artifacts?per_page=100"):
        reads.json(route)
    current = reads.json("/git/ref/heads/main", immutable=False)
    require(current.get("ref") == "refs/heads/main" and current.get("object", {}).get("type") == "commit", "CURRENT_MAIN_REF_REQUIRED")
    current_sha = gh.exact_sha(current["object"]["sha"], 40)
    _, current_tree = reads.tree(current_sha)
    for path, raw in files.items(): publication._blob_matches(current_tree, path, raw)
    require(code_guard() == (local, before), "OBSERVER_ISSUER_CODE_CHANGED_DURING_VERIFY")
    report = {"schema_version": SCHEMA, "status": "INDEPENDENT_OBSERVER_RESEARCH_PUBLICATION_OBSERVED" if reads.actual else "SYNTHETIC_OBSERVER_CHECK_ONLY",
        "signal_date": day, "snapshot_file_sha256": manifest["snapshot_file_sha256"],
        "publication_observation_sha256": manifest["native_observation"]["sha256"], "evidence_manifest_sha256": sha(manifest_raw),
        "observer_run_id": int(observer_run_id), "observer_code_head_sha": run["head_sha"], "evidence_commit": evidence_commit,
        "evidence_tree_sha": ack["tree_sha"], "observer_artifact": artifact, "observer_ack_sha256": sha(archive["publication.json"]),
        "independent_observer_jobs": jobs, "freeze_run_id": int(manifest["freeze_run_id"]),
        "research_prospective_publication_observed": reads.actual, "injected_client_for_test": not reads.actual,
        "current_main_evidence_bytes_preserved": True, "current_main_sha": current_sha, "git_ancestry_verified": False,
        "original_p0_artifact_refetched": False, "reissuance_requires_unexpired_observer_ack_artifact": True,
        **({"p0_provenance_kind": capture.CONTINUATION_KIND,
            "original_generation_run_id": observation["original_p0_run_id"],
            "successful_reuse_run_id": observation["p0_continuation"]["successful_reuse_run"]["id"],
            "captured_continuation_pair_replayed": True}
            if manifest.get("p0_provenance_kind") == capture.CONTINUATION_KIND else {}),
        "permanent_offline_attestation_verified": False, "evidence_file_bindings": expected_ack,
        "issuer_sha256": SELF_SHA, "capture_sha256": manifest["capture_code_sha256"], "bounded_request_cost": reads.cost,
        "source_authority_issued": False, "natural_outcome_admission_issued": False, "production_activation_allowed": False,
        "formal_model_replacement_allowed": False, "actual_execution_claimed": False, "actual_capacity_verified": False,
        "provider_timestamp_semantics_confirmed": False, "future_outcomes_read": False, "model_training_performed": False,
        "predictions_recomputed": False, "files_written": 0, "remote_writes_performed": 0}
    if not reads.actual: return report
    return VerifiedResearchPublication(_KEY, report, (local, before))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-commit", required=True)
    parser.add_argument("--observer-run-id", required=True)
    args = parser.parse_args(argv)
    proof = verify_published_evidence(evidence_commit=args.evidence_commit, observer_run_id=args.observer_run_id,
        github_client=gh.GitHubReadClient(os.environ.get(gh.TOKEN_ENV, "")))
    require(type(proof) is VerifiedResearchPublication, "REAL_OBSERVER_PROOF_REQUIRED")
    proof.assert_unchanged()
    print(gh.json_bytes(proof.report).decode(), end="")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        print("DURABLE_RESEARCH_PUBLICATION_NOT_VERIFIED")
        raise SystemExit(1)
