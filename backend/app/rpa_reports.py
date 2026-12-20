"""Server-owned sales exports. Neither the filename nor the cells come from the client."""

import csv
import os
import re
import stat
from collections.abc import Iterable, Iterator
from contextlib import suppress
from datetime import UTC, date, datetime, time
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from typing import BinaryIO
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import event
from sqlmodel import Session, col, func, select
from starlette.background import BackgroundTask

from app.core.config import settings
from app.models import Order, RpaTask

type SalesRow = tuple[str, int, Decimal]
HEADINGS = ("UTC date", "Paid orders", "Sales amount")
MOCK_SALES: tuple[SalesRow, ...] = (
    ("2026-12-01", 2, Decimal("59.80")),
    ("2026-12-20", 1, Decimal("29.90")),
)


def validate_path(value: str) -> None:
    if not re.fullmatch(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(csv|xlsx)", value):
        raise HTTPException(422, "报表路径无效")


def _filename(task: RpaTask) -> str:
    # One component under the trusted mount avoids following intermediate links.
    fmt = task.payload["format"]
    if fmt not in ("csv", "xlsx"):
        raise HTTPException(422, "报表格式无效")
    return f"{task.id.hex}-{task.attempt_no}.{fmt}"


def _sales(session: Session, task: RpaTask) -> Iterator[SalesRow]:
    filters = task.payload["filters"]
    start = date.fromisoformat(filters["from"]) if "from" in filters else date.min
    end = date.fromisoformat(filters["to"]) if "to" in filters else date.max
    if task.provider == "mock":
        for row in MOCK_SALES:
            if start <= date.fromisoformat(row[0]) <= end:
                yield row
        return

    # Group by paid date in UTC. Only dates and numeric aggregates are exported,
    # so product names, customer data and spreadsheet formulas cannot leak in.
    paid = col(Order.paid_at)
    day = func.date(func.timezone("UTC", paid))
    query = (
        select(day, func.count(), func.sum(col(Order.total_amount)))
        .where(
            col(Order.status).in_(("paid", "shipped", "completed")),
            paid >= datetime.combine(start, time.min, UTC),
            paid <= datetime.combine(end, time.max, UTC),
        )
        .group_by(day)
        .order_by(day)
    )
    for paid_day, count, amount in session.exec(query):
        yield paid_day.isoformat(), count, amount


def _csv(rows: Iterable[SalesRow]) -> bytes:
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(HEADINGS)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def _xlsx(rows: Iterable[SalesRow]) -> bytes:
    """A single SpreadsheetML worksheet with inline strings and numeric cells."""
    out = BytesIO()
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    sheet = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with ZipFile(out, "w", ZIP_DEFLATED) as book:
        book.writestr(
            "[Content_Types].xml",
            """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
            <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
            <Default Extension="xml" ContentType="application/xml"/>
            <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
            <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
            </Types>""",
        )
        book.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        book.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{sheet}" xmlns:r="{rel}"><sheets><sheet name="Sales" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        book.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        with book.open("xl/worksheets/sheet1.xml", "w") as xml:
            xml.write(
                f'<worksheet xmlns="{sheet}"><cols><col min="1" max="3" width="20" customWidth="1"/></cols><sheetData>'.encode()
            )
            xml.write(b"<row>")
            for title in HEADINGS:
                xml.write(
                    f'<c t="inlineStr"><is><t>{escape(title)}</t></is></c>'.encode()
                )
            xml.write(b"</row>")
            for day, count, amount in rows:
                xml.write(
                    (
                        f'<row><c t="inlineStr"><is><t>{escape(day)}</t></is></c>'
                        f"<c><v>{count}</v></c><c><v>{amount}</v></c></row>"
                    ).encode()
                )
            xml.write(b"</sheetData></worksheet>")
    return out.getvalue()


def _remove(path: Path) -> None:
    with suppress(OSError):
        path.unlink(missing_ok=True)


def generate_report(session: Session, task: RpaTask) -> str:
    name = _filename(task)
    root = Path(settings.RPA_EXPORT_ROOT)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root.resolve(strict=True) / name
    rows = _sales(session, task)
    content = _csv(rows) if name.endswith(".csv") else _xlsx(rows)
    # Exclusive creation also rejects pre-planted files and symbolic links.
    with path.open("xb") as file:
        transaction = session.get_transaction()

        def discard_uncommitted(owner: Session) -> None:
            # A later rollback on a reused Session must not delete this file.
            if owner.get_transaction() is transaction:
                _remove(path)

        event.listen(session, "after_rollback", discard_uncommitted, once=True)
        try:
            file.write(content)
            file.flush()
        except OSError:
            file.close()
            _remove(path)
            raise
    return name


def _chunks(file: BinaryIO) -> Iterator[bytes]:
    with file:
        while chunk := file.read(65536):
            yield chunk


def download_report(task: RpaTask) -> StreamingResponse:
    name = task.export_file_path or ""
    validate_path(name)
    if name != _filename(task):
        raise HTTPException(422, "报表路径与任务不匹配")
    try:
        root = Path(settings.RPA_EXPORT_ROOT).resolve(strict=True)
        path = root / name
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or path.resolve(strict=True).parent != root:
            raise HTTPException(422, "报表路径无效")
        # Stream from the checked descriptor. Never reopen the path after validation.
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        file = os.fdopen(os.open(path, flags), "rb")
        if not os.path.samestat(before, os.fstat(file.fileno())):
            file.close()
            raise HTTPException(422, "报表文件已改变")
    except FileNotFoundError:
        raise HTTPException(404, "报表文件不存在") from None
    except OSError:
        raise HTTPException(422, "报表文件不可用") from None
    media_type = (
        "text/csv"
        if name.endswith(".csv")
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return StreamingResponse(
        _chunks(file),
        media_type=media_type,
        background=BackgroundTask(file.close),
        headers={
            "Content-Disposition": f'attachment; filename="sales-{name}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
