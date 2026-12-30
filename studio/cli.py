"""Command-line interface for Modern Book Writing Studio."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from studio.config import BookConfig
from studio.exporter import BookExporter
from studio.parser import WorkspaceIndex, slugify
from studio.rag import MiniRAG
from studio.thai_typography import audit_thai_text, fix_thai_text


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    from studio.server import create_app

    app = create_app(args.root)
    print(f"Book Studio Web UI running at http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)


def cmd_index(args: argparse.Namespace) -> None:
    cfg = BookConfig.load(args.root)
    ws = WorkspaceIndex(cfg)
    rag = MiniRAG(cfg, ws)
    stats = rag.rebuild_index()
    print(f"Indexed {stats['documents']} documents into {stats['chunks']} chunks -> {cfg.index_db}")


def cmd_search(args: argparse.Namespace) -> None:
    cfg = BookConfig.load(args.root)
    ws = WorkspaceIndex(cfg)
    rag = MiniRAG(cfg, ws)
    hits = rag.search(args.query, top_k=args.top_k, section=args.section)
    if not hits:
        print("No matching results.")
        return
    for i, h in enumerate(hits, 1):
        print(f"{i}. [{h.score:.3f}] {h.title} > {h.heading} ({h.rel_path})")
        print(f"   {h.snippet}\n")


def cmd_ask(args: argparse.Namespace) -> None:
    cfg = BookConfig.load(args.root)
    ws = WorkspaceIndex(cfg)
    rag = MiniRAG(cfg, ws)
    result = rag.ask(args.question, top_k=args.top_k, use_ai=not args.local_only)
    print(f"[Mode: {result['mode']}]\n")
    print(result["answer"])


def cmd_export(args: argparse.Namespace) -> None:
    cfg = BookConfig.load(args.root)
    ws = WorkspaceIndex(cfg)
    exporter = BookExporter(cfg, ws)
    formats = ["pdf", "docx"] if args.format == "all" else [args.format]
    for fmt in formats:
        if fmt == "pdf":
            out = exporter.export_pdf()
        elif fmt == "docx":
            out = exporter.export_docx()
        elif fmt == "html":
            out = exporter.build_print_html()
        else:
            raise ValueError(f"Unknown format: {fmt}")
        print(f"Exported {fmt.upper()}: {out} ({out.stat().st_size} bytes)")


def cmd_new(args: argparse.Namespace) -> None:
    cfg = BookConfig.load(args.root)
    slug = slugify(args.title) or "untitled"
    ext = ".md" if args.format == "md" else (".mediawiki" if args.format == "mediawiki" else ".wiki")

    if args.kind == "chapter":
        target = cfg.manuscript_dir / f"{slug}.md"
        content = (
            f"---\ntitle: {args.title}\nslug: {slug}\nstatus: draft\ntags: []\n---\n\n"
            f"# {args.title}\n\nเริ่มเขียนเนื้อหาบทนี้ที่นี่...\n"
        )
    else:
        cat = slugify(args.category) or "concepts"
        target = cfg.wiki_dir / cat / f"{slug}{ext}"
        if ext == ".md":
            content = (
                f"---\ntitle: {args.title}\nslug: {slug}\ncategory: {args.category}\ntags: []\n---\n\n"
                f"# {args.title}\n\nบันทึกข้อมูลอ้างอิง...\n"
            )
        else:
            content = (
                f"{{{{Infobox\n| name = {args.title}\n| category = {args.category}\n}}}}\n\n"
                f"== ภาพรวม ==\n'''{args.title}''' ...\n"
            )

    if target.exists():
        print(f"File already exists: {target}", file=sys.stderr)
        sys.exit(1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    print(f"Created: {target}")


def cmd_fix_thai(args: argparse.Namespace) -> None:
    cfg = BookConfig.load(args.root)
    ws = WorkspaceIndex(cfg)
    total_issues = 0
    fixed_files = 0
    for doc in ws.documents.values():
        report = audit_thai_text(doc.raw_content)
        fixed = fix_thai_text(doc.raw_content)
        changed = fixed != doc.raw_content
        if report.total_issues > 0 or changed:
            total_issues += max(report.total_issues, 1 if changed else 0)
            status = "NEEDS FIX" if args.check else "FIXED"
            print(
                f"[{status}] {doc.rel_path} "
                f"(tone_before_vowel={report.tone_before_vowel}, "
                f"sara_am={report.sara_am_order + report.decomposed_sara_am}, "
                f"dup_marks={report.duplicate_marks}, double_e={report.double_sara_e})"
            )
            if not args.check:
                doc.abs_path.write_text(fixed, encoding="utf-8")
                fixed_files += 1
    if total_issues == 0:
        print("All Thai manuscript & wiki files are clean (0 tone/vowel overlap issues).")
    elif args.check:
        print(f"Found {total_issues} Thai typography issue(s). Run `book-studio fix-thai` to fix.")
        sys.exit(1)
    else:
        print(f"Fixed {fixed_files} file(s).")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="book-studio",
        description="Modern Book Writing Studio CLI (Wiki + Mini RAG + PDF/DOCX Publisher)",
    )
    parser.add_argument("--root", default=".", help="Project root directory (default: current dir)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Start the local Book Studio Web UI")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.set_defaults(func=cmd_serve)

    p_idx = sub.add_parser("index", help="Rebuild the local Mini RAG index")
    p_idx.set_defaults(func=cmd_index)

    p_search = sub.add_parser("search", help="Search manuscript and wiki using Mini RAG")
    p_search.add_argument("query")
    p_search.add_argument("--top-k", type=int, default=5)
    p_search.add_argument("--section", choices=["manuscript", "wiki"], default=None)
    p_search.set_defaults(func=cmd_search)

    p_ask = sub.add_parser("ask", help="Ask a question using Mini RAG (+ optional Gemini API)")
    p_ask.add_argument("question")
    p_ask.add_argument("--top-k", type=int, default=5)
    p_ask.add_argument("--local-only", action="store_true")
    p_ask.set_defaults(func=cmd_ask)

    p_exp = sub.add_parser("export", help="Export book to PDF, DOCX, or HTML")
    p_exp.add_argument("--format", choices=["all", "pdf", "docx", "html"], default="all")
    p_exp.set_defaults(func=cmd_export)

    p_new = sub.add_parser("new", help="Create a new chapter or wiki entry")
    p_new.add_argument("kind", choices=["chapter", "wiki"])
    p_new.add_argument("title")
    p_new.add_argument("--format", choices=["md", "wiki", "mediawiki"], default="md")
    p_new.add_argument("--category", default="concepts")
    p_new.set_defaults(func=cmd_new)

    p_thai = sub.add_parser(
        "fix-thai",
        help="Audit and fix Thai tone-mark/vowel overlap issues (่ ้ ๊ ๋ + ิ ี ึ ื ั ำ)",
    )
    p_thai.add_argument(
        "--check",
        action="store_true",
        help="Only check and report issues without modifying files",
    )
    p_thai.set_defaults(func=cmd_fix_thai)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
