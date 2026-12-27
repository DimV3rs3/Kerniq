"""Office plugin round-trip: create/edit/read across formats + legacy refusal.

Plugin tests live in the plugin's own folder — the Kerniq core repo keeps
only its own tests.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

from Kerniq.tools.filesystem import FileSystemTools
from Kerniq.tools.registry import ToolRegistry

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def _engine():
    spec = importlib.util.spec_from_file_location(
        "kerniq_office_engine_plugin_test", PLUGIN_DIR / "engine.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_office_roundtrip_and_plain_text_refusal(tmp_path):
    engine = _engine()
    docx = tmp_path / "note.docx"
    created = engine.create_document(docx, {
        "paragraphs": [
            {"text": "Title", "style": "Heading1", "font": "Calibri", "size_pt": 18, "bold": True},
            {"text": "Body", "font": "Times New Roman", "size_pt": 12},
        ],
        "tables": [{"cells": [["A", "B"], ["C", "D"]]}],
    })
    assert created["tables"][0]["n"] == 1
    assert created["tables"][0]["rows"] == 2 and created["tables"][0]["cols"] == 2
    assert created["paragraphs"][0]["style"] == "Heading1"
    assert created["paragraphs"][0]["font"] == "Calibri"
    assert created["paragraphs"][0]["size_pt"] == 18
    edited = engine.edit_document(docx, [
        {"op": "set_cell", "table": 1, "row": 2, "col": 2, "text": "Z", "font": "Calibri", "size_pt": 14, "bold": True},
        {"op": "set_paragraph", "index": 2, "text": "Changed", "style": "Heading2", "font": "Calibri", "size_pt": 13},
        {"op": "add_paragraph", "text": "After", "style": "Normal"},
    ])
    assert edited["tables"][0]["cells"][1][1] == "Z"
    assert edited["paragraphs"][1]["text"] == "Changed"
    assert edited["paragraphs"][1]["style"] == "Heading2"
    assert any(item["text"] == "After" for item in edited["paragraphs"])

    odt = tmp_path / "note.odt"
    engine.create_document(odt, {"paragraphs": [{"text": "Hi", "style": "Title", "font": "Liberation Sans", "size_pt": 20}], "tables": [{"cells": [["1"]]}]})
    seen = engine.read_document(odt)
    assert seen["tables"][0]["n"] == 1
    assert seen["paragraphs"][0]["style"] == "Title"
    changed = engine.edit_document(odt, [{"op": "set_cell", "table": 1, "row": 1, "col": 1, "text": "9", "bold": True}])
    assert changed["tables"][0]["cells"][0][0] == "9"

    xlsx = tmp_path / "book.xlsx"
    engine.create_document(xlsx, {"sheets": [{"name": "Sheet1", "cells": [{"row": 1, "col": 1, "value": "Name", "bold": True, "font": "Calibri", "size_pt": 12}]}]})
    sheet = engine.edit_document(xlsx, [{"op": "set_sheet_cell", "sheet": "Sheet1", "row": 2, "col": 1, "value": 5}])
    values = {(cell["row"], cell["col"]): cell["value"] for cell in sheet["sheets"][0]["cells"]}
    assert values[(1, 1)] == "Name"
    assert values[(2, 1)] == 5

    pptx = tmp_path / "deck.pptx"
    engine.create_document(pptx, {"slides": [{"title": "One", "body": "Hello", "font": "Calibri"}]})
    slides = engine.edit_document(pptx, [{"op": "add_slide", "title": "Two", "body": "More"}])
    assert [item["title"] for item in slides["slides"]] == ["One", "Two"]

    ods = tmp_path / "book.ods"
    engine.create_document(ods, {"sheets": [{"name": "Data", "cells": [{"row": 1, "col": 2, "value": "q"}]}]})
    ods_row = engine.read_document(ods)
    assert ods_row["sheets"][0]["cells"][0]["value"] == "q"
    odp = tmp_path / "deck.odp"
    engine.create_document(odp, {"slides": [{"title": "Slide", "body": "Body"}]})
    assert engine.read_document(odp)["slides"][0]["title"] == "Slide"

    try:
        engine.create_document(tmp_path / "old.doc", {})
    except engine.OfficeError as exc:
        assert "legacy" in str(exc).lower() or ".docx" in str(exc)
    else:
        raise AssertionError("legacy doc was accepted")

    fs = FileSystemTools(str(tmp_path))
    reg = ToolRegistry()
    for tool in fs.get_tools():
        reg.register_tool(tool)

    async def refuse():
        created_file = await reg.get_tool("create_file").execute({"path": "bad.docx", "content": "x", "tool_call_id": "1"}, None)
        assert created_file.status == "error"
        assert "office" in created_file.human_readable.lower()
        assert not (tmp_path / "bad.docx").exists()

    asyncio.run(refuse())
