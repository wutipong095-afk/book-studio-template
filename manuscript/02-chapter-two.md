---
title: บทที่ 2 การค้นหาด้วย Mini RAG และการผลิตหนังสือ
slug: chapter-two
status: draft
tags: [rag, export, pdf, docx]
---

# บทที่ 2: การค้นหาด้วย Mini RAG และการผลิตหนังสือ

เมื่อต้นฉบับและคลังข้อมูล Wiki เติบโตขึ้น การตรวจสอบความสอดคล้องของเนื้อหา (Consistency Check) จะกลายเป็นเรื่องท้าทาย

## 2.1 ระบบ Mini RAG แบบ Local-first

ระบบ Mini RAG ในเทมเพลตนี้ทำงานแบบ **Local-first** โดยแบ่งเนื้อหาทุกไฟล์ใน `manuscript/` และ `wiki/` ออกเป็นส่วนย่อย (Chunks) แล้วสร้างดัชนีผสมระหว่าง **SQLite FTS5** และ **Character/Word TF-IDF** ทำให้ค้นหาภาษาไทยและภาษาอังกฤษได้อย่างแม่นยำโดยไม่ต้องพึ่งอินเทอร์เน็ต

| คุณสมบัติ | Local Mode (ค่าเริ่มต้น) | AI Mode (เสริมด้วย Gemini API) |
| :--- | :--- | :--- |
| การค้นหาเนื้อหา | Hybrid Search (BM25 + TF-IDF) | Hybrid Search + สรุปคำตอบด้วย LLM |
| การใช้งานออฟไลน์ | ใช้งานได้ 100% | ต้องเชื่อมต่ออินเทอร์เน็ต |
| ค่าใช้จ่าย | ฟรี ไม่มีค่า API | ตามโควตา Gemini API |

## 2.2 การผลิตเป็นไฟล์ PDF และ DOCX

เมื่อพร้อมจัดพิมพ์ สามารถรันคำสั่ง `book-studio export` หรือกดปุ่ม **Export** จากหน้า Web UI เพื่อสร้างไฟล์:

- **PDF** (`dist/modern-book.pdf`) — จัดหน้าพร้อมฟอนต์ภาษาไทย เลขหน้า และสารบัญ
- **DOCX** (`dist/modern-book.docx`) — สำหรับส่งต่อให้บรรณาธิการตรวจแก้ใน Microsoft Word หรือ Google Docs
