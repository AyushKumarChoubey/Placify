import io

import pdfplumber
from docx import Document

MAX_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED = (".pdf", ".docx", ".txt")


class ParseError(Exception):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = (filename or "").lower()

    if len(data) > MAX_BYTES:
        raise ParseError("File is larger than 5 MB.")
    if not name.endswith(ALLOWED):
        raise ParseError("Upload a PDF, DOCX or TXT file.")

    try:
        if name.endswith(".pdf"):
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                text = "\n".join((p.extract_text() or "") for p in pdf.pages)
        elif name.endswith(".docx"):
            doc = Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" ".join(c.text for c in row.cells))
            text = "\n".join(parts)
        else:
            text = data.decode("utf-8", errors="replace")
    except Exception:
        raise ParseError("Could not read this file. Is it damaged or password-protected?")

    text = text.strip()
    if not text:
        raise ParseError("No text found. Scanned (image-only) files are not supported.")
    return text