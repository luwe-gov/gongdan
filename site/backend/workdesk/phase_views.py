from collections import Counter
from datetime import timedelta
from io import BytesIO

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import FileResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.views import APIView

from . import assets, imports, mail
from .models import (
    Asset, Attachment, DeviceModel, ImportBatch, MailSnapshot, OpenCloseRecord, Repair, RepairVendor,
    StockRecord, Store, Ticket, User,
)
from .responses import response
from .selectors import ASSIGNMENT_ROLES, tickets_for, visible_to
from .serializers import AssetSerializer, DeviceModelSerializer, StockSerializer
from .services import get_ticket, urge
from .views import TicketPagination, detail


def require(user, roles):
    if user.role not in roles:
        raise PermissionDenied()


def validate(spec, data):
    serializer = type("Input", (serializers.Serializer,), spec)(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def lookup(query, **params):
    found = query.filter(**params).first()
    if found is None:
        raise NotFound()
    return found


def page(request, query, serialize):
    pagination = TicketPagination()
    records = pagination.paginate_queryset(query, request)
    return response({"results": serialize(records), "total": pagination.page.paginator.count})


def asset_data(asset, user):
    return AssetSerializer(asset, context={"user": user}).data


def file_response(data, name, content_type="application/octet-stream"):
    result = FileResponse(BytesIO(bytes(data)), as_attachment=True, filename=name, content_type=content_type)
    result["Cache-Control"] = "private, no-store"
    return result


def upload_for(request):
    if "file" not in request.FILES:
        raise ValidationError("请选择文件")
    return request.FILES["file"]


def optional_text(length=200):
    return serializers.CharField(max_length=length, required=False, allow_blank=True)


class Notifications(APIView):
    def get(self, request):
        notices = request.user.notices
        unread = notices.filter(read_at__isnull=True).count()
        records = notices.values("id", "title", "created_at", "read_at", "ticket__number")[:100]
        return response({"unread": unread, "results": list(records)})

    def post(self, request):
        values = validate({"id": serializers.IntegerField(min_value=1, required=False)}, request.data)
        records = request.user.notices.filter(read_at__isnull=True)
        if "id" in values:
            records = records.filter(pk=values["id"])
        records.update(read_at=timezone.now())
        return response({})


class Urge(APIView):
    def post(self, request, number):
        return response(detail(urge(request.user, number), request.user))


class TicketFiles(APIView):
    def post(self, request, number):
        values = validate({
            "kind": optional_text(16),
            "private": serializers.BooleanField(default=False),
        }, request.data)
        file = assets.attach(request.user, number, upload_for(request), **values)
        return response({"id": file.pk, "name": file.name, "kind": file.kind}, status=201)

    def get(self, request, number, file_id):
        ticket = get_ticket(request.user, number)
        query = Attachment.objects.filter(ticket=ticket)
        if request.user.role == User.Role.STORE:
            query = query.filter(private=False)
        file = lookup(query, pk=file_id)
        return file_response(file.data, file.name)


class DeviceFlow(APIView):
    def post(self, request, number, operation):
        if operation == "checkout":
            values = validate({
                "key": serializers.CharField(max_length=120),
                "model": serializers.PrimaryKeyRelatedField(queryset=DeviceModel.objects.all(), required=False),
            }, request.data)
            assets.checkout(request.user, number, values)
        elif operation == "replace":
            values = validate({
                "old_key": serializers.CharField(max_length=120),
                "new_key": serializers.CharField(max_length=120),
            }, request.data)
            assets.replace(request.user, number, values)
        elif operation == "checkin":
            values = validate({
                "reason": serializers.ChoiceField(choices=["no_broken", "store_keep", "cannot_bring"], required=False),
                "note": optional_text(1000), "condition": optional_text(), "warehouse": optional_text(100),
            }, request.data)
            assets.checkin(request.user, number, values)
        else:
            raise NotFound()
        return response(detail(get_ticket(request.user, number), request.user))


class Assets(APIView):
    def get(self, request):
        query = assets.assets_for(request.user).order_by("code")
        if search := request.query_params.get("q", "").strip():
            query = query.filter(
                Q(code__icontains=search) | Q(legacy_code__icontains=search) | Q(sn__icontains=search)
                | Q(name__icontains=search) | Q(model__name__icontains=search) | Q(model__brand__icontains=search)
            )
        if group := request.query_params.get("status_group"):
            query = query.filter(status__in=assets.STATUS_GROUPS.get(group, ()))
        if state := request.query_params.get("status"):
            query = query.filter(status=state)
        if store := request.query_params.get("store"):
            if not store.isdecimal():
                raise ValidationError("门店筛选无效")
            query = query.filter(store_id=store)
        return page(request, query, lambda rows: AssetSerializer(rows, many=True, context={"user": request.user}).data)

    def post(self, request):
        require(request.user, assets.STOCK_ROLES)
        serializer = AssetSerializer(data=request.data, context={"user": request.user})
        serializer.is_valid(raise_exception=True)
        try:
            asset = assets.add_asset(request.user, serializer.validated_data, pending_stock=serializer.validated_data["status"] in assets.ASSIGNABLE)
        except IntegrityError as exc:
            raise ValidationError("设备编号或序列号已被使用") from exc
        return response(asset_data(asset, request.user), status=201)


class AssetDetail(APIView):
    def get(self, request, code):
        asset = assets.asset_for(request.user, code)
        events = asset.events.select_related("actor").order_by("-created_at", "-id")[:100]
        related = tickets_for(request.user).filter(
            Q(reported_asset=asset) | Q(replacement__old_asset=asset) | Q(replacement__new_asset=asset)
        ).values("number", "title")[:20]
        return response({
            **asset_data(asset, request.user),
            "events": [{
                "from": value.from_status, "to": value.to_status, "source": value.source,
                "note": value.note, "created_at": value.created_at, "actor": value.actor.display_name,
            } for value in events],
            "tickets": list(related),
        })


class AssetLookup(APIView):
    def get(self, request):
        key = request.query_params.get("sn") or request.query_params.get("code")
        if not key:
            raise ValidationError("请输入序列号")
        asset = assets.asset_for(request.user, key)
        return response({
            **asset_data(asset, request.user),
            "can_checkout": asset.status in {Asset.Status.IN_STOCK, Asset.Status.SPARE} and not asset.occupied_by_id and not assets.pending(asset),
        })


class AssetMove(APIView):
    def post(self, request, code):
        values = validate({
            "status": serializers.ChoiceField(choices=Asset.Status.choices),
            "note": optional_text(),
            "warehouse": optional_text(100),
        }, request.data)
        record = assets.manual_move(request.user, code, values["status"], values.get("note", ""), values.get("warehouse"))
        return response(StockSerializer(record).data, status=201)


class Models(APIView):
    def get(self, request):
        return response(DeviceModelSerializer(DeviceModel.objects.order_by("brand", "name"), many=True).data)

    def write(self, request, item=None):
        require(request.user, assets.STOCK_ROLES)
        serializer = DeviceModelSerializer(item, data=request.data, partial=bool(item))
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except IntegrityError as exc:
            raise ValidationError("设备型号已存在") from exc
        return response(serializer.data, status=200 if item else 201)

    def post(self, request):
        return self.write(request)

    def patch(self, request, item_id):
        return self.write(request, lookup(DeviceModel.objects.all(), pk=item_id))


def stock_scope(user):
    require(user, assets.STOCK_ROLES)
    return StockRecord.objects.filter(asset__in=assets.assets_for(user).values("id"), import_rolled_back=False)


class Stock(APIView):
    def get(self, request):
        query = stock_scope(request.user)
        counts = list(query.values("kind", "status").annotate(total=Count("id")).order_by("kind", "status"))
        inventory = Counter({
            item["status"]: item["total"]
            for item in assets.assets_for(request.user).order_by().values("status").annotate(total=Count("id", distinct=True))
        })
        for pending in query.filter(status=StockRecord.Status.PENDING).values("asset__status", "asset_snapshot"):
            previous = pending["asset_snapshot"].get("status")
            if previous and previous != pending["asset__status"]:
                inventory[pending["asset__status"]] -= 1
                inventory[previous] += 1
        if state := request.query_params.get("status"):
            query = query.filter(status=state)
        pagination = TicketPagination()
        records = pagination.paginate_queryset(
            query.select_related("asset", "ticket", "store", "operator", "auditor").order_by("-id"), request,
        )
        return response({
            "results": StockSerializer(records, many=True).data, "counts": counts,
            "approved_inventory": {key: count for key, count in inventory.items() if count > 0},
            "total": pagination.page.paginator.count,
        })


class AuditStock(APIView):
    def post(self, request, item_id):
        values = validate({"approved": serializers.BooleanField(), "note": optional_text(1000)}, request.data)
        record = assets.audit(request.user, item_id, values["approved"], values.get("note", ""))
        return response(StockSerializer(record).data)


class Repairs(APIView):
    def get(self, request):
        require(request.user, assets.STOCK_ROLES)
        query = Repair.objects.filter(asset__in=assets.assets_for(request.user).values("pk"), voided=False).order_by("-id")
        return page(request, query, lambda rows: list(rows.values(
            "id", "asset__code", "asset__name", "vendor__name", "started_at", "returned_at", "result", "cost", "note",
        )))

    def post(self, request, code):
        values = validate({
            "action": serializers.ChoiceField(choices=["start", "return"]),
            "vendor": serializers.PrimaryKeyRelatedField(queryset=RepairVendor.objects.all(), allow_null=True, required=False),
            "result": serializers.ChoiceField(choices=["fixed", "scrapped"], required=False),
            "note": optional_text(1000),
            "cost": serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False),
        }, request.data)
        repair = assets.repair(request.user, code, values)
        return response({"id": repair.pk, "result": repair.result}, status=201)


class Vendors(APIView):
    def get(self, request):
        require(request.user, assets.STOCK_ROLES)
        return response(list(RepairVendor.objects.order_by("name").values("id", "name", "address", "contact")))

    def post(self, request):
        require(request.user, assets.STOCK_ROLES)
        values = validate({
            "name": serializers.CharField(max_length=120), "address": optional_text(), "contact": optional_text(120),
        }, request.data)
        vendor, created = RepairVendor.objects.get_or_create(name=values.pop("name"), defaults=values)
        return response({"id": vendor.pk, "name": vendor.name}, status=201 if created else 200)


class OpenClose(APIView):
    def get(self, request):
        stores = visible_to(Store.objects.all(), request.user)
        query = OpenCloseRecord.objects.filter(store__in=stores.values("pk")).select_related("store", "ticket").order_by("-id")
        return page(request, query, lambda rows: [{
            "id": item.pk, "kind": item.get_kind_display(), "store": item.store.name,
            "ticket": item.ticket.number if item.ticket_id else None, "planned_on": item.planned_on,
            "actual_on": item.actual_on, "note": item.note,
        } for item in rows])

    def post(self, request):
        require(request.user, assets.STOCK_ROLES)
        values = validate({
            "kind": serializers.ChoiceField(choices=OpenCloseRecord._meta.get_field("kind").choices),
            "store": serializers.PrimaryKeyRelatedField(queryset=visible_to(Store.objects.all(), request.user)),
            "planned_on": serializers.DateField(required=False), "actual_on": serializers.DateField(required=False),
            "note": optional_text(1000),
        }, request.data)
        item = OpenCloseRecord.objects.create(**values)
        return response({"id": item.pk}, status=201)


def snapshot_data(snapshot):
    return {
        "id": snapshot.pk, "sender": snapshot.sender, "subject": snapshot.subject, "status": snapshot.status,
        "reason": snapshot.reason, "charset": snapshot.charset_info, "created_at": snapshot.created_at,
        "ticket": snapshot.ticket.number if snapshot.ticket_id else None,
    }


class MailPool(APIView):
    def get(self, request):
        require(request.user, ASSIGNMENT_ROLES)
        query = mail.snapshots_for(request.user)
        if (state := request.query_params.get("status", "pending")) != "all":
            query = query.filter(status=state)
        return page(request, query.select_related("ticket").order_by("-id"), lambda rows: [snapshot_data(item) for item in rows])

    def post(self, request):
        require(request.user, ASSIGNMENT_ROLES)
        snapshot, repeated = mail.ingest(request.user, upload_for(request).read(mail.MAX_MAIL + 1))
        if repeated:
            return response({"duplicate": True})
        return response(snapshot_data(snapshot), status=201)


class MailDetail(APIView):
    def get(self, request, item_id, download=False):
        require(request.user, ASSIGNMENT_ROLES)
        snapshot = lookup(mail.snapshots_for(request.user), pk=item_id)
        if download:
            return file_response(snapshot.raw, f"mail-{snapshot.pk}.eml")
        return response({**snapshot_data(snapshot), "body": snapshot.body, "note": snapshot.note})


class MailReview(APIView):
    def post(self, request, item_id, action):
        require(request.user, ASSIGNMENT_ROLES)
        if action == "discard":
            values = validate({"note": serializers.CharField(max_length=1000)}, request.data)
        elif action == "create":
            values = validate({
                "store": serializers.PrimaryKeyRelatedField(queryset=visible_to(Store.objects.all(), request.user)),
                "title": serializers.CharField(max_length=200),
                "category": serializers.ChoiceField(choices=Ticket.Category.choices),
                "priority": serializers.ChoiceField(choices=Ticket._meta.get_field("priority").choices),
            }, request.data)
        else:
            raise NotFound()
        return response(snapshot_data(mail.handle(request.user, item_id, values, discard=action == "discard")))


class BulkTemplate(APIView):
    def get(self, request):
        require(request.user, ASSIGNMENT_ROLES)
        data = imports.workbook_bytes(imports.BULK_COLUMNS, [])
        return file_response(data, "ticket-bulk.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


class BulkPreview(APIView):
    @transaction.atomic
    def post(self, request):
        require(request.user, ASSIGNMENT_ROLES)
        today = timezone.localdate()
        batch = ImportBatch.objects.create(kind="bulk", period="day", start_on=today, end_on=today, operator=request.user)
        imports.load(batch, upload_for(request))
        return response(imports.summarize(imports.validate(batch.pk)), status=201)


class BulkCommit(APIView):
    def post(self, request, item_id):
        require(request.user, ASSIGNMENT_ROLES)
        batch = lookup(ImportBatch.objects.filter(operator=request.user, kind="bulk"), pk=item_id)
        if batch.status == "validated" and batch.rows.filter(status="error").exists():
            raise ValidationError("请修正有误的行并重新预览")
        return response(imports.summarize(imports.commit(batch.pk)))


class HistoryBatches(APIView):
    def get(self, request):
        require(request.user, {User.Role.ADMIN})
        query = ImportBatch.objects.exclude(kind="bulk").order_by("-id")
        return page(request, query, lambda rows: list(rows.values("id", "kind", "period", "start_on", "end_on", "status", "filename")))

    def post(self, request):
        require(request.user, {User.Role.ADMIN})
        values = validate({
            "kind": serializers.ChoiceField(choices=["customer", "ticket", "asset", "stock", "repair"]),
            "period": serializers.ChoiceField(choices=["day", "month"]),
            "start_on": serializers.DateField(),
        }, request.data)
        values["start_on"], values["end_on"] = imports.period_dates(values["period"], values["start_on"])
        return response(imports.summarize(ImportBatch.objects.create(operator=request.user, **values)), status=201)


class HistoryAction(APIView):
    def get(self, request, item_id, action):
        require(request.user, {User.Role.ADMIN})
        if action != "report":
            raise NotFound()
        return response(imports.summarize(lookup(ImportBatch.objects.exclude(kind="bulk"), pk=item_id)))

    def post(self, request, item_id, action):
        require(request.user, {User.Role.ADMIN})
        batch = lookup(ImportBatch.objects.exclude(kind="bulk"), pk=item_id)
        if action == "files":
            batch = imports.load(batch, upload_for(request))
        elif action == "validate":
            batch = imports.validate(batch.pk)
        elif action == "commit":
            from kombu.exceptions import OperationalError
            from .tasks import commit_history

            if ImportBatch.objects.filter(pk=batch.pk, status="validated").update(status="queued"):
                try:
                    commit_history.delay(batch.pk)
                except OperationalError as exc:
                    ImportBatch.objects.filter(pk=batch.pk, status="queued").update(status="validated")
                    raise ValidationError("后台队列暂时不可用，请稍后重试") from exc
            batch.refresh_from_db()
            if batch.status not in {"queued", "done"}:
                raise ValidationError("请先校验批次")
        elif action == "rollback":
            batch = imports.rollback(batch.pk, request.user)
        else:
            raise NotFound()
        return response(imports.summarize(batch))


class Reports(APIView):
    def get(self, request):
        require(request.user, ASSIGNMENT_ROLES)
        day = timezone.localdate()
        dates = validate({
            "from": serializers.DateField(default=day - timedelta(days=29)),
            "to": serializers.DateField(default=day),
        }, request.query_params)
        start, end = dates["from"], dates["to"]
        if not 0 <= (end - start).days <= 366:
            raise ValidationError("时间范围最多 367 天")
        query = tickets_for(request.user).filter(created_at__date__range=(start, end)).order_by()
        groups = query.values("customer_group__name", "zone").annotate(
            created=Count("id", distinct=True), finished=Count("id", filter=Q(status="finished"), distinct=True),
            overdue=Count("id", filter=Q(sla_breached=True), distinct=True),
        ).order_by("customer_group__name", "zone")
        people = query.filter(assignee__isnull=False).values("assignee__first_name", "assignee__username").annotate(
            assigned=Count("id", distinct=True), accepted=Count("id", filter=Q(accepted_at__isnull=False), distinct=True),
            finished=Count("id", filter=Q(status="finished"), distinct=True),
        ).order_by("assignee__first_name", "assignee__username")
        if request.query_params.get("export") == "xlsx":
            data = imports.workbook_bytes(
                ["客户组", "区域", "创建", "完成", "超时"],
                [[row["customer_group__name"], row["zone"], row["created"], row["finished"], row["overdue"]] for row in groups],
            )
            return file_response(data, "ticket-report.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return response({"groups": list(groups), "agents": list(people)})


TICKET_COLUMNS = ("number", "status", "title", "store", "assignee", "sla", "created")
TICKET_FILTERS = ("status", "source", "priority", "q", "zone", "category", "store", "service", "assignee")


class ViewFilter(serializers.Serializer):
    name = serializers.CharField(max_length=40)
    values = serializers.DictField(child=serializers.CharField(max_length=200, allow_blank=True))

    def validate_values(self, values):
        if values.keys() - set(TICKET_FILTERS):
            raise serializers.ValidationError("包含不支持的筛选字段")
        return values


class TicketPreferences(APIView):
    def get(self, request):
        from .models import TicketPreference

        preference = TicketPreference.objects.filter(user=request.user).first()
        return response({
            "views": preference.views if preference else [],
            "columns": (preference.columns or TICKET_COLUMNS) if preference else TICKET_COLUMNS,
        })

    def put(self, request):
        from .models import TicketPreference

        values = validate({
            "views": ViewFilter(many=True, max_length=20),
            "columns": serializers.ListField(child=serializers.ChoiceField(choices=TICKET_COLUMNS), allow_empty=False),
        }, request.data)
        if "title" not in values["columns"] or len(values["columns"]) != len(set(values["columns"])):
            raise ValidationError("工单标题列必选且列名不可重复")
        names = [item["name"] for item in values["views"]]
        if len(names) != len(set(names)):
            raise ValidationError("视图名称不可重复")
        TicketPreference.objects.update_or_create(user=request.user, defaults=values)
        return response(values)
