"""Book exporter: generates print-ready HTML, PDF (headless Chromium/Edge or WeasyPrint), and DOCX."""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from studio.config import BookConfig
from studio.parser import Document, WorkspaceIndex, resolve_image_path
from studio.thai_typography import fix_thai_text

RASTER_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tiff"}


def _find_headless_browser() -> str | None:
    """Locate Chrome, Edge, or Chromium executable for high-fidelity HTML-to-PDF rendering."""
    candidates = [
        # Windows Chrome first (exits cleanly in headless mode), then Edge
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        # macOS
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    for cmd in ("chromium", "chromium-browser", "google-chrome", "msedge"):
        found = shutil.which(cmd)
        if found:
            return found
    return None


class BookExporter:
    """Exports the book project into HTML, PDF, and DOCX."""

    def __init__(self, config: BookConfig, workspace: WorkspaceIndex) -> None:
        self.config = config
        self.workspace = workspace
        self.config.output_dir.mkdir(parents=True, exist_ok=True)

    def _ordered_chapters(self) -> list[Document]:
        self.workspace.refresh()
        chapters: list[Document] = []
        if self.config.chapters:
            for ch_rel in self.config.chapters:
                norm = Path(ch_rel).as_posix()
                if norm in self.workspace.documents:
                    chapters.append(self.workspace.documents[norm])
        else:
            chapters = [
                d for d in self.workspace.documents.values() if d.section == "manuscript"
            ]
        return chapters

    def _wiki_entries(self) -> list[Document]:
        return [d for d in self.workspace.documents.values() if d.section == "wiki"]

    def _build_font_face_css(self) -> str:
        """Generate @font-face declarations for bundled Sarabun OpenType TTFs."""
        fonts_dir = self.config.fonts_dir
        if not fonts_dir.exists():
            return ""
        mapping = [
            ("Sarabun-Regular.ttf", 400, "normal"),
            ("Sarabun-Bold.ttf", 700, "normal"),
            ("Sarabun-Italic.ttf", 400, "italic"),
            ("Sarabun-BoldItalic.ttf", 700, "italic"),
        ]
        rules: list[str] = []
        for filename, weight, style in mapping:
            fpath = fonts_dir / filename
            if fpath.exists():
                rules.append(
                    f"""@font-face {{
      font-family: 'Sarabun';
      src: url('{fpath.resolve().as_uri()}') format('truetype');
      font-weight: {weight};
      font-style: {style};
      font-display: block;
    }}"""
                )
        return "\n    ".join(rules)

    def _maybe_fix_thai(self, text: str) -> str:
        return fix_thai_text(text) if self.config.normalize_thai else text

    def build_print_html(self) -> Path:
        """Assemble a complete, print-styled HTML book document."""
        chapters = self._ordered_chapters()
        wiki_docs = self._wiki_entries() if self.config.append_wiki_glossary else []

        toc_items: list[str] = []
        body_sections: list[str] = []

        # Cover page
        cover_html = ""
        if self.config.include_cover:
            cover_img_tag = ""
            if self.config.cover_image:
                cover_path = (self.config.root / self.config.cover_image).resolve()
                if cover_path.exists():
                    cover_img_tag = (
                        f'<div class="cover-art"><img src="{cover_path.as_uri()}" alt="Cover" /></div>'
                    )
            cover_html = f"""
            <section class="cover-page">
              {cover_img_tag}
              <h1 class="book-title">{html.escape(self.config.title)}</h1>
              <p class="book-subtitle">{html.escape(self.config.subtitle)}</p>
              <div class="book-meta">
                <p><strong>{html.escape(self.config.author)}</strong></p>
                <p>{html.escape(self.config.publisher)} • v{html.escape(self.config.version)}</p>
              </div>
            </section>
            """

        # Chapters
        for idx, doc in enumerate(chapters, 1):
            anchor = f"chapter-{idx}"
            toc_items.append(f'<li><a href="#{anchor}">{html.escape(self._maybe_fix_thai(doc.title))}</a></li>')
            rendered = self._maybe_fix_thai(self.workspace.render_html(doc, image_url_mode="print"))
            body_sections.append(
                f'<section class="chapter" id="{anchor}">{rendered}</section>'
            )

        # Optional Wiki Appendix
        if wiki_docs:
            toc_items.append('<li><a href="#wiki-appendix">ภาคผนวก: ฐานความรู้ (Wiki Glossary)</a></li>')
            wiki_blocks: list[str] = [
                '<section class="chapter" id="wiki-appendix">',
                "<h1>ภาคผนวก: ฐานความรู้ (Wiki Glossary)</h1>",
            ]
            for wdoc in wiki_docs:
                rendered = self._maybe_fix_thai(self.workspace.render_html(wdoc, image_url_mode="print"))
                badge = "MediaWiki" if wdoc.fmt == "mediawiki" else "Markdown"
                wiki_blocks.append(
                    f'<article class="wiki-entry">'
                    f'<div class="wiki-entry-header"><h2>{html.escape(self._maybe_fix_thai(wdoc.title))}</h2>'
                    f'<span class="badge">{badge} • {html.escape(wdoc.category)}</span></div>'
                    f"{rendered}</article>"
                )
            wiki_blocks.append("</section>")
            body_sections.append("\n".join(wiki_blocks))

        toc_html = ""
        if self.config.include_toc and toc_items:
            toc_html = f"""
            <section class="toc-page">
              <h1>สารบัญ (Table of Contents)</h1>
              <ol class="toc-list">{''.join(toc_items)}</ol>
            </section>
            """

        font_face_css = self._build_font_face_css()

        full_html = f"""<!DOCTYPE html>
<html lang="{html.escape(self.config.language)}">
<head>
  <meta charset="utf-8" />
  <title>{html.escape(self.config.title)}</title>
  <style>
    {font_face_css}
    @page {{
      size: {html.escape(self.config.page_size)};
      margin: 20mm 18mm 22mm 18mm;
      @bottom-center {{
        content: counter(page);
        font-size: 9pt;
        color: #64748b;
      }}
    }}
    @page :first {{
      @bottom-center {{ content: none; }}
    }}
    body {{
      font-family: {self.config.font_family};
      font-size: 11.5pt;
      line-height: 1.85;
      color: #1e293b;
      margin: 0;
      padding: 0;
      font-feature-settings: "kern" 1, "liga" 1, "mark" 1, "mkmk" 1;
      text-rendering: optimizeLegibility;
    }}
    .cover-page {{
      page-break-after: always;
      text-align: center;
      padding-top: 24px;
    }}
    .cover-art img {{
      max-width: 72%;
      max-height: 420px;
      border-radius: 10px;
      box-shadow: 0 10px 28px rgba(15, 23, 42, 0.18);
      margin-bottom: 24px;
    }}
    .book-title {{
      font-size: 24pt;
      margin: 0 0 8px 0;
      color: #0f172a;
    }}
    .book-subtitle {{
      font-size: 12pt;
      color: #475569;
      margin: 0 0 28px 0;
    }}
    .book-meta {{
      font-size: 10.5pt;
      color: #334155;
      border-top: 1px solid #cbd5e1;
      padding-top: 14px;
      margin-top: 18px;
    }}
    .toc-page {{
      page-break-after: always;
    }}
    .toc-list {{
      padding-left: 20px;
      line-height: 2;
    }}
    .toc-list a {{
      color: #0f172a;
      text-decoration: none;
    }}
    .chapter {{
      page-break-before: always;
    }}
    h1 {{ font-size: 18pt; color: #0f172a; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; }}
    h2 {{ font-size: 14pt; color: #1e3a8a; margin-top: 20px; }}
    h3 {{ font-size: 12pt; color: #334155; }}
    p {{ margin: 0 0 10px 0; text-align: justify; }}
    img {{ max-width: 100%; height: auto; display: block; margin: 14px auto; border-radius: 6px; }}
    blockquote {{
      border-left: 4px solid #38bdf8;
      background: #f8fafc;
      margin: 14px 0;
      padding: 10px 14px;
      color: #334155;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      margin: 14px 0;
      font-size: 9.8pt;
    }}
    th, td {{
      border: 1px solid #cbd5e1;
      padding: 6px 8px;
      text-align: left;
    }}
    th {{ background: #f1f5f9; }}
    code {{
      background: #f1f5f9;
      padding: 1px 4px;
      border-radius: 4px;
      font-size: 9.5pt;
    }}
    .wiki-infobox {{
      border: 1px solid #cbd5e1;
      background: #f8fafc;
      border-radius: 6px;
      padding: 10px;
      margin-bottom: 14px;
    }}
    .infobox-title {{
      font-weight: 700;
      font-size: 10pt;
      color: #0369a1;
      margin-bottom: 6px;
    }}
    .wiki-entry {{
      margin-bottom: 22px;
      padding-bottom: 14px;
      border-bottom: 1px dashed #cbd5e1;
    }}
    .wiki-entry-header {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
    }}
    .badge {{
      font-size: 8.5pt;
      background: #e0f2fe;
      color: #0369a1;
      padding: 2px 8px;
      border-radius: 999px;
    }}
    .wikilink-print {{
      font-weight: 600;
      color: #0369a1;
    }}
  </style>
</head>
<body>
  {cover_html}
  {toc_html}
  {''.join(body_sections)}
</body>
</html>
"""
        html_path = self.config.output_dir / f"{self.config.filename_prefix}.html"
        html_path.write_text(full_html, encoding="utf-8")
        return html_path

    def export_pdf(self) -> Path:
        """Export the book to PDF using headless Edge/Chrome (or WeasyPrint fallback)."""
        html_path = self.build_print_html()
        pdf_path = self.config.output_dir / f"{self.config.filename_prefix}.pdf"

        browser = _find_headless_browser()
        if browser:
            if pdf_path.exists():
                pdf_path.unlink()
            with tempfile.TemporaryDirectory(prefix="book_studio_pdf_", ignore_cleanup_errors=True) as tmp_profile:
                cmd = [
                    browser,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-sandbox",
                    "--disable-extensions",
                    "--disable-background-networking",
                    "--no-first-run",
                    "--no-pdf-header-footer",
                    f"--user-data-dir={tmp_profile}",
                    f"--print-to-pdf={pdf_path}",
                    html_path.resolve().as_uri(),
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                deadline = time.monotonic() + 30.0
                last_size = -1
                stable_ticks = 0
                try:
                    while time.monotonic() < deadline:
                        if proc.poll() is not None:
                            break
                        if pdf_path.exists():
                            size = pdf_path.stat().st_size
                            if size > 0 and size == last_size:
                                stable_ticks += 1
                                if stable_ticks >= 2:
                                    break
                            else:
                                last_size = size
                                stable_ticks = 0
                        time.sleep(0.4)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
            if pdf_path.exists() and pdf_path.stat().st_size > 0:
                return pdf_path
            raise RuntimeError("Headless browser failed to produce PDF")

        # Fallback: try WeasyPrint if installed
        try:
            from weasyprint import HTML  # type: ignore

            HTML(filename=str(html_path)).write_pdf(str(pdf_path))
            return pdf_path
        except ImportError as exc:
            raise RuntimeError(
                "No headless Chromium/Edge browser or WeasyPrint found. "
                f"Printable HTML was generated at: {html_path}"
            ) from exc

    def export_docx(self) -> Path:
        """Export the book to a formatted Microsoft Word (.docx) document."""
        chapters = self._ordered_chapters()
        wiki_docs = self._wiki_entries() if self.config.append_wiki_glossary else []

        docx = DocxDocument()

        # Configure base Normal font
        normal_style = docx.styles["Normal"]
        normal_style.font.name = self.config.docx_font
        normal_style.font.size = Pt(14)

        # Cover page
        if self.config.include_cover:
            p_title = docx.add_paragraph()
            p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run_t = p_title.add_run(self.config.title)
            run_t.bold = True
            run_t.font.size = Pt(28)
            run_t.font.color.rgb = RGBColor(15, 23, 42)

            if self.config.subtitle:
                p_sub = docx.add_paragraph()
                p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run_s = p_sub.add_run(self.config.subtitle)
                run_s.font.size = Pt(16)
                run_s.font.color.rgb = RGBColor(71, 85, 105)

            p_meta = docx.add_paragraph()
            p_meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_meta.add_run(f"\n{self.config.author}\n{self.config.publisher} • v{self.config.version}")

            if self.config.cover_image:
                cover_path = (self.config.root / self.config.cover_image).resolve()
                if cover_path.exists() and cover_path.suffix.lower() in RASTER_IMAGE_EXTS:
                    p_img = docx.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.add_run().add_picture(str(cover_path), width=Inches(3.8))

            docx.add_page_break()

        # Simple Table of Contents list
        if self.config.include_toc:
            docx.add_heading("สารบัญ (Table of Contents)", level=1)
            for idx, ch in enumerate(chapters, 1):
                docx.add_paragraph(f"{idx}. {ch.title}", style="List Number")
            if wiki_docs:
                docx.add_paragraph("ภาคผนวก: ฐานความรู้ (Wiki Glossary)", style="List Bullet")
            docx.add_page_break()

        # Render each chapter
        for idx, doc in enumerate(chapters):
            if idx > 0:
                docx.add_page_break()
            self._append_markdown_to_docx(docx, doc)

        # Optional Wiki Appendix
        if wiki_docs:
            docx.add_page_break()
            docx.add_heading("ภาคผนวก: ฐานความรู้ (Wiki Glossary)", level=1)
            for wdoc in wiki_docs:
                docx.add_heading(f"{wdoc.title} ({wdoc.fmt})", level=2)
                if wdoc.infobox:
                    table = docx.add_table(rows=len(wdoc.infobox), cols=2)
                    table.style = "Table Grid"
                    for r_idx, (k, v) in enumerate(wdoc.infobox.items()):
                        table.cell(r_idx, 0).text = str(k)
                        table.cell(r_idx, 1).text = str(v)
                self._append_markdown_to_docx(docx, wdoc)

        docx_path = self.config.output_dir / f"{self.config.filename_prefix}.docx"
        docx.save(str(docx_path))
        return docx_path

    def _append_markdown_to_docx(self, docx: DocxDocument, doc: Document) -> None:
        body = self._maybe_fix_thai(doc.body_markdown)
        lines = body.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].rstrip()
            stripped = line.strip()

            if not stripped:
                i += 1
                continue

            # Markdown table block
            if stripped.startswith("|") and i + 1 < len(lines) and "---" in lines[i + 1]:
                table_lines = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    table_lines.append(lines[i].strip())
                    i += 1
                parsed_rows = [
                    [c.strip() for c in row.strip("|").split("|")]
                    for idx, row in enumerate(table_lines)
                    if idx != 1
                ]
                if parsed_rows:
                    cols = max(len(r) for r in parsed_rows)
                    tbl = docx.add_table(rows=len(parsed_rows), cols=cols)
                    tbl.style = "Table Grid"
                    for r_idx, r in enumerate(parsed_rows):
                        for c_idx, val in enumerate(r):
                            tbl.cell(r_idx, c_idx).text = self._clean_inline(val)
                continue

            # Headings
            m_head = re.match(r"^(#{1,4})\s+(.+)$", stripped)
            if m_head:
                level = min(len(m_head.group(1)), 4)
                docx.add_heading(self._clean_inline(m_head.group(2)), level=level)
                i += 1
                continue

            # Standalone image: ![alt](path)
            m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
            if m_img:
                alt, ref = m_img.group(1), m_img.group(2).strip()
                resolved = resolve_image_path(ref, doc.abs_path, self.config)
                if resolved and resolved.suffix.lower() in RASTER_IMAGE_EXTS:
                    p_img = docx.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.add_run().add_picture(str(resolved), width=Inches(4.8))
                    if alt:
                        p_cap = docx.add_paragraph(alt)
                        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                else:
                    rel_label = (
                        resolved.relative_to(self.config.root).as_posix()
                        if resolved
                        else ref
                    )
                    p_note = docx.add_paragraph(f"[รูปภาพ: {alt or Path(ref).name} — ไฟล์: {rel_label}]")
                    p_note.alignment = WD_ALIGN_PARAGRAPH.CENTER
                i += 1
                continue

            # Bullet list
            m_ul = re.match(r"^[-*]\s+(.+)$", stripped)
            if m_ul:
                p = docx.add_paragraph(style="List Bullet")
                self._add_formatted_runs(p, m_ul.group(1))
                i += 1
                continue

            # Numbered list
            m_ol = re.match(r"^\d+\.\s+(.+)$", stripped)
            if m_ol:
                p = docx.add_paragraph(style="List Number")
                self._add_formatted_runs(p, m_ol.group(1))
                i += 1
                continue

            # Blockquote
            if stripped.startswith(">"):
                p = docx.add_paragraph()
                p.paragraph_format.left_indent = Inches(0.4)
                run = p.add_run(self._clean_inline(stripped.lstrip(">").strip()))
                run.italic = True
                i += 1
                continue

            # Normal paragraph
            p = docx.add_paragraph()
            self._add_formatted_runs(p, stripped)
            i += 1

    @staticmethod
    def _clean_inline(text: str) -> str:
        text = re.sub(r"\[\[([^|\]]+)\|([^\]]+)\]\]", r"\2", text)
        text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        text = re.sub(r"\*(.+?)\*", r"\1", text)
        text = re.sub(r"`(.+?)`", r"\1", text)
        return text

    @staticmethod
    def _add_formatted_runs(paragraph, text: str) -> None:
        # Normalize wikilinks first
        text = re.sub(r"\[\[([^|\]]+)\|([^\]]+)\]\]", r"\2", text)
        text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
        # Split on **bold** and `code`
        tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
        for tok in tokens:
            if not tok:
                continue
            if tok.startswith("**") and tok.endswith("**"):
                r = paragraph.add_run(tok[2:-2])
                r.bold = True
            elif tok.startswith("`") and tok.endswith("`"):
                r = paragraph.add_run(tok[1:-1])
                r.font.name = "Consolas"
            else:
                paragraph.add_run(tok)
