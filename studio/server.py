"""Lightweight FastAPI Web UI for reading/editing Wiki & Manuscript, Mini RAG search, and PDF/DOCX export."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from studio.config import BookConfig
from studio.exporter import BookExporter
from studio.parser import SUPPORTED_EXTENSIONS, WorkspaceIndex, slugify
from studio.rag import MiniRAG


class SaveDocRequest(BaseModel):
    rel_path: str
    content: str


class CreateDocRequest(BaseModel):
    section: str  # "manuscript" or "wiki"
    title: str
    fmt: str = "md"  # "md", "wiki", "mediawiki"
    category: str = "concepts"


class AskRequest(BaseModel):
    question: str
    use_ai: bool = True
    top_k: int = 5


def create_app(root: str | Path | None = None) -> FastAPI:
    config = BookConfig.load(root)
    workspace = WorkspaceIndex(config)
    rag = MiniRAG(config, workspace)
    exporter = BookExporter(config, workspace)
    rag.rebuild_index()

    app = FastAPI(title=f"{config.title} — Book Studio", version=config.version)

    @app.get("/", response_class=HTMLResponse)
    def index_page() -> str:
        return WEB_UI_HTML.replace("__BOOK_TITLE__", config.title).replace(
            "__BOOK_SUBTITLE__", config.subtitle
        )

    @app.get("/api/overview")
    def api_overview() -> dict[str, Any]:
        workspace.refresh()
        manuscript = []
        wiki = []
        for doc in workspace.documents.values():
            item = {
                "rel_path": doc.rel_path,
                "title": doc.title,
                "slug": doc.slug,
                "section": doc.section,
                "fmt": doc.fmt,
                "category": doc.category,
                "tags": doc.tags,
                "backlink_count": len(doc.backlinks),
            }
            if doc.section == "manuscript":
                manuscript.append(item)
            else:
                wiki.append(item)
        return {
            "book": {
                "title": config.title,
                "subtitle": config.subtitle,
                "author": config.author,
                "version": config.version,
            },
            "manuscript": manuscript,
            "wiki": wiki,
            "images": workspace.list_images(),
        }

    @app.get("/api/doc")
    def api_get_doc(path: str = Query(...)) -> dict[str, Any]:
        workspace.refresh()
        doc = workspace.documents.get(path)
        if not doc:
            raise HTTPException(status_code=404, detail=f"Document not found: {path}")
        return {
            "rel_path": doc.rel_path,
            "title": doc.title,
            "section": doc.section,
            "fmt": doc.fmt,
            "category": doc.category,
            "tags": doc.tags,
            "infobox": doc.infobox,
            "raw_content": doc.raw_content,
            "html": workspace.render_html(doc, image_url_mode="web"),
            "wikilinks": doc.wikilinks,
            "backlinks": [
                {"rel_path": bl, "title": workspace.documents[bl].title}
                for bl in doc.backlinks
                if bl in workspace.documents
            ],
        }

    @app.post("/api/doc/save")
    def api_save_doc(req: SaveDocRequest) -> dict[str, Any]:
        target = (config.root / req.rel_path).resolve()
        if not str(target).startswith(str(config.root)):
            raise HTTPException(status_code=400, detail="Invalid path")
        if target.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Unsupported file extension")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(req.content, encoding="utf-8")
        stats = rag.rebuild_index()
        return {"ok": True, "rel_path": req.rel_path, "index": stats}

    @app.post("/api/doc/create")
    def api_create_doc(req: CreateDocRequest) -> dict[str, Any]:
        ext = ".md" if req.fmt == "md" else (".mediawiki" if req.fmt == "mediawiki" else ".wiki")
        slug = slugify(req.title) or "untitled"
        if req.section == "manuscript":
            target = config.manuscript_dir / f"{slug}{ext}"
            starter = f"---\ntitle: {req.title}\nslug: {slug}\nstatus: draft\ntags: []\n---\n\n# {req.title}\n\nเริ่มเขียนเนื้อหาที่นี่...\n"
        else:
            cat_slug = slugify(req.category) or "general"
            target = config.wiki_dir / cat_slug / f"{slug}{ext}"
            if ext == ".md":
                starter = f"---\ntitle: {req.title}\nslug: {slug}\ncategory: {req.category}\ntags: []\n---\n\n# {req.title}\n\nบันทึกข้อมูลอ้างอิงที่นี่...\n"
            else:
                starter = (
                    f"{{{{Infobox\n| name = {req.title}\n| category = {req.category}\n}}}}\n\n"
                    f"== ภาพรวม ==\n'''{req.title}''' ...\n"
                )
        if target.exists():
            raise HTTPException(status_code=409, detail="File already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(starter, encoding="utf-8")
        rag.rebuild_index()
        rel = target.relative_to(config.root).as_posix()
        return {"ok": True, "rel_path": rel}

    @app.get("/api/search")
    def api_search(
        q: str = Query(""),
        section: str | None = Query(None),
        top_k: int = Query(6),
    ) -> dict[str, Any]:
        hits = rag.search(q, top_k=top_k, section=section)
        return {
            "query": q,
            "hits": [
                {
                    "rel_path": h.rel_path,
                    "title": h.title,
                    "section": h.section,
                    "fmt": h.fmt,
                    "heading": h.heading,
                    "snippet": h.snippet,
                    "score": h.score,
                }
                for h in hits
            ],
        }

    @app.post("/api/ask")
    def api_ask(req: AskRequest) -> dict[str, Any]:
        return rag.ask(req.question, top_k=req.top_k, use_ai=req.use_ai)

    @app.post("/api/reindex")
    def api_reindex() -> dict[str, Any]:
        return {"ok": True, "stats": rag.rebuild_index()}

    @app.post("/api/export/{fmt}")
    def api_export(fmt: str) -> dict[str, Any]:
        fmt = fmt.lower()
        try:
            if fmt == "pdf":
                out = exporter.export_pdf()
            elif fmt == "docx":
                out = exporter.export_docx()
            elif fmt == "html":
                out = exporter.build_print_html()
            else:
                raise HTTPException(status_code=400, detail="Unsupported format")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {
            "ok": True,
            "filename": out.name,
            "download_url": f"/dist/{out.name}",
            "size_bytes": out.stat().st_size,
        }

    @app.get("/dist/{filename}")
    def download_dist(filename: str) -> FileResponse:
        target = (config.output_dir / filename).resolve()
        if not target.exists() or not str(target).startswith(str(config.output_dir)):
            raise HTTPException(status_code=404, detail="Output file not found")
        return FileResponse(path=str(target), filename=target.name)

    @app.get("/assets-file/{rel_path:path}")
    def serve_asset(rel_path: str) -> FileResponse:
        target = (config.root / rel_path).resolve()
        if not target.exists() or not str(target).startswith(str(config.root)):
            raise HTTPException(status_code=404, detail="Asset not found")
        return FileResponse(path=str(target))

    return app


WEB_UI_HTML = """<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>__BOOK_TITLE__ — Book Studio</title>
  <style>
    :root {
      --bg: #0b1120;
      --panel: #111827;
      --card: #1e293b;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent2: #818cf8;
      --ok: #34d399;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: 'Sarabun', 'Leelawadee UI', system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: grid;
      grid-template-columns: 280px 1fr 340px;
      height: 100vh;
      overflow: hidden;
    }
    aside, main { overflow-y: auto; }
    .sidebar {
      background: var(--panel);
      border-right: 1px solid var(--border);
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .brand h1 { font-size: 16px; margin: 0; color: var(--accent); }
    .brand p { font-size: 12px; color: var(--muted); margin: 4px 0 0; }
    .nav-section h3 {
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: .08em;
      color: var(--muted);
      margin: 8px 0 6px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .nav-item {
      padding: 7px 10px;
      border-radius: 8px;
      cursor: pointer;
      font-size: 13.5px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
      color: var(--text);
    }
    .nav-item:hover { background: var(--card); }
    .nav-item.active { background: #0c4a6e; color: #e0f2fe; }
    .pill {
      font-size: 10px;
      padding: 1px 6px;
      border-radius: 999px;
      background: #334155;
      color: #cbd5e1;
      flex-shrink: 0;
    }
    .pill.wiki { background: #1e3a5f; color: #7dd3fc; }
    .main-pane {
      padding: 24px 36px;
      background: #0f172a;
    }
    .toolbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid var(--border);
      padding-bottom: 12px;
      margin-bottom: 20px;
      gap: 10px;
      flex-wrap: wrap;
    }
    .btn {
      background: var(--card);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 6px 12px;
      border-radius: 8px;
      cursor: pointer;
      font-size: 13px;
    }
    .btn:hover { border-color: var(--accent); }
    .btn.primary { background: #0284c7; border-color: #38bdf8; color: #fff; }
    .btn.ok { background: #059669; border-color: #34d399; color: #fff; }
    .doc-content { max-width: 780px; line-height: 1.75; font-size: 15.5px; }
    .doc-content h1, .doc-content h2, .doc-content h3 { color: #f8fafc; }
    .doc-content img { max-width: 100%; border-radius: 10px; margin: 14px 0; background: #fff; }
    .doc-content a.wikilink {
      color: var(--accent);
      text-decoration: none;
      border-bottom: 1px dashed var(--accent);
      cursor: pointer;
    }
    .doc-content .wikilink-missing { color: #f87171; border-bottom: 1px dashed #f87171; }
    .doc-content blockquote {
      border-left: 3px solid var(--accent);
      background: #1e293b;
      padding: 10px 14px;
      margin: 14px 0;
      border-radius: 0 8px 8px 0;
    }
    .doc-content table { width: 100%; border-collapse: collapse; margin: 14px 0; }
    .doc-content th, .doc-content td { border: 1px solid var(--border); padding: 7px 10px; text-align: left; }
    .doc-content th { background: #1e293b; }
    .wiki-infobox {
      float: right;
      width: 260px;
      margin: 0 0 16px 18px;
      background: #1e293b;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px;
      font-size: 13px;
    }
    .infobox-title { font-weight: 700; color: var(--accent); margin-bottom: 6px; }
    .editor-area {
      width: 100%;
      min-height: 62vh;
      background: #020617;
      color: #e2e8f0;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px;
      font-family: 'Cascadia Code', Consolas, monospace;
      font-size: 13.5px;
      line-height: 1.6;
    }
    .right-pane {
      background: var(--panel);
      border-left: 1px solid var(--border);
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
    }
    .card h4 { margin: 0 0 8px; font-size: 13.5px; color: var(--accent); }
    input[type="text"], select {
      width: 100%;
      background: #0f172a;
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 10px;
      font-size: 13px;
    }
    .hit {
      border-top: 1px solid var(--border);
      padding: 8px 0;
      cursor: pointer;
    }
    .hit:hover { color: var(--accent); }
    .hit small { color: var(--muted); display: block; }
    .answer-box {
      background: #0f172a;
      border: 1px solid #0369a1;
      border-radius: 8px;
      padding: 10px;
      font-size: 13px;
      white-space: pre-wrap;
      margin-top: 8px;
    }
    .gallery-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
      gap: 12px;
    }
    .img-card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px;
      font-size: 12px;
    }
    .img-card img { width: 100%; height: 110px; object-fit: contain; background: #fff; border-radius: 6px; }
    .status-toast { font-size: 12px; color: var(--ok); margin-top: 6px; }
  </style>
</head>
<body>
  <aside class="sidebar">
    <div class="brand">
      <h1>__BOOK_TITLE__</h1>
      <p>__BOOK_SUBTITLE__</p>
    </div>

    <div style="display:flex;gap:6px;">
      <button class="btn primary" style="flex:1" onclick="showCreateModal()">+ New Page</button>
      <button class="btn" onclick="showGallery()">Images</button>
    </div>

    <div class="nav-section">
      <h3>Manuscript (.md)</h3>
      <div id="manuscript-list"></div>
    </div>

    <div class="nav-section">
      <h3>Wiki (.md / .wiki)</h3>
      <div id="wiki-list"></div>
    </div>
  </aside>

  <main class="main-pane">
    <div class="toolbar">
      <div>
        <strong id="doc-title">Loading...</strong>
        <span id="doc-meta" class="pill" style="margin-left:8px;"></span>
      </div>
      <div style="display:flex;gap:8px;">
        <button class="btn" id="btn-toggle-edit" onclick="toggleEdit()">Edit</button>
        <button class="btn ok" id="btn-save" style="display:none;" onclick="saveCurrentDoc()">Save &amp; Reindex</button>
      </div>
    </div>

    <div id="reader-view" class="doc-content"></div>
    <textarea id="editor-view" class="editor-area" style="display:none;"></textarea>

    <div id="backlinks-box" class="card" style="margin-top:24px; max-width:780px; display:none;">
      <h4>Backlinks (หน้าที่อ้างอิงมายังหน้านี้)</h4>
      <div id="backlinks-list"></div>
    </div>
  </main>

  <aside class="right-pane">
    <div class="card">
      <h4>Mini RAG Search &amp; Q&amp;A</h4>
      <input type="text" id="rag-input" placeholder="ค้นหาหรือถามคำถามเกี่ยวกับหนังสือ..." onkeydown="if(event.key==='Enter') runSearch()" />
      <div style="display:flex;gap:6px;margin-top:8px;">
        <button class="btn primary" style="flex:1" onclick="runSearch()">Search</button>
        <button class="btn" style="flex:1" onclick="runAsk()">Ask RAG</button>
      </div>
      <div id="rag-answer"></div>
      <div id="rag-results" style="margin-top:8px;"></div>
    </div>

    <div class="card">
      <h4>Publish Book (ผลิตหนังสือ)</h4>
      <div style="display:flex;gap:8px;">
        <button class="btn primary" style="flex:1" onclick="exportBook('pdf')">Export PDF</button>
        <button class="btn ok" style="flex:1" onclick="exportBook('docx')">Export DOCX</button>
      </div>
      <div id="export-status" class="status-toast"></div>
    </div>
  </aside>

  <script>
    let currentDoc = null;
    let isEditing = false;
    let overviewData = null;

    async function loadOverview(selectPath = null) {
      const res = await fetch('/api/overview');
      overviewData = await res.json();
      renderNav('manuscript-list', overviewData.manuscript);
      renderNav('wiki-list', overviewData.wiki);
      const initial = selectPath || (overviewData.manuscript[0]?.rel_path || overviewData.wiki[0]?.rel_path);
      if (initial) loadDoc(initial);
    }

    function renderNav(elId, items) {
      const el = document.getElementById(elId);
      el.innerHTML = items.map(it => `
        <div class="nav-item ${currentDoc?.rel_path === it.rel_path ? 'active' : ''}" onclick="loadDoc('${it.rel_path}')">
          <span>${it.title}</span>
          <span class="pill ${it.fmt === 'mediawiki' ? 'wiki' : ''}">${it.fmt === 'mediawiki' ? '.wiki' : '.md'}</span>
        </div>
      `).join('');
    }

    async function loadDoc(relPath) {
      isEditing = false;
      document.getElementById('editor-view').style.display = 'none';
      document.getElementById('reader-view').style.display = 'block';
      document.getElementById('btn-save').style.display = 'none';
      document.getElementById('btn-toggle-edit').textContent = 'Edit';

      const res = await fetch('/api/doc?path=' + encodeURIComponent(relPath));
      currentDoc = await res.json();

      document.getElementById('doc-title').textContent = currentDoc.title;
      document.getElementById('doc-meta').textContent = `${currentDoc.rel_path} • ${currentDoc.fmt}`;
      const reader = document.getElementById('reader-view');
      reader.innerHTML = currentDoc.html;
      reader.querySelectorAll('a.wikilink').forEach(a => {
        a.onclick = (e) => { e.preventDefault(); loadDoc(a.dataset.doc); };
      });
      document.getElementById('editor-view').value = currentDoc.raw_content;

      const blBox = document.getElementById('backlinks-box');
      if (currentDoc.backlinks.length) {
        blBox.style.display = 'block';
        document.getElementById('backlinks-list').innerHTML = currentDoc.backlinks
          .map(b => `<div class="nav-item" onclick="loadDoc('${b.rel_path}')">↩ ${b.title} <span class="pill">${b.rel_path}</span></div>`)
          .join('');
      } else {
        blBox.style.display = 'none';
      }
      if (overviewData) {
        renderNav('manuscript-list', overviewData.manuscript);
        renderNav('wiki-list', overviewData.wiki);
      }
    }

    function toggleEdit() {
      if (!currentDoc) return;
      isEditing = !isEditing;
      document.getElementById('reader-view').style.display = isEditing ? 'none' : 'block';
      document.getElementById('editor-view').style.display = isEditing ? 'block' : 'none';
      document.getElementById('btn-save').style.display = isEditing ? 'inline-block' : 'none';
      document.getElementById('btn-toggle-edit').textContent = isEditing ? 'Preview' : 'Edit';
    }

    async function saveCurrentDoc() {
      const content = document.getElementById('editor-view').value;
      await fetch('/api/doc/save', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ rel_path: currentDoc.rel_path, content })
      });
      await loadOverview(currentDoc.rel_path);
    }

    async function showCreateModal() {
      const title = prompt('ชื่อหน้าหรือชื่อบทใหม่:');
      if (!title) return;
      const section = confirm('กด OK เพื่อสร้างเป็นหน้า Wiki (กด Cancel เพื่อสร้างเป็นบทใน Manuscript)') ? 'wiki' : 'manuscript';
      let fmt = 'md';
      let category = 'concepts';
      if (section === 'wiki') {
        fmt = confirm('กด OK เพื่อใช้รูปแบบ MediaWiki (.wiki) หรือ Cancel เพื่อใช้ Markdown (.md)') ? 'wiki' : 'md';
        category = prompt('หมวดหมู่ Wiki (เช่น concepts, characters, references):', 'concepts') || 'concepts';
      }
      const res = await fetch('/api/doc/create', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ section, title, fmt, category })
      });
      const data = await res.json();
      if (data.ok) await loadOverview(data.rel_path);
    }

    function showGallery() {
      if (!overviewData) return;
      document.getElementById('doc-title').textContent = 'Assets & Image Gallery (assets/images/)';
      document.getElementById('doc-meta').textContent = `${overviewData.images.length} files`;
      document.getElementById('editor-view').style.display = 'none';
      document.getElementById('reader-view').style.display = 'block';
      document.getElementById('backlinks-box').style.display = 'none';
      document.getElementById('reader-view').innerHTML = `
        <div class="gallery-grid">
          ${overviewData.images.map(img => `
            <div class="img-card">
              <img src="${img.url}" alt="${img.name}" />
              <div style="margin-top:6px;font-weight:600;">${img.name}</div>
              <div style="color:#94a3b8;">${img.rel_path}</div>
              <div style="margin-top:6px;display:flex;gap:4px;">
                <button class="btn" style="font-size:11px;padding:3px 6px;" onclick="navigator.clipboard.writeText('![${img.name}](../${img.rel_path})')">Copy MD</button>
                <button class="btn" style="font-size:11px;padding:3px 6px;" onclick="navigator.clipboard.writeText('[[File:${img.name}|คำอธิบายภาพ]]')">Copy Wiki</button>
              </div>
            </div>
          `).join('')}
        </div>`;
    }

    async function runSearch() {
      const q = document.getElementById('rag-input').value.trim();
      if (!q) return;
      document.getElementById('rag-answer').innerHTML = '';
      const res = await fetch('/api/search?q=' + encodeURIComponent(q));
      const data = await res.json();
      document.getElementById('rag-results').innerHTML = data.hits.length
        ? data.hits.map(h => `
            <div class="hit" onclick="loadDoc('${h.rel_path}')">
              <strong>${h.title}</strong> <span class="pill">${h.score}</span>
              <small>${h.heading} • ${h.rel_path}</small>
              <div style="font-size:12.5px;margin-top:4px;color:#cbd5e1;">${h.snippet}</div>
            </div>`).join('')
        : '<div style="color:#94a3b8;font-size:13px;">ไม่พบผลลัพธ์</div>';
    }

    async function runAsk() {
      const question = document.getElementById('rag-input').value.trim();
      if (!question) return;
      document.getElementById('rag-answer').innerHTML = '<div class="answer-box">กำลังค้นหาและสรุปคำตอบ...</div>';
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ question, use_ai: true })
      });
      const data = await res.json();
      document.getElementById('rag-answer').innerHTML = `
        <div class="answer-box"><strong style="color:#38bdf8;">Mode: ${data.mode}</strong>\n\n${data.answer}</div>`;
      document.getElementById('rag-results').innerHTML = (data.sources || []).map(h => `
        <div class="hit" onclick="loadDoc('${h.rel_path}')">
          <strong>${h.title}</strong> <span class="pill">${h.score}</span>
          <small>${h.heading} • ${h.rel_path}</small>
        </div>`).join('');
    }

    async function exportBook(fmt) {
      const status = document.getElementById('export-status');
      status.textContent = `กำลังสร้างไฟล์ ${fmt.toUpperCase()}...`;
      const res = await fetch('/api/export/' + fmt, { method: 'POST' });
      const data = await res.json();
      if (res.ok) {
        status.innerHTML = `สร้างสำเร็จ: <a href="${data.download_url}" style="color:#38bdf8;" download>${data.filename}</a> (${Math.round(data.size_bytes/1024)} KB)`;
      } else {
        status.textContent = 'ผิดพลาด: ' + (data.detail || 'Export failed');
      }
    }

    loadOverview();
  </script>
</body>
</html>
"""
