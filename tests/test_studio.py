"""Automated tests for Book Studio parser, Mini RAG, exporters, and Web API."""

from pathlib import Path

from fastapi.testclient import TestClient

from studio.config import BookConfig
from studio.exporter import BookExporter
from studio.parser import WorkspaceIndex
from studio.rag import MiniRAG
from studio.server import create_app
from studio.thai_typography import audit_thai_text, fix_thai_text

ROOT = Path(__file__).resolve().parent.parent


def test_workspace_parses_md_and_mediawiki_with_backlinks():
    cfg = BookConfig.load(ROOT)
    ws = WorkspaceIndex(cfg)

    assert "manuscript/01-chapter-one.md" in ws.documents
    assert "wiki/characters/sample-persona.wiki" in ws.documents
    assert "wiki/references/research-notes.mediawiki" in ws.documents

    persona = ws.documents["wiki/characters/sample-persona.wiki"]
    assert persona.fmt == "mediawiki"
    assert "name" in persona.infobox
    # Backlinks from manuscript/00-preface.md and 01-chapter-one.md
    assert len(persona.backlinks) >= 1


def test_local_mini_rag_thai_and_english_search():
    cfg = BookConfig.load(ROOT)
    ws = WorkspaceIndex(cfg)
    rag = MiniRAG(cfg, ws)
    stats = rag.rebuild_index()
    assert stats["documents"] >= 5
    assert stats["chunks"] >= 5

    # Thai query
    hits_th = rag.search("อารยา บรรณาธิการ")
    assert len(hits_th) >= 1
    assert any("sample-persona.wiki" in h.rel_path for h in hits_th)

    # English query
    hits_en = rag.search("Single Source of Truth")
    assert len(hits_en) >= 1
    assert any("modern-book-workflow.md" in h.rel_path for h in hits_en)


def test_export_html_docx_and_pdf():
    cfg = BookConfig.load(ROOT)
    ws = WorkspaceIndex(cfg)
    exporter = BookExporter(cfg, ws)

    html_path = exporter.build_print_html()
    assert html_path.exists() and html_path.stat().st_size > 500

    docx_path = exporter.export_docx()
    assert docx_path.exists() and docx_path.stat().st_size > 2000

    pdf_path = exporter.export_pdf()
    assert pdf_path.exists() and pdf_path.stat().st_size > 5000


def test_web_api_endpoints():
    app = create_app(ROOT)
    client = TestClient(app)

    r_overview = client.get("/api/overview")
    assert r_overview.status_code == 200
    data = r_overview.json()
    assert len(data["manuscript"]) >= 3
    assert len(data["wiki"]) >= 3
    assert len(data["images"]) >= 3

    r_search = client.get("/api/search", params={"q": "Mini RAG"})
    assert r_search.status_code == 200
    assert len(r_search.json()["hits"]) >= 1

    r_ask = client.post("/api/ask", json={"question": "อารยามีบทบาทอะไร", "use_ai": False})
    assert r_ask.status_code == 200
    assert r_ask.json()["mode"] == "local"


def test_thai_tone_mark_and_vowel_overlap_fixer():
    # Intentionally malformed Thai sequences that cause tone/vowel collision in PDFs:
    # 1) Tone mark before upper vowel: ก + ่ + ี -> กี่
    # 2) Sara Am before tone mark: น + ำ + ้ -> น้ำ, ก + ำ + ่ -> ก่ำ
    # 3) Decomposed Sara Am: ค + ํ + ่ + า -> ค่ำ
    # 4) Double Sara E: เ + เ + บ + บ -> แบบ
    # 5) Duplicate tone mark: ป + ี + ่ + ่ -> ปี่
    broken = "ก\u0E48\u0E35 น\u0E33\u0E49 ก\u0E33\u0E48 ค\u0E4D\u0E48\u0E32 \u0E40\u0E40บบ ป\u0E35\u0E48\u0E48"
    report = audit_thai_text(broken)
    assert report.tone_before_vowel == 1
    assert report.sara_am_order == 2
    assert report.decomposed_sara_am == 1
    assert report.double_sara_e == 1
    assert report.duplicate_marks == 1

    fixed = fix_thai_text(broken)
    assert fixed == "กี่ น้ำ ก่ำ ค่ำ แบบ ปี่"
    assert audit_thai_text(fixed).total_issues == 0


def test_sarabun_font_bundled_and_embedded_in_print_html():
    cfg = BookConfig.load(ROOT)
    assert (cfg.fonts_dir / "Sarabun-Regular.ttf").exists()
    assert (cfg.fonts_dir / "Sarabun-Bold.ttf").exists()

    ws = WorkspaceIndex(cfg)
    exporter = BookExporter(cfg, ws)
    html_text = exporter.build_print_html().read_text(encoding="utf-8")
    assert "@font-face" in html_text
    assert "Sarabun-Regular.ttf" in html_text
    assert '"mark" 1, "mkmk" 1' in html_text
