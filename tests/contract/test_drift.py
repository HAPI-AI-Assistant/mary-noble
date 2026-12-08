"""DAT-007 / KER-001: committed schemas, models, migrations and the core vendored copy match the spec."""

import gen_schemas


def test_no_drift_between_spec_and_committed_artifacts(tmp_path):
    gen_schemas.build(tmp_path)
    assert gen_schemas.drift(tmp_path) == []


def test_check_mode_exit_code():
    assert gen_schemas.main(["--check"]) == 0


def test_diff_trees_detects_edit_addition_and_removal(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for root in (a, b):
        (root / "sub").mkdir(parents=True)
        (root / "sub" / "same.py").write_text("x = 1\n")
        (root / "edited.py").write_text("y = 1\n")
    (b / "edited.py").write_text("y = 2\n")
    (a / "only_expected.json").write_text("{}")
    (b / "only_actual.json").write_text("{}")
    problems = gen_schemas.diff_trees(a, b)
    assert sorted(p.split(":")[0] for p in problems) == ["differs", "missing", "unexpected"]


def test_vendored_core_copy_is_importable_and_equivalent():
    import core.schemas as c
    import kernel.face_schemas as k

    assert c.SCHEMA_NAMES == k.SCHEMA_NAMES
    for name in k.SCHEMA_NAMES:
        assert c.load_schema(name) == k.load_schema(name)
