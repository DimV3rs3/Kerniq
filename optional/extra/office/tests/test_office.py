"""Office follows the folder-tool plugin standard and can read the sample files."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

from Kerniq.plugins.base import PluginContext
from Kerniq.plugins.manager import PluginManager
from Kerniq.tools.registry import ToolRegistry


def _tools_module():
    path = Path(__file__).resolve().parents[1] / "tools" / "__init__.py"
    spec = importlib.util.spec_from_file_location("kerniq_office_tools_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_office_discovers_and_exposes_its_tools():
    plugins_root = Path(__file__).resolve().parents[2]
    registry = ToolRegistry()
    manager = PluginManager(
        lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry)
    )

    async def run():
        await manager.discover_and_load(plugins_root)
        return manager.plugins.get("office")

    plugin = asyncio.run(run())
    assert plugin is not None
    assert manager.manifests["office"].plugin_id == "office"
    names = {tool.name for tool in registry.agent_tools()}
    assert {"office_inspect", "office_read", "office_create", "office_edit"} <= names


def test_office_reads_the_sample_documents_through_virtual_paths():
    module = _tools_module()
    # Hermetic fixtures: this test used to read personal files from the
    # repo workspace, which do not exist on a fresh install or on the
    # server. Create small documents instead.
    import tempfile

    try:
        import openpyxl
    except ImportError:
        openpyxl = None

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        workspace = root / "workspace"
        workspace.mkdir()

        xlsx_path = workspace / "отчёт_проверки.xlsx"
        if openpyxl is not None:
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.title = "Data"
            sheet.append(["name", "value"])
            sheet.append(["alpha", 1])
            sheet.append(["beta", 2])
            book.save(xlsx_path)

        docx_path = workspace / "документ.docx"
        try:
            import docx as python_docx
        except ImportError:
            python_docx = None
        if python_docx is not None:
            document = python_docx.Document()
            document.add_paragraph("Отчёт проверки")
            document.save(docx_path)

        class Context:
            pass

        Context.workspace = str(workspace)

        engine = module._engine()
        if openpyxl is not None:
            xlsx = module._safe("./workspace/отчёт_проверки.xlsx", Context(), must_exist=True)
            book_data = engine.read_document(xlsx)
            assert book_data.get("sheets")
            info = engine.inspect_document(xlsx)
            assert "words" in info
        if python_docx is not None:
            docx = module._safe("./workspace/документ.docx", Context(), must_exist=True)
            document_data = engine.read_document(docx)
            assert document_data.get("paragraphs") or document_data.get("tables")
