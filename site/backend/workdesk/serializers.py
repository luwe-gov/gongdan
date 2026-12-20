from rest_framework import serializers

from django.db.models import Q
from django.utils import timezone

from . import sla
from .models import Activity, Asset, CustomerGroup, DeviceModel, ServiceItem, StockRecord, Store, Ticket, User
from .selectors import ASSIGNMENT_ROLES, PROCESSING_ROLES, visible_to
from .services import CLOSED, available_actions


class StoreSerializer(serializers.ModelSerializer):
    group_name = serializers.CharField(source="group.name")

    class Meta:
        model = Store
        fields = ["id", "number", "name", "group_name", "zone"]


class TicketSerializer(serializers.ModelSerializer):
    store = StoreSerializer()
    assignee_name = serializers.CharField(source="assignee.display_name", default=None)
    status_name = serializers.CharField(source="get_status_display")
    category_name = serializers.CharField(source="get_category_display")
    sla = serializers.SerializerMethodField()
    service_name = serializers.CharField(source="service.name", default=None)

    def get_sla(self, ticket):
        return sla.describe(ticket, timezone.now())

    class Meta:
        model = Ticket
        fields = [
            "number", "title", "status", "status_name", "category", "category_name", "priority",
            "store", "assignee_name", "created_at", "responded_at", "finished_at",
            "service_name", "source", "response_due_at", "due_at", "sla",
        ]


class ActivitySerializer(serializers.ModelSerializer):
    actor = serializers.CharField(source="actor.display_name")

    class Meta:
        model = Activity
        fields = ["id", "actor", "action", "body", "private", "created_at"]


class TicketDetailSerializer(TicketSerializer):
    activities = serializers.SerializerMethodField()
    available_actions = serializers.SerializerMethodField()
    can_reply = serializers.SerializerMethodField()
    device = serializers.SerializerMethodField()
    files = serializers.SerializerMethodField()
    cc_names = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()

    class Meta(TicketSerializer.Meta):
        fields = TicketSerializer.Meta.fields + [
            "description", "solution", "activities", "available_actions", "can_reply", "can_edit",
            "service", "category", "treatment", "tags", "extra", "scheduled_on", "expected_arrival_at",
            "departed_at", "arrived_at", "assigned_at", "accepted_at", "replacement_needed", "reported_asset",
            "external_reference", "legacy_no", "device", "files", "cc_names", "manual_due",
        ]

    def get_activities(self, ticket):
        activities = ticket.activities.select_related("actor")
        if self.context["user"].role == User.Role.STORE:
            activities = activities.filter(private=False)
        return ActivitySerializer(activities, many=True).data

    def get_available_actions(self, ticket):
        return available_actions(ticket, self.context["user"])

    def get_can_reply(self, ticket):
        return ticket.status not in CLOSED and self.context["user"].role != User.Role.WAREHOUSE

    def get_device(self, ticket):
        if not ticket.replacement_needed or self.context["user"].role == User.Role.STORE:
            return None
        from .assets import checkout_record, return_record
        outbound, inbound = checkout_record(ticket), return_record(ticket)
        replacement = getattr(ticket, "replacement", None)
        return {
            "checkout": outbound.pk if outbound else None,
            "checkout_status": outbound.status if outbound else None,
            "new": outbound.asset.sn or outbound.asset.code if outbound else None,
            "old": replacement.old_asset.sn if replacement else None,
            "checkin": inbound.pk if inbound else None,
            "checkin_status": inbound.status if inbound else None,
            "return_reason": replacement.return_reason if replacement else "",
            "can_change": ticket.status not in CLOSED and (
                self.context["user"].pk == ticket.assignee_id or self.context["user"].role in ASSIGNMENT_ROLES
            ),
        }

    def get_files(self, ticket):
        records = ticket.attachments.order_by("id")
        if self.context["user"].role == User.Role.STORE:
            records = records.filter(private=False)
        return list(records.values("id", "name", "kind", "private"))

    def get_cc_names(self, ticket):
        return [user.display_name for user in ticket.cc.all()]

    def get_can_edit(self, ticket):
        user = self.context["user"]
        if ticket.status in CLOSED:
            return ""
        if user.role in ASSIGNMENT_ROLES:
            return "all"
        return "visit" if user.role in PROCESSING_ROLES and ticket.assignee_id == user.pk else ""


class TicketFields(serializers.ModelSerializer):
    service = serializers.PrimaryKeyRelatedField(queryset=ServiceItem.objects.all(), required=False, allow_null=True)
    cc = serializers.PrimaryKeyRelatedField(queryset=User.objects.none(), many=True, required=False)
    tags = serializers.ListField(child=serializers.CharField(max_length=40), max_length=15, required=False)
    extra = serializers.DictField(child=serializers.CharField(max_length=200, allow_blank=True), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.context["user"]
        self.fields["cc"].child_relation.queryset = staff_for(user)

    def validate(self, values):
        if values.get("service") and not values.get("priority") and not self.instance:
            values["priority"] = values["service"].default_priority
        return values


TICKET_FIELDS = [
    "category", "priority", "service", "treatment", "scheduled_on", "expected_arrival_at",
    "departed_at", "arrived_at", "tags", "extra", "cc",
]


def staff_for(user):
    people = User.objects.filter(is_active=True, role__in=PROCESSING_ROLES)
    if user.role == User.Role.ADMIN:
        return people
    people = people.filter(skill_groups__in=user.skill_groups.all()).distinct()
    return people if user.zone == "ANY" else people.filter(Q(zone=user.zone) | Q(zone="ANY"))


class CreateSerializer(TicketFields):
    store = serializers.PrimaryKeyRelatedField(queryset=Store.objects.none())
    assignee = serializers.PrimaryKeyRelatedField(queryset=User.objects.none(), required=False)
    reported_asset = serializers.PrimaryKeyRelatedField(queryset=Asset.objects.none(), required=False, allow_null=True)
    description = serializers.CharField(required=False, allow_blank=True, max_length=20000)
    after = serializers.ChoiceField(choices=["submit", "pause", "finish"], required=False)
    solution = serializers.CharField(max_length=20000, required=False, allow_blank=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .assets import assets_for
        user = self.context["user"]
        self.fields["store"].queryset = visible_to(Store.objects.all(), user)
        self.fields["assignee"].queryset = staff_for(user)
        self.fields["reported_asset"].queryset = assets_for(user).filter(status=Asset.Status.IN_STORE)

    def validate(self, values):
        values = super().validate(values)
        user = self.context["user"]
        after = values.get("after", "submit")
        if (after != "submit" or values.get("assignee")) and user.role not in ASSIGNMENT_ROLES:
            raise serializers.ValidationError("无权在建单时执行此操作")
        if (asset := values.get("reported_asset")) and asset.store_id != values["store"].pk:
            raise serializers.ValidationError("被更换设备须属于所选门店")
        if values.get("replacement_needed") and not values.get("reported_asset"):
            raise serializers.ValidationError("设备更换须选择原设备")
        return values

    class Meta:
        model = Ticket
        fields = TICKET_FIELDS + [
            "title", "description", "store", "assignee", "replacement_needed", "reported_asset", "after", "solution",
        ]


class TicketEditSerializer(TicketFields):
    due_reason = serializers.CharField(max_length=200, required=False, allow_blank=True)

    class Meta:
        model = Ticket
        fields = TICKET_FIELDS + ["due_at", "due_reason"]


class TransitionSerializer(serializers.Serializer):
    assignee = serializers.IntegerField(min_value=1, required=False)
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    solution = serializers.CharField(max_length=20000, required=False, allow_blank=True)


class ReplySerializer(serializers.Serializer):
    body = serializers.CharField(max_length=20000)
    private = serializers.BooleanField(default=False)
    solution = serializers.BooleanField(default=False)


class DeviceModelSerializer(serializers.ModelSerializer):
    field_template = serializers.ListField(child=serializers.DictField(), required=False, max_length=30)

    class Meta:
        model = DeviceModel
        fields = ["id", "brand", "name", "category", "projects", "field_template"]

    def validate_field_template(self, fields):
        keys = set()
        for field in fields:
            key = field.get("key")
            if not isinstance(key, str) or not key.isidentifier() or key in keys or field.get("type") not in {"text", "number", "date", "boolean"}:
                raise serializers.ValidationError("型号字段需包含唯一 key 及 text / number / date / boolean 类型")
            keys.add(key)
        return fields


class AssetSerializer(serializers.ModelSerializer):
    status_name = serializers.CharField(source="get_status_display", read_only=True)
    store_name = serializers.CharField(source="store.name", default=None, read_only=True)
    model_name = serializers.CharField(source="model.name", read_only=True)
    group_name = serializers.CharField(source="customer_group.name", read_only=True)
    status_group = serializers.SerializerMethodField()
    occupied = serializers.SerializerMethodField()
    code = serializers.CharField(required=False, allow_blank=True, max_length=80)
    sn = serializers.CharField(required=False, allow_null=True, max_length=120)
    customer_group = serializers.PrimaryKeyRelatedField(queryset=CustomerGroup.objects.none(), required=False)

    class Meta:
        model = Asset
        fields = [
            "id", "code", "legacy_code", "name", "model", "model_name", "sn", "status", "status_name", "status_group",
            "store", "store_name", "customer_group", "group_name", "zone", "warehouse", "custodian",
            "enabled_on", "warranty_until", "special_reason", "attributes", "occupied",
        ]
        read_only_fields = ["legacy_code"]
        extra_kwargs = {"zone": {"required": False}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.context.get("user")
        if user:
            stores = visible_to(Store.objects.all(), user)
            self.fields["store"].queryset = stores
            self.fields["customer_group"].queryset = CustomerGroup.objects.filter(pk__in=stores.values("group_id"))

    def get_occupied(self, asset):
        return asset.occupied_by.number if asset.occupied_by_id else None

    def get_status_group(self, asset):
        from .assets import STATUS_GROUPS
        return next(group for group, statuses in STATUS_GROUPS.items() if asset.status in statuses)


class StockSerializer(serializers.ModelSerializer):
    number = serializers.SerializerMethodField()
    asset_code = serializers.CharField(source="asset.code")
    serial_number = serializers.CharField(source="asset.sn")
    ticket_number = serializers.CharField(source="ticket.number", default=None)
    store_name = serializers.CharField(source="store.name", default=None)
    operator_name = serializers.CharField(source="operator.display_name")
    auditor_name = serializers.CharField(source="auditor.display_name", default=None)
    kind_name = serializers.CharField(source="get_kind_display")
    status_name = serializers.CharField(source="get_status_display")

    class Meta:
        model = StockRecord
        fields = [
            "id", "number", "asset_code", "serial_number", "ticket_number", "store_name", "operator_name",
            "auditor_name", "kind", "kind_name", "status", "status_name", "condition", "audit_note",
            "created_at", "audited_at",
        ]

    def get_number(self, record):
        return f"ST-{record.pk:06d}"
