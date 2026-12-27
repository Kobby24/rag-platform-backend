import io
import os

from langchain_core.documents import Document
from pypdf import PdfReader

TEXT_EXTENSIONS = {".txt", ".json", ".md"}


class UnsupportedFileType(Exception):
    pass


class UnreadableFile(Exception):
    pass


def display_name(filename: str) -> str:
    """The file's own name, without any folders the client sent."""
    return os.path.basename((filename or "").replace("\\", "/")) or "document"


def read_document(filename: str, data: bytes) -> list[Document]:
    """Turn an uploaded PDF, TXT, JSON or MD file into documents with source metadata."""
    source = display_name(filename)
    extension = os.path.splitext(source)[1].lower()

    if extension == ".pdf":
        try:
            pages = [page.extract_text().replace("\x00", "") for page in PdfReader(io.BytesIO(data)).pages]
        except Exception as e:
            raise UnreadableFile("This PDF could not be read. It may be damaged or password-protected.") from e
        docs = [
            Document(page_content=text, metadata={"source": source, "page": index})
            for index, text in enumerate(pages)
            if text.strip()
        ]
    elif extension in TEXT_EXTENSIONS:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise UnreadableFile("This file is not UTF-8 text. Save it as UTF-8 and try again.") from e
        text = text.replace("\x00", "")
        docs = [Document(page_content=text, metadata={"source": source})] if text.strip() else []
    else:
        raise UnsupportedFileType("Only PDF, TXT, JSON, and MD files are supported.")

    if not docs:
        raise UnreadableFile("No readable text was found in this file.")
    return docs


def list_sources(docs: list[Document]) -> list[dict]:
    """Files and pages the retrieved chunks came from, without duplicates."""
    sources = []
    for doc in docs:
        if not doc.metadata.get("source"):
            continue
        # Older uploads were stored under a "temp_" file name.
        name = display_name(str(doc.metadata["source"])).removeprefix("temp_")
        page = doc.metadata.get("page")
        # Page numbers are stored from 0; people count from 1.
        source = {"source": name, "page": int(page) + 1 if page is not None else None}
        if source not in sources:
            sources.append(source)
    return sources
