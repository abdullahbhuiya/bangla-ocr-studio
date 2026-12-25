"""Update manager: section 20 of the specification."""

from __future__ import annotations

import base64
import dataclasses
import datetime as dt
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.updates import errors, registry, signing
from app.updates.archive import tree_digest
from app.updates.service import State
from app.updates.transaction import Transaction, find_unfinished
from tests.update_lab import VERSIONS

ROOT = Path(__file__).resolve().parent.parent


def states(result):
    return {status.id: status.state for status in result.components}


def install(service, plan):
    seen = []
    transaction = service.prepare(plan, lambda name, state, done, total: seen.append((name, state, done, total)))
    service.install(transaction, lambda name, state, done, total: seen.append((name, state, done, total)))
    return seen


# -- checking ---------------------------------------------------------------


def test_no_updates_available(lab):
    lab.publish(VERSIONS)
    result = lab.service().check()
    assert result.count == 0
    assert set(states(result).values()) == {State.UP_TO_DATE}


@pytest.mark.parametrize(
    ("name", "version"),
    [
        ("app", "1.0.1"),
        ("tesseract", "5.5.7"),
        ("model-ben", "4.2.0"),
        ("model-eng", "4.2.0"),
        ("ocr-pipeline", "17.16.0"),
        ("pdf-engine", "2027.1.0"),
    ],
)
def test_single_update_is_found_and_described(lab, name, version):
    lab.publish({name: version})
    result = lab.service().check()
    status = next(s for s in result.components if s.id == name)
    assert status.state is State.AVAILABLE
    assert (status.installed, status.available) == (VERSIONS[name], version)
    assert status.release.size > 0 and status.release.released and status.release.note("bn") == "উন্নত হয়েছে।"
    assert [r.component for r in result.plan.releases] == [name]
    assert all(state is State.UP_TO_DATE for other, state in states(result).items() if other != name)


def test_older_and_equal_versions_are_never_offered(lab):
    lab.publish({"tesseract": "5.5.5", "model-ben": "4.1.0"})
    assert lab.service().check().count == 0


def test_beta_updates_need_the_beta_channel(lab):
    lab.publish({"tesseract": "5.6.0b1"}, channel="beta")
    assert lab.service().check().count == 0
    assert lab.service(channel="beta").check().count == 1


def test_offline(lab):
    service = lab.service()
    lab.server.stop()
    with pytest.raises(errors.Offline):
        service.check()


def test_missing_manifest_is_not_reported_as_offline(lab):
    with pytest.raises(errors.ServerProblem):
        lab.service().check()


def test_address_must_be_set_and_use_https(lab):
    service = lab.service()
    service.manifest_url = ""
    with pytest.raises(errors.NotConfigured):
        service.check()
    service.manifest_url = "http://example.com/updates.json"
    with pytest.raises(errors.InsecureAddress):
        service.check()


# -- trust ------------------------------------------------------------------


def test_changed_manifest_is_rejected(lab):
    lab.publish({"tesseract": "5.5.7"})
    path = lab.published / "updates.json"
    path.write_bytes(path.read_bytes().replace(b"5.5.7", b"5.5.8"))
    with pytest.raises(errors.SignatureInvalid):
        lab.service().check()


def test_manifest_signed_by_a_stranger_is_rejected(lab):
    manifest = lab.publish({"tesseract": "5.5.7"})
    lab.write_manifest(manifest, Ed25519PrivateKey.generate())
    with pytest.raises(errors.SignatureInvalid):
        lab.service().check()


def test_borrowed_key_id_does_not_help(lab):
    manifest = lab.publish({"tesseract": "5.5.7"})
    lab.write_manifest(manifest, Ed25519PrivateKey.generate())
    path = lab.published / "updates.json.sig"
    data = json.loads(path.read_bytes())
    data["signatures"][0]["key_id"] = next(iter(lab.trusted))
    path.write_text(json.dumps(data))
    with pytest.raises(errors.SignatureInvalid):
        lab.service().check()


@pytest.mark.parametrize("content", [b"", b"{}", b"not json", b'{"schema_version": 1, "signatures": []}'])
def test_unsigned_manifest_is_rejected(lab, content):
    lab.publish({"tesseract": "5.5.7"})
    (lab.published / "updates.json.sig").write_bytes(content)
    with pytest.raises(errors.SignatureInvalid):
        lab.service().check()


def test_signature_covers_exactly_this_purpose(lab):
    raw = b'{"some": "document"}'
    plain = base64.b64encode(lab.key.sign(raw)).decode()
    entry = {"algorithm": "ed25519", "key_id": next(iter(lab.trusted)), "signature": plain}
    with pytest.raises(errors.SignatureInvalid):
        signing.verify(raw, json.dumps({"schema_version": 1, "signatures": [entry]}).encode(), lab.trusted)


def test_expired_manifest_is_rejected(lab):
    lab.publish({"tesseract": "5.5.7"}, valid_days=10)
    later = dt.datetime.now(dt.UTC) + dt.timedelta(days=11)
    with pytest.raises(errors.ManifestExpired):
        lab.service(now=lambda: later).check()


def test_replayed_old_manifest_is_rejected(lab):
    first = lab.publish({"tesseract": "5.5.7"})
    lab.publish({"tesseract": "5.5.8"})
    lab.service().check()
    lab.write_manifest(first)  # genuine and signed, but older
    with pytest.raises(errors.ManifestOutdated):
        lab.service().check()


@pytest.mark.parametrize(
    "change",
    [
        {"product": "something-else"},
        {"schema_version": 99},
        {"manifest_version": 0},
        {"releases": "none"},
        {"issued_at": "2999-01-01T00:00:00+00:00"},
    ],
)
def test_malformed_manifest_is_rejected(lab, change):
    lab.publish({"tesseract": "5.5.7"}, changes=change)
    with pytest.raises(errors.ManifestInvalid):
        lab.service().check()


@pytest.mark.parametrize(
    "change",
    [
        {"url": "http://localhost/x.zip"},
        {"url": "file:///C:/x.zip"},
        {"sha256": "abc"},
        {"size": -1},
        {"component": "windows"},
        {"component": "../app"},
        {"version": "newest"},
        {"requires": {"tesseract": "whatever"}},
    ],
)
def test_malformed_release_is_rejected(lab, change):
    manifest = lab.publish({"tesseract": "5.5.7"})
    manifest["releases"][0].update(change)
    lab.write_manifest(manifest)
    with pytest.raises(errors.ManifestInvalid):
        lab.service().check()


# -- installing -------------------------------------------------------------


@pytest.mark.parametrize("name", ["tesseract", "model-ben", "model-eng", "ocr-pipeline", "pdf-engine", "fonts"])
def test_one_component_is_installed_and_nothing_else_changes(lab, name):
    version = {"tesseract": "5.5.7", "ocr-pipeline": "17.16.0", "pdf-engine": "2027.1", "fonts": "3.12"}.get(name, "4.2.0")
    before = {other: tree_digest(lab.app_dir / "components") for other in ["all"]}
    others = {n: lab.on_disk(n) for n in VERSIONS if n != name}
    lab.publish({name: version})
    service = lab.service()
    result = service.check()
    seen = install(service, service.plan_for(result.manifest, [name]))

    assert lab.on_disk(name) == version and lab.installed()[name] == version
    assert {n: lab.on_disk(n) for n in others} == others
    assert before["all"] != tree_digest(lab.app_dir / "components")
    order = list(dict.fromkeys(state for _, state, _, _ in seen))
    assert order == [State.DOWNLOADING, State.VERIFYING, State.INSTALLING, State.UP_TO_DATE]
    size = next(r.size for r in result.plan.releases)
    assert (name, State.DOWNLOADING, size, size) in seen
    assert len(lab.checks) == 1
    assert lab.service().check().count == 0


def test_update_all(lab):
    new = {"tesseract": "5.5.7", "model-ben": "4.2.0", "model-eng": "4.2.0", "ocr-pipeline": "17.16.0", "fonts": "3.12"}
    lab.publish(new)
    service = lab.service()
    result = service.check()
    assert result.count == len(new)
    assert result.plan.download_size == sum(r.size for r in result.manifest.releases)
    install(service, result.plan)
    assert {n: lab.on_disk(n) for n in new} == new
    assert lab.installed() == {**VERSIONS, **new}
    assert lab.checks and len(lab.checks) == 1  # everything is checked together, once


def test_temporary_files_are_removed(lab):
    lab.publish({"tesseract": "5.5.7"})
    service = lab.service()
    install(service, service.check().plan)
    assert not list((lab.layout.updates_dir / "downloads").glob("*"))
    assert not list((lab.layout.updates_dir / "staging").glob("*/files"))
    assert not list((lab.app_dir / ".incoming").glob("*"))


def test_new_language_is_offered_but_not_part_of_update_all(lab):
    lab.publish({"model-asm": "4.1.0"})
    service = lab.service()
    result = service.check()
    assert result.count == 0 and states(result)["model-asm"] is State.NOT_INSTALLED
    install(service, service.plan_for(result.manifest, ["model-asm"]))
    assert (lab.app_dir / "components/tessdata/asm.traineddata").exists()
    assert lab.installed()["model-asm"] == "4.1.0"


# -- compatibility ----------------------------------------------------------


def test_incompatible_update_is_held_back(lab):
    lab.publish({"ocr-pipeline": "18.0", "model-ben": "4.2.0"})  # the installed program needs OCRmyPDF below 18
    service = lab.service()
    result = service.check()
    assert states(result)["ocr-pipeline"] is State.BLOCKED
    assert [r.component for r in result.plan.releases] == ["model-ben"]
    blocked = next(s for s in result.components if s.id == "ocr-pipeline")
    assert [(c.component, c.needs) for c in blocked.conflicts] == [("app", "ocr-pipeline")]
    with pytest.raises(errors.Incompatible):
        service.plan_for(result.manifest, ["ocr-pipeline"])


def test_parts_that_belong_together_are_updated_together(lab):
    lab.publish(
        {"app": "1.1.0", "ocr-pipeline": "18.0"},
        {"app": {"ocr-pipeline": ">=18,<19"}, "ocr-pipeline": {"app": ">=1.1"}},
    )
    service = lab.service()
    manifest = service.check().manifest
    plan = service.plan_for(manifest, ["ocr-pipeline"])
    assert {r.component for r in plan.releases} == {"app", "ocr-pipeline"}
    assert plan.along_with == ["app"]


def test_older_compatible_version_is_chosen(lab):
    lab.publish({"ocr-pipeline": "17.16.0"})
    lab.publish({"ocr-pipeline": "18.0"})
    plan = lab.service().check().plan
    assert [str(r.version) for r in plan.releases] == ["17.16.0"]


def test_other_python_or_processor_is_ignored(lab):
    manifest = lab.publish({"ocr-pipeline": "17.16.0", "tesseract": "5.5.7"})
    for release in manifest["releases"]:
        if release["component"] == "ocr-pipeline":
            release["python_abi"] = "cp313"
        else:
            release["architecture"] = "win_arm64"
    lab.write_manifest(manifest)
    assert lab.service().check().count == 0


# -- downloads --------------------------------------------------------------


def test_interrupted_download_continues(lab):
    lab.publish({"tesseract": "5.5.7"})
    package = next(lab.published.glob("tesseract*.zip")).name
    lab.server.cut_after[package] = [500]
    service = lab.service()
    install(service, service.check().plan)
    ranges = [wanted for name, wanted in lab.server.requests if name == package]
    assert ranges[0] == "" and ranges[1].startswith("bytes=")
    assert lab.on_disk("tesseract") == "5.5.7"


def test_connection_that_stays_down_changes_nothing(lab, monkeypatch):
    monkeypatch.setattr("app.updates.downloader._pause", lambda *args: None)
    lab.publish({"tesseract": "5.5.7"})
    lab.server.cut_after[next(lab.published.glob("tesseract*.zip")).name] = [100] * 10
    service = lab.service()
    plan = service.check().plan
    before = tree_digest(lab.app_dir)
    with pytest.raises(errors.DownloadFailed):
        service.prepare(plan)
    assert tree_digest(lab.app_dir) == before


def test_wrong_checksum_is_rejected(lab):
    lab.publish({"tesseract": "5.5.7"})
    package = next(lab.published.glob("tesseract*.zip"))
    data = bytearray(package.read_bytes())
    data[len(data) // 2] ^= 0xFF
    package.write_bytes(data)
    service = lab.service()
    plan = service.check().plan
    before = tree_digest(lab.app_dir)
    with pytest.raises(errors.ChecksumMismatch):
        service.prepare(plan)
    assert tree_digest(lab.app_dir) == before
    assert not list(lab.layout.updates_dir.glob("downloads/*"))


def test_redirect_to_plain_http_is_refused(lab):
    lab.publish({"tesseract": "5.5.7"})
    lab.server.redirect[next(lab.published.glob("tesseract*.zip")).name] = "http://localhost:9/x.zip"
    service = lab.service()
    with pytest.raises((errors.InsecureAddress, errors.DownloadFailed)):
        service.prepare(service.check().plan)


def test_download_can_be_cancelled(lab):
    lab.publish({"tesseract": "5.5.7"})
    service = lab.service()
    plan = service.check().plan
    with pytest.raises(errors.UpdateCancelled):
        service.prepare(plan, lambda *args: service.cancel())
    assert lab.on_disk("tesseract") == "5.5.6"


@pytest.mark.parametrize(
    "name",
    [
        "../../outside.txt",
        "/absolute.txt",
        "C:/Windows/evil.dll",
        "components/tesseract/../../BanglaOCRStudio.exe",
        "components\\tesseract\\x.dll",
        "components/tesseract/x.dll:stream",
        "components/tesseract/NUL.txt",
        "components/tessdata/ben.traineddata",  # belongs to another component
        "BanglaOCRStudio.exe",
    ],
)
def test_archive_cannot_write_elsewhere(lab, name):
    manifest = lab.publish({"tesseract": "5.5.7"})
    package = next(lab.published.glob("tesseract*.zip"))
    with zipfile.ZipFile(package, "a") as archive:
        entry = zipfile.ZipInfo("name")
        entry.filename = name  # set afterwards, because Python tidies the name given above
        archive.writestr(entry, "bad")
    from app.updates.archive import file_digest

    manifest["releases"][0].update(sha256=file_digest(package), size=package.stat().st_size, unpacked_size=10**7)
    lab.write_manifest(manifest)  # a correctly signed manifest does not make the archive safe
    service = lab.service()
    before = tree_digest(lab.app_dir)
    with pytest.raises(errors.UnsafeArchive):
        service.prepare(service.check().plan)
    assert tree_digest(lab.app_dir) == before
    assert not (lab.folder / "outside.txt").exists()


def test_archive_larger_than_announced_is_refused(lab):
    manifest = lab.publish({"tesseract": "5.5.7"})
    manifest["releases"][0]["unpacked_size"] = 1000
    lab.write_manifest(manifest)
    service = lab.service()
    with pytest.raises(errors.UnsafeArchive):
        service.prepare(service.check().plan)


# -- failure and recovery ---------------------------------------------------


def test_failed_check_restores_everything(lab):
    settings = lab.layout.settings_file
    settings.write_text('{"kept": true}')
    lab.publish({"tesseract": "5.5.7", "model-ben": "4.2.0", "model-asm": "4.1.0"})
    service = lab.service()
    manifest = service.check().manifest
    before = tree_digest(lab.app_dir)
    lab.break_check = True
    transaction = service.prepare(service.plan_for(manifest, ["tesseract", "model-ben", "model-asm"]))
    with pytest.raises(errors.InstallFailed):
        service.install(transaction)
    assert tree_digest(lab.app_dir) == before
    assert lab.installed() == VERSIONS
    assert settings.read_text() == '{"kept": true}'
    lab.break_check = False
    install(service, service.check().plan)  # and the next attempt works
    assert lab.on_disk("tesseract") == "5.5.7"


@pytest.mark.parametrize("step", range(1, 8))
def test_power_cut_at_any_step_is_recovered(lab, step, monkeypatch):
    """Stop dead at each rename in turn, then start the program again."""
    lab.publish({"tesseract": "5.5.7", "model-ben": "4.2.0"})
    service = lab.service()
    transaction = service.prepare(service.check().plan)
    before = tree_digest(lab.app_dir)

    class PowerCut(BaseException):
        pass

    from app.updates import transaction as module

    real, count = module._rename, 0

    def failing(source, target, patience=20.0):
        nonlocal count
        count += 1
        if count == step:
            raise PowerCut()
        real(source, target, patience)

    monkeypatch.setattr(module, "_rename", failing)
    monkeypatch.setattr(Transaction, "roll_back", lambda self: (_ for _ in ()).throw(PowerCut()))
    with pytest.raises(PowerCut):
        transaction.apply(lambda: None)
    monkeypatch.undo()

    assert find_unfinished(lab.layout.updates_dir)
    lab.service().recover_interrupted()
    assert not find_unfinished(lab.layout.updates_dir)
    assert {n: lab.on_disk(n) for n in VERSIONS} == VERSIONS
    assert tree_digest(lab.app_dir) == before


def test_staged_files_changed_by_someone_else_are_refused(lab):
    lab.publish({"tesseract": "5.5.7"})
    service = lab.service()
    transaction = service.prepare(service.check().plan)
    (transaction.files / "components/tesseract/version.txt").write_text("tampered")
    with pytest.raises(errors.InstallFailed):
        service.install(transaction)
    assert lab.on_disk("tesseract") == "5.5.6"


def test_previous_version_can_be_restored(lab):
    lab.publish({"tesseract": "5.5.7", "model-asm": "4.1.0"})
    service = lab.service()
    original = tree_digest(lab.app_dir / "components")
    install(service, service.plan_for(service.check().manifest, ["tesseract", "model-asm"]))
    assert service.previous_version()["components"]["tesseract"]["entry"]["version"] == "5.5.6"
    service.install(service.prepare_restore())
    assert lab.on_disk("tesseract") == "5.5.6" and lab.installed() == VERSIONS
    assert tree_digest(lab.app_dir / "components") == original


def test_two_updates_cannot_run_at_once(lab):
    lab.publish({"tesseract": "5.5.7"})
    service = lab.service()
    transaction = service.prepare(service.check().plan)
    with service.lock(), pytest.raises(errors.Busy):
        lab.service().install(transaction)
    assert lab.on_disk("tesseract") == "5.5.6"


# -- replacing the program itself -------------------------------------------


def run_helper(transaction, *extra):
    command = [sys.executable, str(ROOT / "updater.py"), "--transaction", str(transaction.journal), *extra]
    return subprocess.run(command, timeout=120, check=False).returncode


def prepare_app_update(lab, check_code: int):
    lab.publish({"app": "1.0.1", "tesseract": "5.5.7"})
    service = lab.service()
    transaction = service.prepare(service.check().plan)
    assert service.needs_restart(transaction)
    marker = lab.folder / "restarted.txt"
    restart = [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('started')"]
    check = [sys.executable, "-c", f"import sys; sys.exit({check_code})"]
    transaction._save(checks=[check], restart=restart)
    return transaction, marker


def wait_for(path: Path) -> bool:
    deadline = time.monotonic() + 20
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    return path.exists()


def test_updater_replaces_the_program_and_restarts_it(lab):
    transaction, marker = prepare_app_update(lab, 0)
    program = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
    transaction._save(wait_pid=program.pid)
    started = time.monotonic()
    import threading

    threading.Thread(target=program.wait, daemon=True).start()
    assert run_helper(transaction) == 0
    assert time.monotonic() - started > 2  # it waited for the running program
    assert lab.on_disk("app") == "1.0.1" and lab.on_disk("tesseract") == "5.5.7"
    result = json.loads((lab.layout.updates_dir / "last-result.json").read_text(encoding="utf-8"))
    assert result["status"] == "installed"
    assert wait_for(marker)


def test_updater_restores_the_program_if_the_new_one_fails(lab):
    transaction, marker = prepare_app_update(lab, 1)
    before = tree_digest(lab.app_dir)
    assert run_helper(transaction) == 1
    assert tree_digest(lab.app_dir) == before and lab.installed() == VERSIONS
    result = json.loads((lab.layout.updates_dir / "last-result.json").read_text(encoding="utf-8"))
    assert result["status"] == "restored"
    assert wait_for(marker)  # the previous version is started again


def test_updater_finishes_recovery_after_a_power_cut(lab, monkeypatch):
    transaction, marker = prepare_app_update(lab, 0)
    before = tree_digest(lab.app_dir)
    monkeypatch.setattr(Transaction, "roll_back", lambda self: None)
    with pytest.raises(Exception):  # noqa: B017
        transaction.apply(lambda: (_ for _ in ()).throw(RuntimeError("cut")))
    monkeypatch.undo()
    assert tree_digest(lab.app_dir) != before
    assert run_helper(transaction, "--recover") == 0
    assert tree_digest(lab.app_dir) == before
    assert wait_for(marker)


# -- publisher tools --------------------------------------------------------


def test_publisher_tools_end_to_end(lab, tmp_path, monkeypatch):
    """Key, package, manifest, signature and verification, as in the guide."""
    monkeypatch.setenv("BOS_SIGNING_PASSPHRASE", "a long enough passphrase")
    project = tmp_path / "project"
    import shutil

    shutil.copytree(ROOT / "app", project / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "publisher", project / "publisher", ignore=shutil.ignore_patterns("__pycache__"))
    release, key = tmp_path / "release", tmp_path / "keys" / "signing.pem"

    def tool(name, *arguments, ok=True):
        done = subprocess.run(
            [sys.executable, str(project / "publisher" / name), *map(str, arguments)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )  # fmt: skip
        assert (done.returncode == 0) is ok, done.stdout + done.stderr
        return done.stdout + done.stderr

    tool("generate_signing_key.py", project / "inside.pem", ok=False)  # refuses to risk publication
    tool("generate_signing_key.py", key, "--install")
    assert b"ENCRYPTED" in key.read_bytes()
    tool("package_component.py", "--build", lab.app_dir, "--component", "all", "--output", release)
    tool("generate_update_manifest.py", release, "--base-url", "https://example.com/v1/")
    tool("verify_update_manifest.py", release / "updates.json", ok=False)  # not signed yet
    tool("sign_update_manifest.py", release / "updates.json", "--key", key)
    output = tool("verify_update_manifest.py", release / "updates.json", "--files", release, "--build", lab.app_dir)
    assert "ready to publish" in output and "would install: nothing" in output

    second = tool("generate_update_manifest.py", release, "--base-url", "https://example.com/v2/",
                  "--previous", release / "updates.json")  # fmt: skip
    assert "manifest 2" in second


def test_same_version_with_other_contents_is_refused(lab):
    lab.publish({"tesseract": "5.5.7"})
    lab.previous["releases"][0]["sha256"] = "0" * 64
    with pytest.raises(SystemExit):
        lab.publish({"tesseract": "5.5.7"})


def test_client_contains_no_private_key():
    for path in (ROOT / "app").rglob("*"):
        if path.is_file():
            assert b"PRIVATE KEY" not in path.read_bytes(), path


def test_registry_must_be_readable(lab):
    lab.layout.registry_file.write_text("{}")
    with pytest.raises(errors.InstallFailed):
        registry.load(lab.layout.registry_file)


def test_status_objects_are_plain_data(lab):
    lab.publish({"tesseract": "5.5.7"})
    assert dataclasses.is_dataclass(lab.service().check().components[0])


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_new_version_in_the_list_of_installed_apps(tmp_path):
    import winreg
    from types import SimpleNamespace

    from app.updates.helper import _update_uninstall_entry

    base, names = r"Software\Microsoft\Windows\CurrentVersion\Uninstall", ("BOS test, no folder", "BOS test, other", "BOS test, ours")
    folders = {names[1]: str(tmp_path / "other"), names[2]: str(tmp_path / "BanglaOCRStudio") + "\\"}
    try:
        for name in names:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\{name}") as key:
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, "1.0.0")
                if name in folders:
                    winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, folders[name])
        _update_uninstall_entry(SimpleNamespace(app_dir=tmp_path / "BanglaOCRStudio", data={"components": [{"id": "app", "to": "1.0.9"}]}))
        shown = []
        for name in names:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{base}\{name}") as key:
                shown.append(winreg.QueryValueEx(key, "DisplayVersion")[0])
        assert shown == ["1.0.0", "1.0.0", "1.0.9"]
    finally:
        for name in names:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{base}\{name}")
