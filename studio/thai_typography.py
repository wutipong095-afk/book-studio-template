"""Thai typography & Unicode combining-mark normalizer for Book Studio.

Fixes common causes of Thai tone marks (ไม้เอก ่, ไม้โท ้, ไม้ตรี ๊, ไม้จัตวา ๋)
colliding/overlapping with upper/lower vowels (ั ิ ี ึ ื ุ ู ็ ํ) and Sara Am (ำ)
when exporting to PDF and DOCX.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

try:
    from pythainlp.util import normalize as pythainlp_normalize
except ImportError:  # pragma: no cover
    pythainlp_normalize = None

# Thai Unicode character classes
THAI_CONSONANTS = r"\u0E01-\u0E2E"
THAI_UPPER_VOWELS = r"\u0E31\u0E34-\u0E37\u0E47"  # ั ิ ี ึ ื ็
THAI_LOWER_VOWELS = r"\u0E38\u0E39\u0E3A"        # ุ ู ฺ
THAI_TONE_MARKS = r"\u0E48-\u0E4B"               # ่ ้ ๊ ๋
THAI_NIKHAHIT = "\u0E4D"                         # ํ
THAI_SARA_AA = "\u0E32"                          # า
THAI_SARA_AM = "\u0E33"                          # ำ
THAI_THANTHAKHAT = "\u0E4C"                      # ์

# Regex patterns for known overlapping/malformed Thai sequences
_RE_TONE_BEFORE_VOWEL = re.compile(
    rf"([{THAI_TONE_MARKS}])([{THAI_UPPER_VOWELS}{THAI_LOWER_VOWELS}])"
)
_RE_SARA_AM_THEN_TONE = re.compile(rf"{THAI_SARA_AM}([{THAI_TONE_MARKS}])")
_RE_DECOMPOSED_SARA_AM = re.compile(
    rf"{THAI_NIKHAHIT}([{THAI_TONE_MARKS}]?){THAI_SARA_AA}"
)
_RE_TONE_NIKHAHIT_AA = re.compile(
    rf"([{THAI_TONE_MARKS}]){THAI_NIKHAHIT}{THAI_SARA_AA}"
)
_RE_DOUBLE_SARA_E = re.compile(r"\u0E40\u0E40")  # เเ -> แ
_RE_DUP_TONE = re.compile(rf"([{THAI_TONE_MARKS}])\1+")
_RE_DUP_UPPER_VOWEL = re.compile(rf"([{THAI_UPPER_VOWELS}])\1+")
_RE_ZWS_BEFORE_COMBINING = re.compile(
    rf"[\u200B\u200C\u200D\uFEFF]+([{THAI_UPPER_VOWELS}{THAI_LOWER_VOWELS}{THAI_TONE_MARKS}{THAI_SARA_AM}{THAI_THANTHAKHAT}])"
)


@dataclass
class ThaiAuditReport:
    tone_before_vowel: int = 0
    sara_am_order: int = 0
    decomposed_sara_am: int = 0
    double_sara_e: int = 0
    duplicate_marks: int = 0
    stray_zwsp: int = 0

    @property
    def total_issues(self) -> int:
        return (
            self.tone_before_vowel
            + self.sara_am_order
            + self.decomposed_sara_am
            + self.double_sara_e
            + self.duplicate_marks
            + self.stray_zwsp
        )


def audit_thai_text(text: str) -> ThaiAuditReport:
    """Count Thai combining-mark & tone-overlap issues in a text string."""
    return ThaiAuditReport(
        tone_before_vowel=len(_RE_TONE_BEFORE_VOWEL.findall(text)),
        sara_am_order=len(_RE_SARA_AM_THEN_TONE.findall(text)),
        decomposed_sara_am=len(_RE_DECOMPOSED_SARA_AM.findall(text))
        + len(_RE_TONE_NIKHAHIT_AA.findall(text)),
        double_sara_e=len(_RE_DOUBLE_SARA_E.findall(text)),
        duplicate_marks=len(_RE_DUP_TONE.findall(text))
        + len(_RE_DUP_UPPER_VOWEL.findall(text)),
        stray_zwsp=len(_RE_ZWS_BEFORE_COMBINING.findall(text)),
    )


def fix_thai_text(text: str) -> str:
    """Normalize Thai Unicode combining order so tone marks stack cleanly above vowels.

    Preserves line breaks and indentation (unlike naive single-line normalizers).
    """
    if not text:
        return text

    # 1. NFC normalization first (keeps precomposed characters consistent)
    out = unicodedata.normalize("NFC", text)

    # 2. Remove stray zero-width characters right before Thai combining marks
    out = _RE_ZWS_BEFORE_COMBINING.sub(r"\1", out)

    # 3. Fix double Sara E (เเ -> แ)
    out = _RE_DOUBLE_SARA_E.sub("\u0E41", out)

    # 4. Fix decomposed Sara Am: ํ + (tone?) + า -> (tone?) + ำ
    out = _RE_DECOMPOSED_SARA_AM.sub(rf"\1{THAI_SARA_AM}", out)
    out = _RE_TONE_NIKHAHIT_AA.sub(rf"\1{THAI_SARA_AM}", out)

    # 5. Fix Sara Am followed by tone mark: ก + ำ + ่ -> ก + ่ + ำ (e.g. น้ำ, ก่ำ)
    out = _RE_SARA_AM_THEN_TONE.sub(rf"\1{THAI_SARA_AM}", out)

    # 6. Swap tone mark placed before upper/lower vowel: ก + ่ + ี -> ก + ี + ่ (e.g. กี่, ปุ๋ย)
    out = _RE_TONE_BEFORE_VOWEL.sub(r"\2\1", out)

    # 7. Remove accidental duplicate consecutive tone marks / upper vowels
    out = _RE_DUP_TONE.sub(r"\1", out)
    out = _RE_DUP_UPPER_VOWEL.sub(r"\1", out)

    # 8. Apply PyThaiNLP normalize line-by-line (safe for Markdown indentation & blank lines)
    if pythainlp_normalize is not None:
        fixed_lines: list[str] = []
        for line in out.splitlines(keepends=True):
            if any("\u0E00" <= ch <= "\u0E7F" for ch in line):
                # Preserve leading/trailing whitespace & line endings
                m = re.match(r"^([ \t]*)(.*?)([ \t]*\r?\n?)$", line, flags=re.DOTALL)
                if m:
                    lead, core, trail = m.groups()
                    fixed_lines.append(lead + pythainlp_normalize(core) + trail)
                else:
                    fixed_lines.append(line)
            else:
                fixed_lines.append(line)
        out = "".join(fixed_lines)

    return out
