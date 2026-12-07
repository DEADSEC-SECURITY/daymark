from io import BytesIO
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Transaction, TransactionPhoto
from .receipt_storage import clean_receipt_objects, save_receipt_object
from .security import require_profile


MAX_UPLOAD = 1024 * 1024
MAX_PHOTOS = 5


class NoteInput(BaseModel):
    note: str | None = Field(max_length=4000)


async def photo_body(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "Choose a photo under 1 MB")
        data.extend(chunk)
    return data


def receipt_image(data):
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > 25_000_000 or getattr(source, "n_frames", 1) != 1:
                raise HTTPException(422, "Choose a still image under 25 megapixels")
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((1800, 1800))
            output = Image.new("RGB", image.size, "white")
            output.paste(image, mask=image.getchannel("A"))
            encoded = BytesIO()
            output.save(encoded, format="JPEG", quality=85, optimize=True)
            return encoded.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, "Choose a valid JPEG, PNG, or WebP photo") from None


def mount_transaction_details(app, Database, ReadUser, WriteUser, factory, storage):
    prefix = "/api/profiles/{profile_id}/transactions/{transaction_id}"

    def owned_transaction(db, user, profile_id, transaction_id, *, lock=False):
        require_profile(db, user, profile_id, owner=True, lock=lock)
        row = db.scalar(select(Transaction).where(Transaction.profile_id == profile_id, Transaction.id == transaction_id))
        if not row:
            raise HTTPException(404, "Transaction not found")
        return row

    def photos(profile_id, transaction_id):
        return (TransactionPhoto.profile_id == profile_id, TransactionPhoto.transaction_id == transaction_id)

    @app.get(prefix + "/details")
    def details(profile_id: str, transaction_id: str, db: Database, user: ReadUser):
        row = owned_transaction(db, user, profile_id, transaction_id)
        ids = db.scalars(select(TransactionPhoto.id).where(*photos(profile_id, transaction_id)).order_by(TransactionPhoto.id))
        return {"note": row.note, "photos": list(ids)}

    @app.put(prefix + "/note")
    def set_note(profile_id: str, transaction_id: str, body: NoteInput, db: Database, user: WriteUser):
        row = owned_transaction(db, user, profile_id, transaction_id, lock=True)
        row.note = (body.note or "").strip() or None
        db.commit()
        return {"note": row.note}

    @app.post(prefix + "/photos", status_code=201)
    def attach_photo(profile_id: str, transaction_id: str, db: Database, user: WriteUser,
                     data: Annotated[bytearray, Depends(photo_body)]):
        owned_transaction(db, user, profile_id, transaction_id, lock=True)
        attached = list(db.scalars(select(TransactionPhoto.id).where(*photos(profile_id, transaction_id)).limit(MAX_PHOTOS)))
        if len(attached) >= MAX_PHOTOS:
            raise HTTPException(409, "A transaction can have up to five photos")
        image = receipt_image(data)
        if storage is None:
            raise HTTPException(503, "Receipt storage is not configured")
        key = save_receipt_object(factory, db, storage, image)
        photo = TransactionPhoto(profile_id=profile_id, transaction_id=transaction_id, object_key=key)
        db.add(photo)
        db.commit()
        return {"id": photo.id}

    @app.get(prefix + "/photos/{photo_id}")
    def read_photo(profile_id: str, transaction_id: str, photo_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        photo = db.scalar(select(TransactionPhoto).where(*photos(profile_id, transaction_id), TransactionPhoto.id == photo_id))
        if photo is None:
            raise HTTPException(404, "Photo not found")
        if photo.object_key:
            if storage is None:
                raise HTTPException(503, "Receipt storage is not configured")
            image = storage.read(photo.object_key)
        else:
            image = photo.image
        return Response(image, media_type="image/jpeg", headers={
            "X-Content-Type-Options": "nosniff", "Content-Disposition": 'inline; filename="receipt.jpg"',
            "Cross-Origin-Resource-Policy": "same-origin",
        })

    @app.delete(prefix + "/photos/{photo_id}", status_code=204)
    def delete_photo(profile_id: str, transaction_id: str, photo_id: str, db: Database, user: WriteUser):
        owned_transaction(db, user, profile_id, transaction_id, lock=True)
        photo = db.scalar(select(TransactionPhoto).where(*photos(profile_id, transaction_id), TransactionPhoto.id == photo_id))
        key = photo.object_key if photo else None
        if photo:
            db.delete(photo)
        db.commit()
        if key and storage is not None:
            clean_receipt_objects(factory, storage, key=key)
