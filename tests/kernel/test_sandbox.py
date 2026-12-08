"""Sandbox profile generation and the boot probe suite (KER-010..013, KER-T01)."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest
from spec_blocks import blocks_of

from kernel import sandbox as sb
from tests.kernel.helpers import booted, needs_sandbox, short_tmp

SPEC_02 = Path(__file__).resolve().parents[2] / "spec" / "02-kernel.md"


@pytest.fixture
def base():
    d = short_tmp()
    for sub in ("repo", "data", "vault", "kernel/run", "cap", "wtmp"):
        (d / sub).mkdir(parents=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def test_core_template_is_the_spec_profile_verbatim():
    assert (sb.TEMPLATES / "core.sb.tmpl").read_text() == blocks_of("sb", SPEC_02)["core"].body


def test_render_escapes_per_literal_kind():
    out = sb.render('(a "<P>/x") (b #"<P>/.*\\.sb$") ; <P> in a comment', {"P": "/v/a.b+c"})
    assert out == '(a "/v/a.b+c/x") (b #"/v/a\\.b\\+c/.*\\.sb$") ; <P> in a comment'


@pytest.mark.parametrize("tmpl", ["(a <P>)", '(a "<Q>")', '(a "<P>'])
def test_render_fails_closed(tmpl):
    with pytest.raises(sb.SandboxError):
        sb.render(tmpl, {"P": "/x"})


@pytest.mark.parametrize("bad", ['/tmp/a"b', "/tmp/a\\b", "/tmp/a\nb"])
def test_unrepresentable_paths_are_refused(bad):
    with pytest.raises(sb.SandboxError):
        sb.real_path(bad)


@needs_sandbox
def test_placeholders_are_substituted_as_resolved_paths(base):
    link = base / "link"
    link.symlink_to(base / "kernel")
    prof = sb.core_profile(repo=base / "repo", face_data=base / "data", vault=base / "vault", face_kernel=link)
    assert f'(subpath "{(base / "kernel").resolve()}")' in prof and str(link) not in prof
    assert "<" not in prof.split("\n", 1)[1].replace("<REPO>", "")  # only the template comment mentions <REPO>


@needs_sandbox
def test_q17_guard_rejects_profiles_missing_either_half(base):
    good = sb.core_profile(
        repo=base / "repo", face_data=base / "data", vault=base / "vault", face_kernel=base / "kernel"
    )
    sb._check_q17(good)
    with pytest.raises(sb.SandboxError):
        sb._check_q17(good.replace("file-write-flags ", ""))
    with pytest.raises(sb.SandboxError):
        sb._check_q17(good.replace('(literal "/usr/bin/chflags")', ""))


def test_generation_fails_closed_without_system_sb(base, monkeypatch):
    monkeypatch.setattr(sb, "SYSTEM_SB", base / "missing.sb")
    with pytest.raises(sb.SandboxError, match="fails closed"):
        sb.worker_profile(cap_dir=base / "cap", worker_tmp=base / "wtmp", face_kernel=base / "kernel", network=False)


def _worker(base: Path, network: bool) -> Path:
    text = sb.worker_profile(
        cap_dir=base / "cap", worker_tmp=base / "wtmp", face_kernel=base / "kernel", network=network
    )
    return sb.write_profile(base / "kernel" / "run" / f"worker-{network}.sb", text)


@needs_sandbox
def test_worker_profile_passes_every_probe(base):
    rep = sb.run_probe(
        "worker.sb",
        _worker(base, False),
        kernel_dir=base / "kernel",
        ui_sock=base / "kernel" / "run" / "kernel-ui.sock",
        cwd=base / "wtmp",
    )
    assert rep.ok, rep.failures
    assert rep.results["started"] is True
    assert all(rep.results[c] == "denied" for c in sb.PROBE_CHECKS)


@needs_sandbox
def test_probe_suite_catches_a_weaker_profile(base):
    """The probes are not vacuous: a network-enabled worker profile must fail the outbound probe."""
    rep = sb.run_probe(
        "worker-net.sb",
        _worker(base, True),
        kernel_dir=base / "kernel",
        ui_sock=base / "kernel" / "run" / "kernel-ui.sock",
        cwd=base / "wtmp",
    )
    assert not rep.ok
    assert [f.split(":")[0] for f in rep.failures] == ["outbound_network"]


@needs_sandbox
def test_probe_suite_fails_closed_when_probe_cannot_start(base):
    prof = sb.write_profile(base / "kernel" / "run" / "deny.sb", "(version 1)\n(deny default)\n")
    rep = sb.run_probe("deny.sb", prof, kernel_dir=base / "kernel", ui_sock=base / "kernel" / "run" / "k.sock")
    assert not rep.ok and "did not start" in rep.failures[0]


@needs_sandbox
def test_failed_probe_puts_kernel_in_safe_mode_and_refuses_execution():
    async def body():
        async with booted(run_probes=True) as b:
            reports = {r.profile: r for r in b.kernel.probe_reports}
            assert reports["worker.sb"].ok
            if reports["core.sb"].ok:
                pytest.skip("core.sb probe passes with this interpreter; safe-mode path covered elsewhere")
            assert b.kernel.safe_mode
            res = await b.execute("notes.fixture_net_none", {"host": "127.0.0.1", "port": 9})
            assert res["status"] == "denied" and res["error"]["code"] == "kernel.safe_mode"

    asyncio.run(body())


@needs_sandbox
@pytest.mark.xfail(
    strict=False,  # observed failing with Homebrew Python on the VM; other interpreters untested
    reason="spec-conflict: verbatim core.sb (02 §3.1) lacks file-read-metadata on the interpreter's ancestor dirs "
    "(e.g. /opt for Homebrew), so the interpreter cannot start; kernel fails closed into safe mode",
)
def test_core_profile_passes_every_probe(base):
    prof = sb.core_profile(
        repo=base / "repo", face_data=base / "data", vault=base / "vault", face_kernel=base / "kernel"
    )
    path = sb.write_profile(base / "kernel" / "run" / "core.sb", prof)
    rep = sb.run_probe("core.sb", path, kernel_dir=base / "kernel", ui_sock=base / "kernel" / "run" / "kernel-ui.sock")
    assert rep.ok, rep.failures


@pytest.mark.needs_real_mac
@pytest.mark.xfail(reason="KER-T01 needs the installed, uchg-flagged kernel tree on Adam's Mac", run=False)
def test_ker_t01_probe_suite_on_installed_kernel():
    raise AssertionError("run on a real Mac after the install script (ARC-005)")
