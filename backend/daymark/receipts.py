"""Maintenance for existing receipt images and unreferenced RustFS objects."""
from argparse import ArgumentParser

from sqlalchemy import select

from .config import get_settings
from .db import TransactionPhoto, session_factory
from .receipt_storage import ReceiptStorage, ReceiptStorageError, clean_receipt_objects, save_receipt_object


def backfill(factory, storage, limit):
    with factory() as db:
        ids = list(db.scalars(select(TransactionPhoto.id).where(TransactionPhoto.image.is_not(None))
                              .order_by(TransactionPhoto.id).limit(limit)))
    moved = 0
    for photo_id in ids:
        with factory.begin() as db:
            photo = db.scalar(select(TransactionPhoto).where(TransactionPhoto.id == photo_id,
                              TransactionPhoto.image.is_not(None)).with_for_update())
            if photo is None:
                continue
            photo.object_key = save_receipt_object(factory, db, storage, photo.image, verify=True)
            photo.image = None
        moved += 1
    return moved


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backfill", "cleanup"))
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    if not 1 <= args.limit <= 500:
        parser.error("--limit must be between 1 and 500")
    settings = get_settings()
    storage = ReceiptStorage.from_settings(settings)
    if storage is None:
        parser.error("Configure receipt storage before running maintenance")
    factory = session_factory(settings.database_url)
    action = backfill if args.action == "backfill" else clean_receipt_objects
    try:
        count = action(factory, storage, limit=args.limit)
    except ReceiptStorageError as error:
        parser.exit(1, f"Receipt maintenance stopped: {error}\n")
    print(count)


if __name__ == "__main__":
    main()
