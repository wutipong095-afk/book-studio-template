"""Configuration loader for Book Studio."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class BookConfig:
    root: Path
    title: str = "Untitled Book"
    subtitle: str = ""
    author: str = "Author"
    language: str = "th"
    version: str = "0.1.0"
    publisher: str = ""
    cover_image: str = ""

    manuscript_dir: Path = field(default_factory=lambda: Path("manuscript"))
    wiki_dir: Path = field(default_factory=lambda: Path("wiki"))
    images_dir: Path = field(default_factory=lambda: Path("assets/images"))
    fonts_dir: Path = field(default_factory=lambda: Path("assets/fonts/sarabun"))
    output_dir: Path = field(default_factory=lambda: Path("dist"))
    index_db: Path = field(default_factory=lambda: Path(".studio_cache/rag_index.sqlite"))

    chapters: list[str] = field(default_factory=list)
    append_wiki_glossary: bool = True

    filename_prefix: str = "book"
    page_size: str = "A5"
    font_family: str = "'Sarabun', 'TH Sarabun New', 'Noto Sans Thai', sans-serif"
    docx_font: str = "TH Sarabun New"
    normalize_thai: bool = True
    include_cover: bool = True
    include_toc: bool = True

    chunk_size: int = 450
    chunk_overlap: int = 80
    top_k: int = 5
    gemini_model: str = "gemini-2.5-flash"

    @classmethod
    def load(cls, root: str | Path | None = None) -> "BookConfig":
        project_root = Path(root).resolve() if root else Path.cwd().resolve()
        config_path = project_root / "book.yaml"
        raw: dict[str, Any] = {}
        if config_path.exists():
            raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

        book = raw.get("book", {})
        paths = raw.get("paths", {})
        export = raw.get("export", {})
        rag = raw.get("rag", {})

        return cls(
            root=project_root,
            title=book.get("title", "Untitled Book"),
            subtitle=book.get("subtitle", ""),
            author=book.get("author", "Author"),
            language=book.get("language", "th"),
            version=str(book.get("version", "0.1.0")),
            publisher=book.get("publisher", ""),
            cover_image=book.get("cover_image", ""),
            manuscript_dir=(project_root / paths.get("manuscript_dir", "manuscript")).resolve(),
            wiki_dir=(project_root / paths.get("wiki_dir", "wiki")).resolve(),
            images_dir=(project_root / paths.get("images_dir", "assets/images")).resolve(),
            fonts_dir=(project_root / paths.get("fonts_dir", "assets/fonts/sarabun")).resolve(),
            output_dir=(project_root / paths.get("output_dir", "dist")).resolve(),
            index_db=(project_root / paths.get("index_db", ".studio_cache/rag_index.sqlite")).resolve(),
            chapters=list(raw.get("chapters", [])),
            append_wiki_glossary=bool(raw.get("append_wiki_glossary", True)),
            filename_prefix=export.get("filename_prefix", "book"),
            page_size=export.get("page_size", "A5"),
            font_family=export.get(
                "font_family",
                "'Sarabun', 'TH Sarabun New', 'Noto Sans Thai', sans-serif",
            ),
            docx_font=export.get("docx_font", "TH Sarabun New"),
            normalize_thai=bool(export.get("normalize_thai", True)),
            include_cover=bool(export.get("include_cover", True)),
            include_toc=bool(export.get("include_toc", True)),
            chunk_size=int(rag.get("chunk_size", 450)),
            chunk_overlap=int(rag.get("chunk_overlap", 80)),
            top_k=int(rag.get("top_k", 5)),
            gemini_model=rag.get("gemini_model", "gemini-2.5-flash"),
        )
