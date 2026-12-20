import uuid

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from . import sla
from .models import Asset, AssetEvent, Attachment, Repair, Replacement, StockRecord, Ticket, User
from .selectors import ASSIGNMENT_ROLES, visible_to
from .services import CLOSED, InvalidTransition, activity, available_actions, lock_ticket, transition

Status = Asset.Status
ASSIGNABLE = {Status.IN_STOCK, Status.SPARE, Status.CLOSED}
STOCK_ROLES = ASSIGNMENT_ROLES | {User.Role.WAREHOUSE}
AUDIT_ROLES = {User.Role.WAREHOUSE, User.Role.ADMIN}
PHOTO_KINDS = {"sn", "position", "fault_before", "fault_after"}
STATUS_GROUPS = {
    "assignable": ASSIGNABLE,
    "assigned": {Status.PENDING_ARRIVAL, Status.IN_STORE, Status.REPAIRING},
    "unassignable": {Status.TO_REPAIR, Status.SCRAPPED, Status.SEALED},
    "other": {Status.SPECIAL},
}
MANUAL_MOVES = {
    Status.IN_STOCK: {Status.SPARE, Status.SEALED},
    Status.CLOSED: {Status.IN_STOCK, Status.SPARE, Status.TO_REPAIR, Status.SCRAPPED, Status.SEALED},
    Status.IN_STORE: {Status.CLOSED, Status.SEALED, Status.SPECIAL},
    Status.SEALED: {Status.IN_STOCK},
    Status.SPECIAL: {Status.CLOSED, Status.IN_STORE},
    Status.TO_REPAIR: {Status.SCRAPPED},
}


def assets_for(user):
    return visible_to(
        Asset.objects.filter(import_rolled_back=False).select_related("model", "store", "customer_group", "occupied_by"),
        user,
    )


def asset_for(user, key):
    try:
        return assets_for(user).get(Q(sn=key) | Q(code=key))
    except Asset.DoesNotExist as exc:
        raise NotFound("未找到设备") from exc
    except Asset.MultipleObjectsReturned as exc:
        raise ValidationError("设备标识不唯一，请使用设备编号") from exc


def asset_lock(asset):
    return Asset.objects.select_for_update().get(pk=asset.pk)


def snapshot(asset):
    return {
        "status": asset.status, "store_id": asset.store_id, "warehouse": asset.warehouse,
        "occupied_by_id": asset.occupied_by_id,
        "enabled_on": asset.enabled_on.isoformat() if asset.enabled_on else None,
    }


def move(asset, to_status, user, source, source_id=None, note="", **changes):
    previous = asset.status
    asset.status = to_status
    for name, value in changes.items():
        setattr(asset, name, value)
    asset.save(update_fields=["status", *changes.keys()])
    AssetEvent.objects.create(
        asset=asset, actor=user, from_status=previous, to_status=to_status,
        source=source, source_id=source_id, note=note,
    )


def new_code(store, zone):
    return f"ASSET{store.number if store else zone}-{uuid.uuid4().hex[:12].upper()}"


@transaction.atomic
def add_asset(user, values, source="manual", *, pending_stock=False):
    store = values.get("store")
    group = values.get("customer_group")
    zone = values.get("zone")
    if store:
        if (group and group.pk != store.group_id) or (zone and zone != store.zone):
            raise ValidationError("门店、客户组和区域须一致")
        group, zone = store.group, store.zone
    if not group or zone not in {"A", "B"}:
        raise ValidationError("请选择资产所属客户组和区域")
    if values["status"] == Status.IN_STORE and not store:
        raise ValidationError("在店设备必须指定门店")
    if values["status"] == Status.IN_STORE and not values.get("enabled_on") and source == "manual":
        raise ValidationError("请输入启用日期")
    if values.get("sn") and Asset.objects.filter(sn=values["sn"]).exists():
        raise ValidationError("序列号已存在")
    code = values.get("code") or new_code(store, zone)
    if Asset.objects.filter(code=code).exists():
        raise ValidationError("设备编号已存在")
    original = values["status"]
    prior = Status.SPECIAL if pending_stock else original
    asset = Asset.objects.create(
        **{**values, "status": prior, "customer_group": group, "zone": zone, "code": code},
    )
    if not assets_for(user).filter(pk=asset.pk).exists():
        raise PermissionDenied("设备不在您的管理范围内")
    AssetEvent.objects.create(asset=asset, actor=user, to_status=asset.status, source=source)
    if pending_stock:
        stock(asset, StockRecord.Kind.IN, original, user, store=store)
    return asset


def pending(asset):
    return StockRecord.objects.filter(asset=asset, status=StockRecord.Status.PENDING).exists()


def stock(asset, kind, to_status, user, *, ticket=None, store=None, condition="", repair=None, repair_snapshot=None, **changes):
    if pending(asset):
        raise InvalidTransition("设备已有待审核的出入库记录")
    record = StockRecord.objects.create(
        kind=kind, asset=asset, ticket=ticket, store=store, asset_snapshot=snapshot(asset),
        condition=condition, operator=user, repair=repair, repair_snapshot=repair_snapshot or {},
    )
    move(asset, to_status, user, "stock", record.pk, condition, **changes)
    return record


def scoped_ticket(user, number):
    ticket = lock_ticket(user, number)
    if ticket.assignee_id != user.pk and user.role not in ASSIGNMENT_ROLES:
        raise PermissionDenied("仅处理人或服务台可操作设备")
    if not ticket.replacement_needed or ticket.status in CLOSED:
        raise InvalidTransition("当前工单不可登记更换设备")
    return ticket


def checkout_record(ticket):
    return ticket.stock_records.filter(kind=StockRecord.Kind.OUT).exclude(status=StockRecord.Status.REJECTED).first()


def return_record(ticket):
    return ticket.stock_records.filter(kind=StockRecord.Kind.IN).exclude(status=StockRecord.Status.REJECTED).first()


@transaction.atomic
def checkout(user, number, values):
    ticket = scoped_ticket(user, number)
    existing = checkout_record(ticket)
    if existing:
        if values["key"] in {existing.asset.sn, existing.asset.code}:
            return existing
        raise InvalidTransition("工单已有领取记录")
    if ticket.status not in {Ticket.Status.NEW, Ticket.Status.ASSIGNED, Ticket.Status.ACTIVE}:
        raise InvalidTransition("工单当前不可领取设备")
    try:
        asset = asset_lock(asset_for(user, values["key"]))
    except NotFound:
        model = values.get("model")
        if not model:
            raise
        if Asset.objects.filter(Q(sn=values["key"]) | Q(code=values["key"])).exists():
            raise NotFound("未找到可用设备")
        asset = Asset.objects.create(
            name=model.name, code=new_code(ticket.store, ticket.zone), sn=values["key"],
            model=model, status=Status.SPECIAL, customer_group=ticket.customer_group, zone=ticket.zone,
            special_reason="现场临时登记，待仓库核对",
        )
        AssetEvent.objects.create(asset=asset, actor=user, to_status=asset.status, source="temporary")
    if (
        asset.customer_group_id != ticket.customer_group_id or asset.zone != ticket.zone
        or asset.occupied_by_id or (asset.status not in {Status.IN_STOCK, Status.SPARE}
            and not (asset.status == Status.SPECIAL and asset.special_reason.startswith("现场临时登记")))
    ):
        raise InvalidTransition("设备不可领取")
    if ticket.status in {Ticket.Status.NEW, Ticket.Status.ASSIGNED}:
        if "accept" not in available_actions(ticket, user):
            raise InvalidTransition("请由当前指派的处理人领取")
        transition(user, number, "accept", {})
    record = stock(
        asset, StockRecord.Kind.OUT, Status.PENDING_ARRIVAL, user, ticket=ticket,
        store=ticket.store, occupied_by=ticket, store_id=None,
    )
    activity(ticket, user, "device_checkout", asset.sn or asset.code)
    return record


@transaction.atomic
def replace(user, number, values):
    ticket = scoped_ticket(user, number)
    outbound = checkout_record(ticket)
    if not outbound or ticket.status != Ticket.Status.ACTIVE:
        raise InvalidTransition("请先完成设备领取")
    new_asset = outbound.asset
    if values["new_key"] not in {new_asset.sn, new_asset.code}:
        raise ValidationError("新设备序列号和领取记录不一致")
    if not new_asset.sn:
        raise ValidationError("领取设备须有序列号")
    existing = Replacement.objects.filter(ticket=ticket).first()
    if existing and return_record(ticket):
        if values["old_key"] in {existing.old_asset.sn, existing.old_asset.code} and existing.new_asset_id == new_asset.pk:
            return existing
        raise InvalidTransition("工单已有坏件入库记录")
    old_asset = asset_for(user, values["old_key"])
    if old_asset.pk == new_asset.pk or old_asset.store_id != ticket.store_id or not old_asset.sn:
        raise ValidationError("旧设备须为本店设备，且新旧设备序列号不同")
    if old_asset.status != Status.IN_STORE or (ticket.reported_asset_id and old_asset.pk != ticket.reported_asset_id):
        raise InvalidTransition("旧设备不符合本工单登记")
    relation, _ = Replacement.objects.update_or_create(
        ticket=ticket, defaults={
            "old_asset": old_asset, "new_asset": new_asset, "return_reason": "", "return_note": "",
        },
    )
    activity(ticket, user, "device_replace", f"{old_asset.sn} → {new_asset.sn}")
    return relation


@transaction.atomic
def checkin(user, number, values):
    ticket = scoped_ticket(user, number)
    relation = Replacement.objects.filter(ticket=ticket).first()
    if not relation or ticket.status != Ticket.Status.ACTIVE:
        raise InvalidTransition("请先完成设备更换登记")
    existing = return_record(ticket)
    reason, note = values.get("reason"), values.get("note", "")
    if existing:
        if reason:
            raise InvalidTransition("工单已有坏件入库记录")
        return existing
    if reason:
        if not note:
            raise ValidationError("请输入不入库原因说明")
        relation.return_reason, relation.return_note = reason, note
        relation.save(update_fields=["return_reason", "return_note"])
        activity(ticket, user, "device_checkin", note)
        return None
    asset = asset_lock(relation.old_asset)
    if asset.status != Status.IN_STORE or asset.store_id != ticket.store_id:
        raise InvalidTransition("坏件已入库或当前不可登记")
    relation.return_reason = relation.return_note = ""
    relation.save(update_fields=["return_reason", "return_note"])
    record = stock(
        asset, StockRecord.Kind.IN, Status.TO_REPAIR, user, ticket=ticket, store=ticket.store,
        condition=values.get("condition", ""), store_id=None, warehouse=values.get("warehouse", "维修仓"),
    )
    activity(ticket, user, "device_checkin", asset.sn or asset.code)
    return record


def finish_replacement(ticket, actor):
    problems = []
    outbound = checkout_record(ticket)
    relation = Replacement.objects.filter(ticket=ticket).first()
    if not outbound:
        problems.append("领取设备")
    if not relation or not outbound or relation.new_asset_id != outbound.asset_id:
        problems.append("新旧设备序列号登记")
    if not return_record(ticket) and not (relation and relation.return_reason):
        problems.append("坏件入库或处置说明")
    kinds = set(ticket.attachments.filter(kind__in=PHOTO_KINDS).values_list("kind", flat=True))
    if kinds != PHOTO_KINDS:
        problems.append("SN、摆放位置和故障前后照片")
    if problems:
        raise ValidationError({"message": "未完成：" + "、".join(problems), "missing": problems})
    asset = asset_lock(outbound.asset)
    if asset.status != Status.PENDING_ARRIVAL or asset.occupied_by_id != ticket.pk:
        raise InvalidTransition("新设备已变更，请核对出库记录")
    move(
        asset, Status.IN_STORE, actor, "finish", ticket.pk,
        store=ticket.store, enabled_on=timezone.localdate(), occupied_by_id=None, warehouse="",
    )


@transaction.atomic
def audit(user, record_id, approved, note):
    if user.role not in AUDIT_ROLES:
        raise PermissionDenied("仅仓库审核员可审核")
    scope = StockRecord.objects.filter(asset__in=assets_for(user).values("id"), import_rolled_back=False)
    initial = scope.filter(pk=record_id).first()
    if not initial:
        raise NotFound()
    ticket = None
    if initial.ticket_id:
        ticket = Ticket.objects.select_for_update().get(pk=initial.ticket_id)
    record = scope.select_for_update().get(pk=record_id)
    if record.status != StockRecord.Status.PENDING:
        if record.status == (StockRecord.Status.APPROVED if approved else StockRecord.Status.REJECTED):
            return record
        raise InvalidTransition("出入库记录已审核")
    if not approved and not note:
        raise ValidationError("请填写驳回原因")
    asset = asset_lock(record.asset)
    if ticket and record.store_id != ticket.store_id:
        raise InvalidTransition("关联工单门店不一致")
    if not approved:
        state = dict(record.asset_snapshot)
        status = state.pop("status")
        move(asset, status, user, "audit_rejected", record.pk, note, **state)
        if record.repair_id:
            repair_record = Repair.objects.select_for_update().get(pk=record.repair_id)
            if record.kind == StockRecord.Kind.REPAIR_OUT:
                repair_record.voided = True
                repair_record.save(update_fields=["voided"])
            if record.kind == StockRecord.Kind.REPAIR_IN:
                Repair.objects.filter(pk=repair_record.pk).update(**record.repair_snapshot)
        if ticket:
            activity(ticket, user, "stock_rejected", note)
            for recipient in sla.recipients(ticket):
                sla.notify(recipient, ticket, f"stock_rejected:{record.pk}", "出入库驳回，请补正")
    elif ticket:
        activity(ticket, user, "stock_approved", asset.sn or asset.code)
    record.status = StockRecord.Status.APPROVED if approved else StockRecord.Status.REJECTED
    record.auditor, record.audit_note, record.audited_at = user, note, timezone.now()
    record.save(update_fields=["status", "auditor", "audit_note", "audited_at"])
    return record


@transaction.atomic
def manual_move(user, code, status, note, warehouse=None):
    if user.role not in STOCK_ROLES:
        raise PermissionDenied()
    asset = asset_lock(asset_for(user, code))
    if status not in MANUAL_MOVES.get(asset.status, set()) or asset.occupied_by_id or pending(asset):
        raise InvalidTransition("设备状态不能变更或存在待审核记录")
    if status == Status.IN_STORE and not asset.store_id:
        raise ValidationError("在店设备须有关联门店")
    changes = {"warehouse": warehouse} if warehouse is not None else {}
    kind = StockRecord.Kind.TRANSFER if status == Status.IN_STORE else StockRecord.Kind.IN
    return stock(asset, kind, status, user, store=asset.store, condition=note, **changes)


@transaction.atomic
def repair(user, code, values):
    if user.role not in STOCK_ROLES:
        raise PermissionDenied()
    asset = asset_lock(asset_for(user, code))
    note = values.get("note", "")
    if values["action"] == "start":
        if asset.status != Status.TO_REPAIR:
            raise InvalidTransition("设备当前不在待维修状态")
        record = Repair.objects.create(asset=asset, vendor=values.get("vendor"), operator=user, note=note)
        stock(asset, StockRecord.Kind.REPAIR_OUT, Status.REPAIRING, user, condition=note, repair=record)
    else:
        record = Repair.objects.filter(asset=asset, returned_at__isnull=True, voided=False).order_by("-pk").first()
        if not record or asset.status != Status.REPAIRING:
            raise InvalidTransition("设备当前不在维修中")
        if not values.get("result"):
            raise ValidationError("请选择维修结果")
        status = Status.IN_STOCK if values["result"] == "fixed" else Status.SCRAPPED
        stock(
            asset, StockRecord.Kind.REPAIR_IN, status, user, condition=note, repair=record,
            repair_snapshot={"returned_at": None, "result": record.result, "cost": None, "note": record.note},
        )
        record.returned_at, record.result, record.cost = timezone.now(), values["result"], values.get("cost")
        record.note = "\n".join(filter(None, [record.note, note]))
        record.save(update_fields=["returned_at", "result", "cost", "note"])
    return record


@transaction.atomic
def attach(user, number, upload, kind="", private=False):
    ticket = lock_ticket(user, number)
    if ticket.status in CLOSED or user.role == User.Role.WAREHOUSE or (user.role == User.Role.STORE and (private or kind)):
        raise PermissionDenied("当前不能添加附件")
    if kind and kind not in PHOTO_KINDS:
        raise ValidationError("未知的完工照片类型")
    if upload.size > 12 * 1024 * 1024:
        raise ValidationError("单个附件不能超过 12 MB")
    data = upload.read()
    if not data:
        raise ValidationError("附件不能为空")
    if kind and not (
        data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")
        or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")
    ):
        raise ValidationError("完工照片须为 PNG、JPEG 或 WebP")
    file = Attachment.objects.create(
        ticket=ticket, uploaded_by=user, name=upload.name[:160], content_type=upload.content_type[:100],
        data=data, kind=kind, private=private,
    )
    activity(ticket, user, "attachment", file.name, private=private)
    return file
