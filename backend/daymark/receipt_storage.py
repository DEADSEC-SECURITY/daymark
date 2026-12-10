from base64 import b64encode
from contextlib import closing
from datetime import timedelta
from hashlib import md5
import logging

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import select

from .db import DebtDocument, PhysicalAssetFile, ReceiptObject, TransactionPhoto, WarrantyFile, new_id, now


MAX_OBJECT_BYTES = 5 * 1024 * 1024
logger = logging.getLogger(__name__)


class ReceiptStorageError(Exception):
    pass


class ReceiptStorage:
    def __init__(self, client, bucket):
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_settings(cls, settings):
        if not settings.receipt_s3_endpoint:
            return None
        client = boto3.session.Session().client(
            "s3", endpoint_url=settings.receipt_s3_endpoint, region_name="us-east-1",
            aws_access_key_id=settings.receipt_s3_access_key.get_secret_value(),
            aws_secret_access_key=settings.receipt_s3_secret_key.get_secret_value(),
            verify=settings.receipt_s3_ca_bundle or True,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                          connect_timeout=3, read_timeout=5,
                          retries={"mode": "standard", "total_max_attempts": 2},
                          request_checksum_calculation="when_required", response_checksum_validation="when_required"),
        )
        return cls(client, settings.receipt_s3_bucket)

    def put(self, key, image):
        self.put_bytes(key, image, "image/jpeg")

    def put_bytes(self, key, data, content_type):
        if not 0 < len(data) <= MAX_OBJECT_BYTES:
            raise ReceiptStorageError("Invalid receipt object size")
        checksum = b64encode(md5(data, usedforsecurity=False).digest()).decode("ascii")
        self.request("put_object", key, Body=data, ContentType=content_type, ContentMD5=checksum)

    def read(self, key):
        response = self.request("get_object", key)
        try:
            with closing(response["Body"]) as body:
                size = response["ContentLength"]
                if not 0 < size <= MAX_OBJECT_BYTES:
                    raise ReceiptStorageError("Invalid receipt object size")
                data = body.read(size + 1)
                if len(data) != size:
                    raise ReceiptStorageError("Incomplete receipt object")
                return data
        except (BotoCoreError, OSError) as error:
            raise ReceiptStorageError("Could not download receipt object") from error

    def delete(self, key):
        self.request("delete_object", key)

    def request(self, operation, key, **options):
        try:
            return getattr(self.client, operation)(Bucket=self.bucket, Key=key, **options)
        except (BotoCoreError, ClientError, OSError) as error:
            raise ReceiptStorageError(f"RustFS {operation} failed") from error


def reserve_receipt_object(factory, extension):
    key = f"receipts/{new_id()}.{extension}"
    # Keep a durable reference before the network write, even if its outcome or the photo commit is uncertain.
    with factory.begin() as registry:
        registry.add(ReceiptObject(key=key))
    return key


def lock_receipt_object(db, key):
    if db.scalar(select(ReceiptObject).where(ReceiptObject.key == key).with_for_update()) is None:
        raise ReceiptStorageError("The receipt reservation expired")


def save_receipt_object(factory, db, storage, image, *, verify=False):
    key = reserve_receipt_object(factory, "jpg")
    lock_receipt_object(db, key)
    storage.put(key, image)
    if verify and storage.read(key) != image:
        raise ReceiptStorageError("The migrated receipt did not match the original")
    return key


def clean_receipt_objects(factory, storage, *, key=None, limit=50):
    # This also finds uploads interrupted before commit and receipts removed by transaction cascades.
    unreferenced = ~select(TransactionPhoto.id).where(TransactionPhoto.object_key == ReceiptObject.key).exists()
    no_document = ~select(DebtDocument.id).where(DebtDocument.object_key == ReceiptObject.key).exists()
    no_warranty_file = ~select(WarrantyFile.id).where(WarrantyFile.object_key == ReceiptObject.key).exists()
    no_asset_file = ~select(PhysicalAssetFile.id).where(PhysicalAssetFile.object_key == ReceiptObject.key).exists()
    eligible = ReceiptObject.key == key if key is not None else ReceiptObject.created_at <= now() - timedelta(hours=1)
    with factory.begin() as db:
        objects = db.scalars(select(ReceiptObject).where(unreferenced, no_document, no_warranty_file, no_asset_file, eligible)
                             .order_by(ReceiptObject.created_at).limit(limit).with_for_update(skip_locked=True)).all()
        removed = 0
        for entry in objects:
            # An upload can commit between the sweep's first snapshot and acquiring the row lock.
            if db.scalar(select(TransactionPhoto.id).where(TransactionPhoto.object_key == entry.key)):
                continue
            if db.scalar(select(DebtDocument.id).where(DebtDocument.object_key == entry.key)):
                continue
            if db.scalar(select(WarrantyFile.id).where(WarrantyFile.object_key == entry.key)):
                continue
            if db.scalar(select(PhysicalAssetFile.id).where(PhysicalAssetFile.object_key == entry.key)):
                continue
            try:
                storage.delete(entry.key)
            except ReceiptStorageError:
                logger.warning("Receipt storage deletion failed and will be retried")
                break
            db.delete(entry)
            removed += 1
    return removed
