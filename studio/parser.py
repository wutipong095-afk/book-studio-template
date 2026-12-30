"""Unified Markdown (.md) and MediaWiki (.wiki / .mediawiki) parser & workspace loader."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import markdown
import yaml

from studio.config import BookConfig

SUPPORTED_EXTENSIONS = {".md", ".wiki", ".mediawiki"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}


@dataclass
class Document:
    rel_path: str              # POSIX path relative to project root
    abs_path: Path
    section: str               # "manuscript" or "wiki"
    fmt: str                   # "markdown" or "mediawiki"
    slug: str
    title: str
    category: str
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    infobox: dict[str, str] = field(default_factory=dict)
    raw_content: str = ""
    body_markdown: str = ""    # Normalized Markdown representation
    plain_text: str = ""       # Clean text for RAG indexing
    wikilinks: list[str] = field(default_factory=list)
    backlinks: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^\w\u0E00-\u0E7F\s-]", "", text.strip().lower())
    return re.sub(r"[\s_]+", "-", cleaned).strip("-")


def extract_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?", raw, flags=re.DOTALL)
    if not match:
        return {}, raw
    try:
        meta = yaml.safe_load(match.group(1)) or {}
        if not isinstance(meta, dict):
            meta = {}
    except yaml.YAMLError:
        meta = {}
    return meta, raw[match.end():]


def extract_mediawiki_infobox(raw: str) -> tuple[dict[str, str], str]:
    """Parse {{Infobox | key = value ... }} blocks from MediaWiki text."""
    pattern = re.compile(r"\{\{\s*Infobox[^\n]*\n(.*?)\n\}\}", flags=re.DOTALL | re.IGNORECASE)
    match = pattern.search(raw)
    if not match:
        return {}, raw
    infobox: dict[str, str] = {}
    for line in match.group(1).splitlines():
        line = line.strip()
        if line.startswith("|") and "=" in line:
            k, v = line[1:].split("=", 1)
            infobox[k.strip()] = v.strip()
    remaining = raw[:match.start()] + raw[match.end():]
    return infobox, remaining.strip()


def mediawiki_to_markdown(raw: str) -> tuple[dict[str, str], str]:
    """Convert common MediaWiki syntax into clean Markdown."""
    infobox, text = extract_mediawiki_infobox(raw)

    # Convert bullet and numbered lists (*, **, #, ##) BEFORE converting == Headings ==
    lines: list[str] = []
    for line in text.splitlines():
        m_ul = re.match(r"^(\*+)\s+(.*)$", line)
        m_ol = re.match(r"^(#+)\s+(.*)$", line)
        if m_ul:
            indent = "  " * (len(m_ul.group(1)) - 1)
            lines.append(f"{indent}- {m_ul.group(2)}")
        elif m_ol:
            indent = "  " * (len(m_ol.group(1)) - 1)
            lines.append(f"{indent}1. {m_ol.group(2)}")
        else:
            lines.append(line)
    text = "\n".join(lines)

    # Convert MediaWiki headings: ===== H5 ===== down to == H2 ==
    for level in range(6, 0, -1):
        eq = "=" * level
        text = re.sub(
            rf"^{eq}\s*(.+?)\s*{eq}\s*$",
            lambda m, lvl=level: f"{'#' * lvl} {m.group(1).strip()}",
            text,
            flags=re.MULTILINE,
        )

    # Convert MediaWiki bold/italic
    text = re.sub(r"'''(.+?)'''", r"**\1**", text)
    text = re.sub(r"''(.+?)''", r"*\1*", text)

    # Convert inline <code>...</code>
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", text, flags=re.IGNORECASE)

    # Convert [[File:filename|caption]] or [[Image:filename|caption]]
    def _replace_file(m: re.Match[str]) -> str:
        inner = m.group(1)
        parts = [p.strip() for p in inner.split("|")]
        filename = parts[0]
        caption = parts[-1] if len(parts) > 1 else filename
        return f"![{caption}](wiki-file:{filename})"

    text = re.sub(
        r"\[\[(?:File|Image):([^\]]+)\]\]",
        _replace_file,
        text,
        flags=re.IGNORECASE,
    )

    return infobox, text.strip()


def extract_wikilinks(text: str) -> list[str]:
    """Return raw targets of [[Target]] or [[Target|Alias]] excluding File/Image."""
    links: list[str] = []
    for m in re.finditer(r"\[\[([^\]]+)\]\]", text):
        inner = m.group(1).strip()
        if inner.lower().startswith(("file:", "image:")):
            continue
        target = inner.split("|", 1)[0].strip()
        if target and target not in links:
            links.append(target)
    return links


def strip_markdown_to_plain(md_text: str) -> str:
    text = re.sub(r"```.*?```", " ", md_text, flags=re.DOTALL)
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[\[([^|\]]+)\|([^\]]+)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"[#*_`>|]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def resolve_image_path(ref: str, doc_path: Path, config: BookConfig) -> Path | None:
    """Resolve an image reference (relative path or MediaWiki wiki-file:name) to an absolute Path."""
    if ref.startswith("wiki-file:"):
        filename = ref.split("wiki-file:", 1)[1].strip()
        # Search inside assets/images recursively
        if config.images_dir.exists():
            for p in config.images_dir.rglob("*"):
                if p.is_file() and p.name.lower() == filename.lower():
                    return p
        return None

    # Direct relative to document directory
    candidate = (doc_path.parent / ref).resolve()
    if candidate.exists() and candidate.is_file():
        return candidate

    # Relative to project root
    candidate_root = (config.root / ref).resolve()
    if candidate_root.exists() and candidate_root.is_file():
        return candidate_root

    # Fallback: match basename in assets/images
    basename = Path(ref).name.lower()
    if config.images_dir.exists():
        for p in config.images_dir.rglob("*"):
            if p.is_file() and p.name.lower() == basename:
                return p
    return None


class WorkspaceIndex:
    """Holds all parsed documents, wikilink lookup maps, backlinks, and image assets."""

    def __init__(self, config: BookConfig) -> None:
        self.config = config
        self.documents: dict[str, Document] = {}
        self.lookup: dict[str, str] = {}  # normalized key -> rel_path
        self.refresh()

    def refresh(self) -> None:
        self.documents.clear()
        self.lookup.clear()

        for section, base_dir in [
            ("manuscript", self.config.manuscript_dir),
            ("wiki", self.config.wiki_dir),
        ]:
            if not base_dir.exists():
                continue
            for path in sorted(base_dir.rglob("*")):
                if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
                    doc = self._parse_file(path, section)
                    self.documents[doc.rel_path] = doc
                    for key in {
                        doc.slug.lower(),
                        doc.title.lower(),
                        path.stem.lower(),
                        slugify(doc.title),
                        doc.rel_path.lower(),
                    }:
                        if key:
                            self.lookup[key] = doc.rel_path

        # Compute backlinks across all documents
        for doc in self.documents.values():
            for target in doc.wikilinks:
                resolved = self.resolve_wikilink(target)
                if resolved and resolved != doc.rel_path:
                    target_doc = self.documents[resolved]
                    if doc.rel_path not in target_doc.backlinks:
                        target_doc.backlinks.append(doc.rel_path)

    def _parse_file(self, path: Path, section: str) -> Document:
        raw = path.read_text(encoding="utf-8")
        rel_path = path.relative_to(self.config.root).as_posix()
        ext = path.suffix.lower()
        fmt = "mediawiki" if ext in {".wiki", ".mediawiki"} else "markdown"

        meta: dict[str, Any] = {}
        infobox: dict[str, str] = {}

        if fmt == "markdown":
            meta, body_md = extract_frontmatter(raw)
        else:
            infobox, body_md = mediawiki_to_markdown(raw)

        # Determine title
        title = str(meta.get("title") or infobox.get("name") or "").strip()
        if not title:
            heading_match = re.search(r"^#{1,2}\s+(.+)$", body_md, flags=re.MULTILINE)
            if heading_match:
                title = heading_match.group(1).strip()
            else:
                title = path.stem.replace("-", " ").replace("_", " ").title()

        slug = str(meta.get("slug") or slugify(path.stem))
        # Category from frontmatter or parent folder name
        rel_section = path.relative_to(
            self.config.manuscript_dir if section == "manuscript" else self.config.wiki_dir
        )
        default_cat = rel_section.parts[0].title() if len(rel_section.parts) > 1 else section.title()
        category = str(meta.get("category") or default_cat)

        tags_raw = meta.get("tags", [])
        tags = [str(t) for t in tags_raw] if isinstance(tags_raw, list) else []

        wikilinks = extract_wikilinks(body_md)

        # Collect referenced images
        images: list[str] = []
        for m in re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", body_md):
            img_ref = m.group(1).strip()
            resolved = resolve_image_path(img_ref, path, self.config)
            if resolved:
                images.append(resolved.relative_to(self.config.root).as_posix())

        plain = strip_markdown_to_plain(body_md)
        if infobox:
            plain = " ".join(f"{k}: {v}" for k, v in infobox.items()) + " " + plain

        return Document(
            rel_path=rel_path,
            abs_path=path,
            section=section,
            fmt=fmt,
            slug=slug,
            title=title,
            category=category,
            tags=tags,
            metadata=meta,
            infobox=infobox,
            raw_content=raw,
            body_markdown=body_md,
            plain_text=plain,
            wikilinks=wikilinks,
            images=images,
        )

    def resolve_wikilink(self, target: str) -> str | None:
        key = target.strip().lower()
        return self.lookup.get(key) or self.lookup.get(slugify(target))

    def render_html(self, doc: Document, image_url_mode: str = "web") -> str:
        """Render a document to HTML with resolved [[Wikilinks]], Infobox, and images."""
        md_text = doc.body_markdown

        # Replace [[Target|Alias]] and [[Target]]
        def _replace_wikilink(m: re.Match[str]) -> str:
            inner = m.group(1).strip()
            if "|" in inner:
                target, label = [p.strip() for p in inner.split("|", 1)]
            else:
                target, label = inner, inner
            resolved = self.resolve_wikilink(target)
            safe_label = html.escape(label)
            if resolved:
                if image_url_mode == "web":
                    return f'<a class="wikilink" href="#doc={resolved}" data-doc="{resolved}">{safe_label}</a>'
                return f'<span class="wikilink-print">{safe_label}</span>'
            return f'<span class="wikilink-missing" title="Page not found">{safe_label}</span>'

        md_text = re.sub(r"\[\[([^\]]+)\]\]", _replace_wikilink, md_text)

        # Resolve image URLs
        def _replace_img(m: re.Match[str]) -> str:
            alt, ref = m.group(1), m.group(2).strip()
            resolved = resolve_image_path(ref, doc.abs_path, self.config)
            if not resolved:
                return m.group(0)
            if image_url_mode == "web":
                rel = resolved.relative_to(self.config.root).as_posix()
                return f"![{alt}](/assets-file/{rel})"
            # Print/file URI mode
            return f"![{alt}]({resolved.as_uri()})"

        md_text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _replace_img, md_text)

        rendered = markdown.markdown(
            md_text,
            extensions=["tables", "fenced_code", "toc", "nl2br"],
        )

        # Prepend Infobox table if MediaWiki Infobox exists
        if doc.infobox:
            rows = "".join(
                f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>"
                for k, v in doc.infobox.items()
            )
            infobox_html = (
                '<aside class="wiki-infobox">'
                '<div class="infobox-title">Infobox</div>'
                f"<table>{rows}</table>"
                "</aside>"
            )
            rendered = infobox_html + rendered

        return rendered

    def list_images(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        if not self.config.images_dir.exists():
            return results
        for p in sorted(self.config.images_dir.rglob("*")):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
                rel = p.relative_to(self.config.root).as_posix()
                sub = p.relative_to(self.config.images_dir)
                folder = sub.parts[0] if len(sub.parts) > 1 else "root"
                results.append(
                    {
                        "name": p.name,
                        "rel_path": rel,
                        "folder": folder,
                        "size_bytes": p.stat().st_size,
                        "url": f"/assets-file/{rel}",
                    }
                )
        return results
