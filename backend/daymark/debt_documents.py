from typing import Annotated
from urllib.parse import quote, unquote
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select

from .db import DebtDocument, PersonalDebt
from .receipt_storage import MAX_OBJECT_BYTES, clean_receipt_objects, lock_receipt_object, reserve_receipt_object
from .security import lock_owned_profile, require_profile

FORMATS = (
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
)
MAX_DOCUMENTS = 20


async def upload_body(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_OBJECT_BYTES:
            raise HTTPException(413, "Choose a document up to 5 MB.")
        data.extend(chunk)
    return bytes(data)


def mount_debt_documents(app, Database, ReadUser, WriteUser, factory, storage):
    path = "/api/profiles/{profile_id}/debts/{debt_id}/documents/{document_id}"

    @app.put(path, status_code=204)
    def add_document(profile_id: str, debt_id: UUID, document_id: UUID, db: Database, user: WriteUser,
                     request: Request, data: Annotated[bytes, Depends(upload_body)]):
        require_profile(db, user, profile_id, owner=True)
        debt_key = (profile_id, str(debt_id))
        key = (*debt_key, str(document_id))
        if db.get(PersonalDebt, debt_key) is None:
            raise HTTPException(404, "Debt not found.")
        if db.get(DebtDocument, key) is not None:
            return
        if storage is None:
            raise HTTPException(503, "Document storage is not configured.")
        filename = unquote(request.headers.get("X-Daymark-Filename", "")).replace("\\", "/").split("/")[-1].strip()
        if not filename or len(filename) > 150 or any(ord(char) < 32 or ord(char) == 127 for char in filename):
            raise HTTPException(422, "Choose a filename of up to 150 characters.")
        file_format = next(((kind, ext) for signature, kind, ext in FORMATS if data.startswith(signature)), None)
        if file_format is None:
            raise HTTPException(422, "Choose a PDF, JPEG, or PNG document.")
        content_type, extension = file_format
        object_key = reserve_receipt_object(factory, extension)
        lock_owned_profile(db, user, profile_id)
        if db.get(PersonalDebt, debt_key) is None:
            raise HTTPException(404, "Debt not found.")
        if db.get(DebtDocument, key) is not None:
            return
        existing = list(db.scalars(select(DebtDocument.id).where(
            DebtDocument.profile_id == profile_id, DebtDocument.debt_id == str(debt_id),
        ).limit(MAX_DOCUMENTS)))
        if len(existing) == MAX_DOCUMENTS:
            raise HTTPException(409, f"A debt can have up to {MAX_DOCUMENTS} documents.")
        lock_receipt_object(db, object_key)
        storage.put_bytes(object_key, data, content_type)
        db.add(DebtDocument(profile_id=profile_id, debt_id=str(debt_id), id=str(document_id),
                            name=filename, content_type=content_type, object_key=object_key))
        db.commit()

    @app.get(path)
    def download_document(profile_id: str, debt_id: UUID, document_id: UUID, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        document = db.get(DebtDocument, (profile_id, str(debt_id), str(document_id)))
        if document is None:
            raise HTTPException(404, "Document not found.")
        if storage is None:
            raise HTTPException(503, "Document storage is not configured.")
        return Response(storage.read(document.object_key), media_type=document.content_type, headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(document.name, safe=""),
            "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
        })

    @app.delete(path, status_code=204)
    def remove_document(profile_id: str, debt_id: UUID, document_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        document = db.get(DebtDocument, (profile_id, str(debt_id), str(document_id)))
        if document is None:
            return
        object_key = document.object_key
        db.delete(document)
        db.commit()
        if storage is not None:
            clean_receipt_objects(factory, storage, key=object_key)
