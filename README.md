# Modern Book Writing Studio (GitHub Template)

เทมเพลตสำหรับการเขียนหนังสือสมัยใหม่แบบ **Docs-as-Code** ที่รวม **ต้นฉบับ (Manuscript)**, **ฐานความรู้ Wiki (`.md` + `.wiki` / `.mediawiki`)**, **ระบบ Mini RAG แบบ Local-first**, **การแยกไฟล์รูปภาพอย่างเป็นระบบ**, และ **การผลิตหนังสือเป็น PDF & DOCX** ไว้ในโปรเจกต์เดียว

## ฟีเจอร์หลัก (Key Features)

- **Wiki + Manuscript Hybrid**: รองรับทั้ง Markdown (`.md` พร้อม YAML Frontmatter & `[[Wikilinks]]`) และ MediaWiki (`.wiki` / `.mediawiki` พร้อม `{{Infobox}}`, `== Headings ==`, `[[File:...]]`) เชื่อมโยง Backlinks ข้ามไฟล์อัตโนมัติ
- **Local-first Mini RAG**: ค้นหาข้อมูลข้ามบทและข้ามหน้า Wiki ได้ทันทีแบบออฟไลน์ (รองรับทั้งภาษาไทยและภาษาอังกฤษด้วย Hybrid Word + Character N-gram TF-IDF บน SQLite) และสามารถใส่ `GEMINI_API_KEY` ใน `.env` เพื่อเปิดโหมดถาม-ตอบสรุปความด้วย Gemini API เสริมได้
- **Separated Image Assets**: แยกไฟล์รูปภาพทั้งหมดไว้ใน `assets/images/` (`cover/`, `chapters/`, `wiki/`) พร้อมแกลเลอรีในหน้า Web UI สำหรับคัดลอกโค้ดแทรกรูปได้ทันที
- **One-click PDF & DOCX Publishing**: ผลิตไฟล์ `.pdf` (รองรับภาษาไทยสมบูรณ์แบบด้วย CSS `@page` + Headless Edge/Chrome/Chromium) และ `.docx` (`python-docx`)
- **GitHub Template + CI/CD**: มี GitHub Actions (`.github/workflows/build-book.yml`) สร้างไฟล์ PDF & DOCX เป็น Artifact อัตโนมัติทุกครั้งที่ Push

---

## โครงสร้างโปรเจกต์ (Project Structure)

```text
book-studio-template/
├── book.yaml                  # ข้อมูลหนังสือ ลำดับบท และตั้งค่าการ Export
├── manuscript/                # ต้นฉบับแต่ละบท (.md)
├── wiki/                      # ฐานความรู้ (.md, .wiki, .mediawiki)
│   ├── concepts/
│   ├── characters/
│   └── references/
├── assets/images/             # แยกไฟล์รูปภาพตามหมวดหมู่
│   ├── cover/
│   ├── chapters/
│   └── wiki/
├── dist/                      # ไฟล์หนังสือที่ผลิตแล้ว (.pdf, .docx, .html)
├── studio/                    # เครื่องมือ CLI, Parser, Mini RAG, Exporter, Web UI
└── .github/                   # GitHub Actions, Issue Templates, PR Template
```

---

## เริ่มต้นใช้งาน (Quick Start)

### 1. ติดตั้ง Dependencies

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

*(ทางเลือก)* หากต้องการเปิดโหมดถาม-ตอบด้วย Gemini API ให้ติดตั้ง `pip install -e ".[ai]"` แล้วคัดลอก `.env.example` เป็น `.env` พร้อมใส่ `GEMINI_API_KEY`

### 2. เปิดหน้า Web UI (อ่าน Wiki / แก้ไข / ค้นหา Mini RAG / Export)

```bash
book-studio serve
```

จากนั้นเปิดเบราว์เซอร์ไปที่ `http://127.0.0.1:8765`

### 3. ใช้งานผ่าน CLI

```bash
# สร้าง/อัปเดตดัชนี Mini RAG
book-studio index

# ค้นหาข้อมูลข้ามต้นฉบับและ Wiki
book-studio search "อารยา"

# ถาม-ตอบจากเนื้อหาหนังสือ (ใช้ Local RAG หรือ Gemini หากตั้งค่า API Key)
book-studio ask "โครงสร้างการเขียนหนังสือแบ่งเป็นกี่ส่วน"

# สร้างบทใหม่ หรือหน้า Wiki ใหม่ (.md หรือ .wiki)
book-studio new chapter "บทที่ 3 การจัดพิมพ์"
book-studio new wiki "คำศัพท์สำคัญ" --format wiki --category references

# ผลิตหนังสือเป็น PDF และ DOCX (ใช้ฟอนต์ Sarabun OpenType + แก้ไขวรรณยุกต์ทับสระอัตโนมัติ)
book-studio export --format all

# ตรวจสอบและแก้ไขลำดับวรรณยุกต์ทับสระภาษาไทย (่ ้ ๊ ๋ + ิ ี ึ ื ั ำ) ในไฟล์ต้นฉบับและ Wiki
book-studio fix-thai
book-studio fix-thai --check
```

---

## การตั้งค่าเป็น GitHub Template Repository

1. สร้าง Repository ใหม่บน GitHub แล้ว Push โปรเจกต์นี้ขึ้นไป
2. เข้าไปที่ **Settings** ของ Repository > ติ๊กถูกที่ช่อง **Template repository**
3. เมื่อต้องการเริ่มเขียนหนังสือเล่มใหม่ ให้กดปุ่มสีเขียว **"Use this template"** บนหน้า Repository ได้ทันที
