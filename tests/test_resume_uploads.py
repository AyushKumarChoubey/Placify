import asyncio
import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from starlette.datastructures import UploadFile
from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
if str(FRONTEND_ROOT) not in sys.path:
    sys.path.insert(0, str(FRONTEND_ROOT))

from backend.routers.analysis import parse_resume
from backend.services.resume_parser import MAX_BYTES
from views import seeker


def _render_my_resumes():
    import streamlit  # noqa: F401
    from views import seeker as seeker_view

    seeker_view.my_resumes()


def _render_resume_analyser():
    import streamlit  # noqa: F401
    from views import seeker as seeker_view

    seeker_view.resume_analyser()


def _run_with_upload_limit(render, patches):
    observed_limits = []
    original_uploader = seeker.st.file_uploader

    def capture_uploader(*args, **kwargs):
        observed_limits.append(kwargs.get("max_upload_size"))
        return original_uploader(*args, **kwargs)

    with patch.object(seeker.st, "file_uploader", new=capture_uploader):
        with patches:
            app = AppTest.from_function(render, default_timeout=10).run()

    assert app.exception == []
    assert observed_limits == [MAX_BYTES // (1024 * 1024)]


def test_both_resume_upload_widgets_match_parser_size_limit():
    _run_with_upload_limit(
        _render_my_resumes,
        patch.multiple(
            seeker.api_client,
            list_resumes=lambda: [],
            get_resume_consent_policy=lambda: {
                "purpose": "recruiter_search",
                "policy_version": "resume-search-v2",
                "notice": "Synthetic test policy.",
            },
        ),
    )
    _run_with_upload_limit(
        _render_resume_analyser,
        patch.object(seeker.api_client, "history", return_value=[]),
    )


def _pdf_bytes(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode("ascii") + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    data.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(data)


def _upload(filename: str, data: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=BytesIO(data))


def test_parse_route_extracts_synthetic_pdf_and_docx():
    from docx import Document

    user = SimpleNamespace(id=1, role="seeker")
    pdf_result = asyncio.run(
        parse_resume(
            _upload("synthetic.pdf", _pdf_bytes("Synthetic PDF resume with Python.")),
            user,
        )
    )
    assert "Synthetic PDF resume with Python." in pdf_result["text"]

    document = Document()
    document.add_paragraph("Synthetic DOCX resume with SQL.")
    docx_bytes = BytesIO()
    document.save(docx_bytes)
    docx_result = asyncio.run(
        parse_resume(_upload("synthetic.docx", docx_bytes.getvalue()), user)
    )
    assert "Synthetic DOCX resume with SQL." in docx_result["text"]


def test_parse_route_rejects_invalid_pdf_with_safe_message():
    with pytest.raises(HTTPException) as error:
        asyncio.run(parse_resume(_upload("invalid.pdf", b"not a PDF"), SimpleNamespace(id=1)))

    assert error.value.status_code == 422
    assert error.value.detail == "Could not read this file. Is it damaged or password-protected?"


def test_oversized_parse_reads_only_one_byte_over_limit():
    upload = _upload("oversized.txt", b"x" * (MAX_BYTES + 1024))

    with pytest.raises(HTTPException) as error:
        asyncio.run(parse_resume(upload, SimpleNamespace(id=1)))

    assert error.value.status_code == 422
    assert error.value.detail == "File is larger than 5 MB."
    assert upload.file.tell() == MAX_BYTES + 1
