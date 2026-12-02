"""Paste-ready output: Word captions, notes, alignment and alt text; sample menus."""

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from ria.reporting import menus
from ria.reporting.tables import Reporter
from ria.reporting.word import ROUNDING, table_note, write_word


@pytest.fixture(scope="module")
def ria_doc(results, tmp_path_factory):
    tables = Reporter(results).all()
    path = write_word(tables, tmp_path_factory.mktemp("w") / "t.docx", "Title", "Subtitle.")
    return tables, Document(path)


def test_captions_are_word_captions_with_seq_fields(ria_doc):
    tables, doc = ria_doc
    caps = [p for p in doc.paragraphs if p.style.name == "Caption"]
    assert len(caps) == len(tables)
    for p in caps:
        fld = p._p.find(qn("w:fldSimple"))
        assert fld is not None and "SEQ Table" in fld.get(qn("w:instr"))


def test_numeric_headers_align_with_their_numbers(ria_doc):
    tables, doc = ria_doc
    t = doc.tables[0]  # summary: label column, then fiscal years and a total
    aligns = [c.paragraphs[0].alignment for c in t.rows[0].cells]
    assert aligns[0] == WD_ALIGN_PARAGRAPH.LEFT and set(aligns[1:]) == {WD_ALIGN_PARAGRAPH.RIGHT}


def test_rounding_caveat_only_where_there_are_totals(results):
    for t in Reporter(results).all():
        assert (ROUNDING in table_note(t)) <= bool(t.total_rows), t.key


def test_every_provision_with_a_cost_has_a_detail_table(results):
    keys = {t.key for t in Reporter(results).all()}
    for key in ("reformulation", "section5", "section6", "section7_sbp", "section7_nslp", "section7_providers", "section8",
                "section10", "section11_premium", "section11_buildup", "section13", "qualitative", "labor_derivation", "admin_wage"):
        assert key in keys, key


def test_sample_menus_meet_the_checkable_requirements():
    m = menus.load()
    c = menus.checks(m).set_index("Requirement")
    assert (c["Proposed week"] == 0).all(), c
    assert c["Current week"].sum() > 0  # the current week shows what changes
    assert set(m["program"]) == {"NSLP", "SBP"}
    assert all(len(g) == 5 for _, g in m.groupby(["program", "component"]) if _[1] != "Meat/meat alternate")


def test_sample_menus_reject_bad_input(tmp_path):
    m = menus.load()
    bad = m.copy()
    bad.loc[0, "provisions"] = ""
    path = tmp_path / "m.csv"
    bad.to_csv(path, index=False)
    with pytest.raises(ValueError, match="without a provision"):
        menus.load(path)
    bad = m.copy()
    bad.loc[0, "proposed_flags"] = "deep_fried"
    bad.to_csv(path, index=False)
    with pytest.raises(ValueError, match="unknown flags"):
        menus.load(path)


def test_generated_files_name_the_office_as_author(ria_doc, results, tmp_path):
    from openpyxl import load_workbook

    from ria.reporting.excel import write_excel
    from ria.reporting.metadata import AUTHOR

    props = ria_doc[1].core_properties
    assert props.author == props.last_modified_by == AUTHOR
    assert "python-docx" not in props.comments
    path = write_excel(results, Reporter(results).all()[:2], tmp_path / "t.xlsx")
    book = load_workbook(path, read_only=True).properties
    assert book.creator == book.lastModifiedBy == AUTHOR
