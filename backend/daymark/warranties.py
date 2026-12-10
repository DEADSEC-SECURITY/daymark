"""Product warranties with an optional purchase link, a product photo and documents."""
from calendar import monthrange
from datetime import date, timedelta, timezone
from typing import Annotated, Literal
from urllib.parse import quote, unquote
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .db import Account, Transaction, TransactionPhoto, Warranty, WarrantyFile, now
from .debt_documents import upload_body
from .debts import valid_recorded_date
from .receipt_storage import clean_receipt_objects, lock_receipt_object, reserve_receipt_object
from .security import lock_owned_profile, require_profile
from .transaction_details import receipt_image

MAX_WARRANTIES = 500
MAX_DOCUMENTS = 10
MAX_PRICE = 9_999_999_999
TERM_LIMITS = {"day": 36_500, "month": 1_200, "year": 100}
# "none" is a warranty nobody has claimed on. A claim ends rejected, refunded or replaced.
ClaimStatus = Literal["none", "filed", "awaiting_return", "awaiting_refund", "awaiting_replacement",
                      "rejected", "refunded", "replaced"]


class WarrantyInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    model_number: str = Field(default="", max_length=80)
    serial_number: str = Field(default="", max_length=80)
    retailer: str = Field(default="", max_length=120)
    purchased_on: date
    return_by: date | None = None
    price: int | None = Field(default=None, strict=True, ge=0, le=MAX_PRICE)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    # Leave both term fields empty for a lifetime warranty.
    term_length: int | None = Field(default=None, strict=True, ge=1)
    term_unit: Literal["day", "month", "year"] | None = None
    transaction_id: str | None = Field(default=None, min_length=1, max_length=36)


class ClaimInput(BaseModel):
    status: ClaimStatus


def warranty_end(start, length, unit):
    """Return the last covered day, or None for a lifetime warranty."""
    if unit is None:
        return None
    if unit == "day":
        return start + timedelta(days=length)
    months = start.month - 1 + length * (12 if unit == "year" else 1)
    year, month = start.year + months // 12, months % 12 + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def claim_time(row):
    stamp = row.claim_updated_at
    if stamp is None:
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def mount_warranties(app, Database, ReadUser, WriteUser, factory, storage):
    prefix = "/api/profiles/{profile_id}/warranties"
    file_path = prefix + "/{warranty_id}/files/{file_id}"

    def linked_transactions(db, profile_id, ids):
        if not ids:
            return {}
        photos = {}
        for photo in db.scalars(select(TransactionPhoto).where(
            TransactionPhoto.profile_id == profile_id, TransactionPhoto.transaction_id.in_(ids),
        ).order_by(TransactionPhoto.id)):
            photos.setdefault(photo.transaction_id, []).append(photo.id)
        rows = db.execute(select(Transaction, Account).join(
            Account, (Account.profile_id == Transaction.profile_id) & (Account.id == Transaction.account_id),
        ).where(Transaction.profile_id == profile_id, Transaction.id.in_(ids)))
        return {row.id: {"id": row.id, "date": row.date, "merchant": row.merchant_override or row.merchant,
                         "amount": row.amount, "currency": row.currency, "account": account.nickname or account.name,
                         "photos": photos.get(row.id, [])} for row, account in rows}

    @app.get(prefix)
    def list_warranties(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        rows = list(db.scalars(select(Warranty).where(Warranty.profile_id == profile_id).order_by(Warranty.name, Warranty.id)))
        transactions = linked_transactions(db, profile_id, {row.transaction_id for row in rows if row.transaction_id})
        return [{
            "id": row.id, "name": row.name, "description": row.description, "modelNumber": row.model_number,
            "serialNumber": row.serial_number, "claimStatus": row.claim_status, "claimUpdatedAt": claim_time(row),
            "retailer": row.retailer, "purchasedOn": row.purchased_on, "price": row.price, "currency": row.currency,
            "termLength": row.term_length, "termUnit": row.term_unit, "expiresOn": row.expires_on,
            "returnBy": row.return_by,
            "transaction": transactions.get(row.transaction_id),
            "photo": next((entry.id for entry in row.files if entry.kind == "photo"), None),
            "documents": [{"id": entry.id, "name": entry.name, "contentType": entry.content_type}
                          for entry in row.files if entry.kind == "document"],
        } for row in rows]

    @app.put(prefix + "/{warranty_id}", status_code=204)
    def save_warranty(profile_id: str, warranty_id: UUID, body: WarrantyInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "Give the product a name.")
        if not valid_recorded_date(body.purchased_on):
            raise HTTPException(422, "Choose a purchase date up to today.")
        if (body.term_length is None) != (body.term_unit is None):
            raise HTTPException(422, "Choose a warranty length and its unit, or neither for a lifetime warranty.")
        if body.term_unit and body.term_length > TERM_LIMITS[body.term_unit]:
            raise HTTPException(422, "Choose a warranty length of up to 100 years.")
        if (body.price is None) != (body.currency is None):
            raise HTTPException(422, "Send the price together with its currency.")
        if body.transaction_id and db.scalar(select(Transaction.id).where(
            Transaction.profile_id == profile_id, Transaction.id == body.transaction_id,
        )) is None:
            raise HTTPException(404, "Transaction not found.")
        key = (profile_id, str(warranty_id))
        row = db.get(Warranty, key)
        return_by = body.return_by if "return_by" in body.model_fields_set else (row.return_by if row else None)
        if return_by and (return_by < body.purchased_on or return_by.year > 2200):
            raise HTTPException(422, "Choose a return deadline on or after the purchase date.")
        if row is None:
            count = db.scalar(select(func.count()).select_from(Warranty).where(Warranty.profile_id == profile_id))
            if count >= MAX_WARRANTIES:
                raise HTTPException(409, f"A profile can track up to {MAX_WARRANTIES} warranties.")
            row = Warranty(profile_id=profile_id, id=key[1])
            db.add(row)
        row.name, row.description, row.serial_number = name, body.description.strip(), body.serial_number.strip()
        row.model_number = body.model_number.strip()
        row.retailer, row.purchased_on = body.retailer.strip(), body.purchased_on
        row.price, row.currency = body.price, body.currency
        row.term_length, row.term_unit = body.term_length, body.term_unit
        row.expires_on = warranty_end(body.purchased_on, body.term_length, body.term_unit)
        row.return_by = return_by
        row.transaction_id = body.transaction_id
        db.commit()

    @app.put(prefix + "/{warranty_id}/claim", status_code=204)
    def set_claim(profile_id: str, warranty_id: UUID, body: ClaimInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        row = db.get(Warranty, (profile_id, str(warranty_id)))
        if row is None:
            raise HTTPException(404, "Warranty not found.")
        if row.claim_status != body.status:
            row.claim_status = body.status
            row.claim_updated_at = None if body.status == "none" else now()
            db.commit()

    @app.delete(prefix + "/{warranty_id}", status_code=204)
    def remove_warranty(profile_id: str, warranty_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        row = db.get(Warranty, (profile_id, str(warranty_id)))
        if row is None:
            return
        keys = [entry.object_key for entry in row.files]
        db.delete(row)
        db.commit()
        if storage is not None:
            for key in keys:
                clean_receipt_objects(factory, storage, key=key)

    @app.put(file_path, status_code=204)
    def add_file(profile_id: str, warranty_id: UUID, file_id: UUID, db: Database, user: WriteUser, request: Request,
                 data: Annotated[bytes, Depends(upload_body)], kind: Literal["photo", "document"] = "document"):
        require_profile(db, user, profile_id, owner=True)
        warranty_key = (profile_id, str(warranty_id))
        key = (*warranty_key, str(file_id))
        if db.get(Warranty, warranty_key) is None:
            raise HTTPException(404, "Warranty not found.")
        if db.get(WarrantyFile, key) is not None:
            return
        if storage is None:
            raise HTTPException(503, "Document storage is not configured.")
        filename = unquote(request.headers.get("X-Daymark-Filename", "")).replace("\\", "/").split("/")[-1].strip()
        if not filename or len(filename) > 150 or any(ord(char) < 32 or ord(char) == 127 for char in filename):
            raise HTTPException(422, "Choose a filename of up to 150 characters.")
        if data.startswith(b"%PDF-") and kind == "document":
            content_type, extension = "application/pdf", "pdf"
        else:
            # Re-encoding drops embedded metadata such as the place a phone photo was taken.
            try:
                data = receipt_image(data)
            except HTTPException:
                choices = "a JPEG, PNG, or WebP photo" if kind == "photo" else "a PDF, JPEG, PNG, or WebP file"
                raise HTTPException(422, f"Choose {choices}.") from None
            content_type, extension = "image/jpeg", "jpg"
        object_key = reserve_receipt_object(factory, extension)
        lock_owned_profile(db, user, profile_id)
        warranty = db.get(Warranty, warranty_key)
        if warranty is None:
            raise HTTPException(404, "Warranty not found.")
        if db.get(WarrantyFile, key) is not None:
            return
        replaced = []
        if kind == "photo":
            for entry in [entry for entry in warranty.files if entry.kind == "photo"]:
                replaced.append(entry.object_key)
                warranty.files.remove(entry)
        elif sum(entry.kind == "document" for entry in warranty.files) >= MAX_DOCUMENTS:
            raise HTTPException(409, f"A warranty can have up to {MAX_DOCUMENTS} documents.")
        lock_receipt_object(db, object_key)
        storage.put_bytes(object_key, data, content_type)
        warranty.files.append(WarrantyFile(id=key[2], name=filename, content_type=content_type, kind=kind,
                                           object_key=object_key))
        db.commit()
        for old in replaced:
            clean_receipt_objects(factory, storage, key=old)

    @app.get(file_path)
    def read_file(profile_id: str, warranty_id: UUID, file_id: UUID, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        entry = db.get(WarrantyFile, (profile_id, str(warranty_id), str(file_id)))
        if entry is None:
            raise HTTPException(404, "File not found.")
        if storage is None:
            raise HTTPException(503, "Document storage is not configured.")
        placement = "inline" if entry.content_type == "image/jpeg" else "attachment"
        return Response(storage.read(entry.object_key), media_type=entry.content_type, headers={
            "Content-Disposition": placement + "; filename*=UTF-8''" + quote(entry.name, safe=""),
            "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
        })

    @app.delete(file_path, status_code=204)
    def remove_file(profile_id: str, warranty_id: UUID, file_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        entry = db.get(WarrantyFile, (profile_id, str(warranty_id), str(file_id)))
        if entry is None:
            return
        object_key = entry.object_key
        db.delete(entry)
        db.commit()
        if storage is not None:
            clean_receipt_objects(factory, storage, key=object_key)
