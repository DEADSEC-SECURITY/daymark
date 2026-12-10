import re
import shutil
import subprocess
from datetime import date
from threading import BoundedSemaphore
from typing import Annotated

from fastapi import Depends, HTTPException

from .debt_documents import upload_body
from .monarch_import import money
from .security import require_profile
from .transaction_details import receipt_image


TOTAL = re.compile(r"(?im)^\s*(?:grand\s+total|total(?:\s+(?:amount|due|paid))?)[:\s]+(?:[A-Z]{3}\s*)?[$€£]?\s*([0-9,]+\.[0-9]{2})\s*$")
DATE = re.compile(r"\b(20[0-9]{2})[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12][0-9]|3[01])\b")


def receipt_fields(text):
    totals, dates = set(), set()
    for match in TOTAL.finditer(text):
        try:
            totals.add(money(match[1]))
        except ValueError:
            continue
    for match in DATE.finditer(text):
        try:
            day = date(*(int(part) for part in match.groups()))
            if day <= date.today():
                dates.add(day)
        except ValueError:
            continue
    return {"amount": next(iter(totals)) if len(totals) == 1 else None,
            "purchasedOn": next(iter(dates)) if len(dates) == 1 else None}


def mount_receipt_ocr(app, Database, ReadUser, WriteUser):
    path = "/api/profiles/{profile_id}/receipt-ocr"
    executable = shutil.which("tesseract")
    running = BoundedSemaphore()

    @app.get(path)
    def available(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return {"available": executable is not None}

    @app.post(path)
    def extract(profile_id: str, db: Database, user: WriteUser, data: Annotated[bytes, Depends(upload_body)]):
        require_profile(db, user, profile_id, owner=True)
        if not executable:
            raise HTTPException(503, "Receipt scanning requires Tesseract on this instance.")
        if not running.acquire(blocking=False):
            raise HTTPException(429, "Another receipt is being scanned. Try again shortly.")
        db.rollback()
        try:
            result = subprocess.run([executable, "stdin", "stdout", "-l", "eng", "--psm", "6"],
                                    input=receipt_image(data), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    timeout=10, check=True, env={"OMP_THREAD_LIMIT": "1"})
        except subprocess.TimeoutExpired:
            raise HTTPException(422, "Scanning timed out. Try a clearer crop of the receipt.") from None
        except (OSError, subprocess.CalledProcessError):
            raise HTTPException(503, "Receipt scanning is temporarily unavailable.") from None
        finally:
            running.release()
        return receipt_fields(result.stdout.decode("utf-8", errors="replace"))
