"""Check that key figures quoted in the RIA methods match the model."""

from ria import paths

METHODS = paths.REPO_ROOT / "docs" / "ria" / "methods.md"


def test_methods_quotes_the_current_lunch_labor_change(ctx):
    from ria.crosscutting import labor
    lunch = labor.differences(ctx)["lunch"]
    text = METHODS.read_text(encoding="utf-8")
    assert f"${lunch:.3f}" in text, f"methods.md does not quote the lunch labor change ${lunch:.3f}"
