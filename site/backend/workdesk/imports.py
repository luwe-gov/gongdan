import calendar
import csv
import io
import json
import uuid
from collections import Counter
from datetime import date, datetime
from zipfile import BadZipFile, ZipFile

from django.db import IntegrityError, transaction
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .assets import add_asset
from .models import Asset, AssetEvent, CustomerGroup, DeviceModel, ImportBatch, ImportRow, Repair, RepairVendor, StockRecord, Store, Ticket, User
from .serializers import CreateSerializer
from .services import activity, create_ticket

MAX_ROWS = 500
MAX_UPLOAD = 8 * 1024 * 1024
BULK_COLUMNS = ["store_no", "title", "description", "category", "priority", "service"]
TICKET_STATES = {
    "新建": "new", "已分配": "assigned", "已分派": "assigned", "进行中": "active", "暂停": "paused",
    "处理完毕": "finished", "已完毕": "finished", "已关闭": "finished", "待确认": "finished",
    "已撤销": "cancelled", "已删除": "cancelled", "合并": "cancelled",
    **{value: value for value in ("new", "assigned", "active", "paused", "finished", "cancelled")},
}
ASSET_STATES = {
    "在用": "in_store", "使用中": "in_store", "在店": "in_store", "闭店": "closed",
    "备品备件": "spare", "备件": "spare", "在库": "in_stock", "维修": "repairing",
    "维修中": "repairing", "待维修": "to_repair", "报废": "scrapped", "封存": "sealed",
    **{value: value for value in Asset.Status.values},
}
CATEGORIES = {"硬件故障": "hardware", "软件故障": "software", "网络故障": "network", "业务问题": "business"}


def workbook_bytes(headings, rows):
    book = Workbook()
    sheet = book.active
    sheet.append(headings)
    for row in rows:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str) and cell.value[:1] in ("=", "+", "-", "@"):
                cell.data_type = "s"
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def read_rows(upload):
    if upload.size > MAX_UPLOAD:
        raise ValidationError("导入文件不能超过 8 MB")
    filename = upload.name.lower()
    try:
        if filename.endswith(".xlsx"):
            with ZipFile(upload) as archive:
                entries = archive.infolist()
                if len(entries) > 150 or sum(entry.file_size for entry in entries) > 25 * 1024 * 1024:
                    raise ValidationError("Excel 工作簿展开后过大")
            upload.seek(0)
            book = load_workbook(upload, read_only=True, data_only=True, keep_links=False)
            try:
                sheet = book.active
                if sheet.max_column and sheet.max_column > 64:
                    raise ValidationError("导入表格最多 64 列")
                it = sheet.values
                headings = [str(cell).strip() if cell is not None else "" for cell in next(it, [])]
                if not headings or any(not name for name in headings) or len(set(headings)) != len(headings):
                    raise ValidationError("Excel 首行必须为非空且唯一的字段名")
                return normalize_rows(dict(zip(headings, row)) for row in it if any(value is not None for value in row))
            finally:
                book.close()
        if filename.endswith(".csv"):
            reader = csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig")))
            if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
                raise ValidationError("CSV 首行必须为唯一的字段名")
            return normalize_rows(reader)
        if filename.endswith(".json"):
            rows = json.load(upload)
            if not isinstance(rows, list):
                raise ValidationError("JSON 文件须包含记录数组")
            return normalize_rows(rows)
    except (BadZipFile, InvalidFileException, UnicodeError, ValueError, OSError) as exc:
        raise ValidationError("文件无法读取，请检查 CSV、Excel 或 JSON 格式") from exc
    raise ValidationError("仅支持 CSV、Excel 和 JSON 文件")


def normalize_rows(rows):
    result = []
    for row in rows:
        if len(result) >= MAX_ROWS:
            raise ValidationError(f"每批最多 {MAX_ROWS} 行")
        if not isinstance(row, dict) or len(row) > 64 or None in row:
            raise ValidationError("每行必须与表头匹配")
        clean = {}
        for key, value in row.items():
            value = value.isoformat() if isinstance(value, (datetime, date)) else str(value).strip() if value is not None else ""
            if len(value) > 20000:
                raise ValidationError("导入字段不能超过 20000 字符")
            clean[str(key).strip()] = value
        result.append(clean)
    if not result:
        raise ValidationError("文件没有数据行")
    return result


def period_dates(period, start):
    if period == "day":
        return start, start
    return start.replace(day=1), start.replace(day=calendar.monthrange(start.year, start.month)[1])


def load(batch, upload):
    rows = read_rows(upload)
    with transaction.atomic():
        locked = ImportBatch.objects.select_for_update().get(pk=batch.pk)
        if locked.status != "created":
            raise ValidationError("本批次已有文件")
        ImportRow.objects.bulk_create([ImportRow(batch=locked, row_no=index, data=row) for index, row in enumerate(rows, 2)])
        locked.filename, locked.status = upload.name[:160], "uploaded"
        locked.save(update_fields=["filename", "status", "changed_at"])
    return locked


def value(row, key, length, *, required=True):
    result = row.get(key, "")
    if required and not result:
        raise ValidationError(f"{key} 为必填字段")
    if len(result) > length:
        raise ValidationError(f"{key} 最长 {length} 字符")
    return result


def row_date(row, key, batch):
    try:
        result = serializers.DateTimeField().run_validation(row[key])
    except KeyError as exc:
        raise ValidationError(f"缺少 {key}") from exc
    if not batch.start_on <= timezone.localdate(result) <= batch.end_on:
        raise ValidationError(f"{key} 不在导入日期范围内")
    return result


def store_for(row):
    store = Store.objects.select_related("group").filter(number=row.get("store_no"), import_rolled_back=False).first()
    if not store:
        raise ValidationError("门店编号不存在")
    return store


def group_for(row):
    group = CustomerGroup.objects.filter(name=row.get("customer_group")).first()
    if not group:
        raise ValidationError("客户组不存在")
    return group


def ticket_data(row, batch):
    store = store_for(row)
    category = row.get("category", "")
    category = CATEGORIES.get(category, category)
    service_id = None
    if row.get("service"):
        from .models import ServiceItem
        service_id = ServiceItem.objects.filter(code=row["service"]).values_list("pk", flat=True).first()
        if not service_id:
            raise ValidationError("服务目录不存在")
    serializer = CreateSerializer(data={
        "store": store.pk, "title": row.get("title"), "description": row.get("description", ""),
        "category": category, "service": service_id, **({"priority": row["priority"]} if row.get("priority") else {}),
    }, context={"user": batch.operator})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def map_row(row, batch):
    kind = batch.kind
    if kind == "bulk":
        return "", ticket_data(row, batch), None
    if kind == "customer":
        key = value(row, "store_no", 40)
        zone = row.get("zone")
        if zone not in {"A", "B"}:
            raise ValidationError("区域须为 A 或 B")
        return key, {
            "number": key, "name": value(row, "name", 100), "group": group_for(row), "zone": zone,
        }, Store.objects.filter(number=key).first()
    if kind == "ticket":
        key = value(row, "legacy_no", 80)
        status = TICKET_STATES.get(row.get("status"))
        if not status:
            raise ValidationError("未映射的工单状态")
        history_date = row_date(row, "created_at", batch)
        dates = {
            field: serializers.DateTimeField().run_validation(row[field]) if row.get(field) else None
            for field in ("responded_at", "finished_at")
        }
        if any(item and item < history_date for item in dates.values()):
            raise ValidationError("历史处理时间不能早于创建时间")
        values = {
            **ticket_data(row, batch), "legacy_no": key, "status": status,
            "solution": row.get("solution", ""), "source": "import", "sla_imported": True,
            "created_at": history_date, **dates,
        }
        return key, values, Ticket.objects.filter(legacy_no=key).first()
    if kind == "asset":
        key = value(row, "legacy_code", 80)
        store = store_for(row) if row.get("store_no") else None
        zone = store.zone if store else row.get("zone")
        if zone not in {"A", "B"}:
            raise ValidationError("区域须为 A 或 B")
        group = store.group if store else group_for(row)
        model_name = value(row, "model", 100)
        brand = value(row, "brand", 80, required=False)
        original = value(row, "status", 100)
        status = ASSET_STATES.get(original, Asset.Status.SPECIAL)
        if status == Asset.Status.IN_STORE and not store:
            raise ValidationError("在店资产须指定门店")
        sn = value(row, "sn", 120, required=False) or None
        existing = Asset.objects.filter(legacy_code=key).first()
        if sn and Asset.objects.filter(sn=sn).exclude(pk=existing.pk if existing else None).exists():
            raise ValidationError("序列号已被其他资产使用")
        return key, {
            "legacy_code": key, "name": value(row, "name", 120), "status": status,
            "store": store, "customer_group": group, "zone": zone, "sn": sn,
            "model_name": model_name, "brand": brand,
            "special_reason": "" if status == original or original in ASSET_STATES else f"待核对旧状态：{original}",
            "enabled_on": serializers.DateField().run_validation(row["enabled_on"]) if row.get("enabled_on") else None,
            "warehouse": value(row, "warehouse", 100, required=False),
        }, existing
    if kind in {"stock", "repair"}:
        key = value(row, "legacy_key", 80)
        asset = Asset.objects.filter(legacy_code=row.get("asset_legacy_code"), import_rolled_back=False).first()
        if not asset:
            raise ValidationError("未找到关联历史资产")
        occurred = row_date(row, "occurred_at", batch)
        note = value(row, "note", 200, required=False)
        if kind == "stock":
            stock_kind = row.get("type")
            if stock_kind not in StockRecord.Kind.values:
                raise ValidationError("未知的出入库类型")
            linked = None
            if row.get("ticket_legacy_no"):
                linked = Ticket.objects.filter(legacy_no=row["ticket_legacy_no"], import_rolled_back=False).first()
                if not linked or linked.customer_group_id != asset.customer_group_id:
                    raise ValidationError("关联历史工单不存在或与资产不匹配")
            return key, {
                "kind": stock_kind, "legacy_key": key, "asset": asset, "ticket": linked,
                "store": linked.store if linked else asset.store, "occurred_at": occurred,
                "condition": note, "status": StockRecord.Status.APPROVED,
            }, StockRecord.objects.filter(legacy_key=key).first()
        result = row.get("result", "")
        if result not in {"", "fixed", "scrapped"}:
            raise ValidationError("未知的维修结果")
        returned = serializers.DateTimeField().run_validation(row["returned_at"]) if row.get("returned_at") else None
        if returned and returned < occurred:
            raise ValidationError("返回时间不能早于送修时间")
        return key, {
            "asset": asset, "legacy_key": key, "occurred_at": occurred,
            "returned_at": returned, "result": result, "note": note,
            "vendor_name": value(row, "vendor", 120, required=False),
        }, Repair.objects.filter(legacy_key=key).first()
    raise ValidationError("不支持的导入对象")


def summarize(batch, *, limit=MAX_ROWS):
    rows = list(batch.rows.values("row_no", "legacy_key", "status", "message", "target_id")[:limit])
    return {
        "id": batch.id, "kind": batch.kind, "period": batch.period, "start_on": batch.start_on,
        "end_on": batch.end_on, "status": batch.status, "filename": batch.filename, "rows": rows,
        "counts": dict(Counter(row["status"] for row in rows)),
    }


def row_error(error):
    if isinstance(error, ValidationError):
        if isinstance(error.detail, dict):
            return "; ".join(f"{key}: {', '.join(map(str, val)) if isinstance(val, list) else val}" for key, val in error.detail.items())
        return "; ".join(map(str, error.detail)) if isinstance(error.detail, list) else str(error.detail)
    return "记录与既有数据冲突"


@transaction.atomic
def validate(batch_id):
    batch = ImportBatch.objects.select_for_update().get(pk=batch_id)
    if batch.status not in {"uploaded", "validated", "failed"}:
        raise ValidationError("当前批次不可校验")
    seen = set()
    updates = []
    for row in batch.rows.all():
        try:
            key, _, existing = map_row(row.data, batch)
            row.legacy_key = key
            if key and (key in seen or existing):
                row.status, row.message = "skipped", "旧系统编号已存在"
            else:
                row.status, row.message = "ok", ""
            if key:
                seen.add(key)
        except ValidationError as exc:
            row.status, row.message = "error", row_error(exc)
        updates.append(row)
    ImportRow.objects.bulk_update(updates, ["legacy_key", "status", "message"])
    batch.status = "validated"
    batch.save(update_fields=["status", "changed_at"])
    return batch


def insert(batch, row, values):
    actor = batch.operator
    if batch.kind == "customer":
        return Store.objects.create(**values)
    if batch.kind == "asset":
        brand, name = values.pop("brand"), values.pop("model_name")
        model, _ = DeviceModel.objects.get_or_create(brand=brand, name=name)
        return add_asset(actor, {**values, "model": model}, "import")
    if batch.kind == "ticket":
        created = values.pop("created_at")
        ticket, _ = create_ticket(actor, values, historical=True)
        Ticket.objects.filter(pk=ticket.pk).update(created_at=created)
        ticket.created_at = created
        from . import sla
        sla.configure(ticket)
        if ticket.finished_at and ticket.due_at:
            ticket.sla_breached = ticket.finished_at > ticket.due_at
            ticket.save(update_fields=["sla_breached"])
        return ticket
    if batch.kind == "stock":
        occurred = values.pop("occurred_at")
        record = StockRecord.objects.create(**values, operator=actor, auditor=actor, audited_at=occurred)
        StockRecord.objects.filter(pk=record.pk).update(created_at=occurred)
        return record
    if batch.kind == "repair":
        occurred, vendor_name = values.pop("occurred_at"), values.pop("vendor_name")
        vendor = RepairVendor.objects.get_or_create(name=vendor_name)[0] if vendor_name else None
        record = Repair.objects.create(**values, operator=actor, vendor=vendor)
        Repair.objects.filter(pk=record.pk).update(started_at=occurred)
        return record
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"gongdan:bulk:{batch.pk}:{row.row_no}")
    return create_ticket(actor, values, key)[0]


@transaction.atomic
def commit(batch_id):
    batch = ImportBatch.objects.select_for_update().get(pk=batch_id)
    if batch.status not in {"queued", "validated"}:
        return batch
    for row in batch.rows.filter(status="ok"):
        try:
            with transaction.atomic():
                _, values, exists = map_row(row.data, batch)
                if exists:
                    row.status, row.message = "skipped", "旧系统编号已存在"
                else:
                    record = insert(batch, row, values)
                    row.status, row.message, row.target_id = "imported", getattr(record, "special_reason", ""), record.pk
        except (ValidationError, IntegrityError) as exc:
            row.status, row.message = "error", row_error(exc)
        row.save(update_fields=["status", "message", "target_id"])
    batch.status = "done"
    batch.save(update_fields=["status", "changed_at"])
    return batch


@transaction.atomic
def rollback(batch_id, actor):
    batch = ImportBatch.objects.select_for_update().get(pk=batch_id)
    if batch.kind == "bulk" or batch.status != "done":
        raise ValidationError("仅已完成的历史批次可以回滚")
    for row in batch.rows.filter(status="imported"):
        if batch.kind == "ticket":
            ticket = Ticket.objects.select_for_update().get(pk=row.target_id)
            referenced = (
                ticket.activities.exclude(action="import").exists() or ticket.stock_records.filter(import_rolled_back=False).exists()
                or ticket.attachments.exists() or ticket.mailsnapshot_set.exists()
            )
            if not referenced:
                ticket.import_rolled_back = True
                ticket.save(update_fields=["import_rolled_back"])
                activity(ticket, actor, "import_rollback")
        elif batch.kind == "asset":
            asset = Asset.objects.select_for_update().get(pk=row.target_id)
            referenced = (
                asset.events.exclude(source="import").exists() or asset.stockrecord_set.filter(import_rolled_back=False).exists() or asset.repairs.filter(voided=False).exists()
                or asset.reported_tickets.filter(import_rolled_back=False).exists() or asset.installed_replacements.exists()
                or asset.removed_replacements.exists()
            )
            if not referenced:
                asset.import_rolled_back = True
                asset.save(update_fields=["import_rolled_back"])
                AssetEvent.objects.create(
                    asset=asset, actor=actor, from_status=asset.status, to_status=asset.status, source="import_rollback",
                )
        elif batch.kind == "stock":
            record = StockRecord.objects.select_for_update().get(pk=row.target_id)
            referenced = False
            record.import_rolled_back = True
            record.save(update_fields=["import_rolled_back"])
        elif batch.kind == "repair":
            repair = Repair.objects.select_for_update().get(pk=row.target_id)
            referenced = repair.stockrecord_set.filter(import_rolled_back=False).exists()
            if not referenced:
                repair.voided = True
                repair.save(update_fields=["voided"])
        else:
            store = Store.objects.select_for_update().get(pk=row.target_id)
            referenced = (
                store.ticket_set.filter(import_rolled_back=False).exists() or store.asset_set.filter(import_rolled_back=False).exists()
                or store.opencloserecord_set.exists() or User.objects.filter(store=store).exists()
                or store.stockrecord_set.filter(import_rolled_back=False).exists()
            )
            if not referenced:
                store.import_rolled_back = True
                store.save(update_fields=["import_rolled_back"])
        row.status, row.message = ("retained", "目标已有后续操作") if referenced else ("rolled_back", "")
        row.save(update_fields=["status", "message"])
    batch.status = "rolled_back"
    batch.save(update_fields=["status", "changed_at"])
    return batch
