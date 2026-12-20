from django.contrib.auth.models import AbstractUser
from django.db import models


class Zone(models.TextChoices):
    A = "A", "A 区"
    B = "B", "B 区"
    ANY = "ANY", "通用"


class SkillGroup(models.Model):
    name = models.CharField(max_length=100, unique=True)


class CustomerGroup(models.Model):
    name = models.CharField(max_length=100, unique=True)
    skill_groups = models.ManyToManyField(SkillGroup, related_name="customer_groups")
    project = models.CharField(max_length=16, default="OTHER")
    email_domains = models.JSONField(default=list, blank=True)


class Store(models.Model):
    number = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=100)
    group = models.ForeignKey(CustomerGroup, on_delete=models.PROTECT)
    zone = models.CharField(max_length=3, choices=Zone.choices)
    contact_email = models.EmailField(unique=True, null=True, blank=True)
    aliases = models.JSONField(default=list, blank=True)
    import_rolled_back = models.BooleanField(default=False)


class User(AbstractUser):
    class Role(models.TextChoices):
        STORE = "store", "门店"
        DESK = "desk", "服务台"
        COORDINATOR = "coordinator", "协调"
        SECOND_LINE = "second_line", "二线"
        ENGINEER = "engineer", "工程师"
        WAREHOUSE = "warehouse", "仓库"
        ADMIN = "admin", "管理员"

    email = models.EmailField(unique=True, null=True, blank=True)
    phone = models.CharField(max_length=32, unique=True, null=True, blank=True)
    external_id = models.CharField(max_length=40, unique=True, null=True, blank=True)
    role = models.CharField(max_length=16, choices=Role.choices)
    zone = models.CharField(max_length=3, choices=Zone.choices, default=Zone.ANY)
    store = models.OneToOneField(Store, on_delete=models.PROTECT, null=True, blank=True)
    skill_groups = models.ManyToManyField(SkillGroup, related_name="members")

    @property
    def display_name(self):
        return self.get_full_name() or self.username


class Ticket(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "新建"
        ASSIGNED = "assigned", "已分配"
        ACTIVE = "active", "进行中"
        PAUSED = "paused", "暂停"
        FINISHED = "finished", "已完毕"
        CANCELLED = "cancelled", "已撤销"
        CONFIRM = "confirm", "待确认"

    class Category(models.TextChoices):
        HARDWARE = "hardware", "硬件故障"
        SOFTWARE = "software", "软件故障"
        NETWORK = "network", "网络故障"
        BUSINESS = "business", "业务问题"

    number = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW)
    category = models.CharField(max_length=12, choices=Category.choices)
    priority = models.CharField(max_length=2, choices=[(f"P{i}", f"P{i}") for i in range(1, 6)], default="P3")
    store = models.ForeignKey(Store, on_delete=models.PROTECT)
    customer_group = models.ForeignKey(CustomerGroup, on_delete=models.PROTECT)
    zone = models.CharField(max_length=3, choices=Zone.choices)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="reported_tickets")
    assignee = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="assigned_tickets")
    solution = models.TextField(blank=True)
    source = models.CharField(max_length=12, default="web")
    external_reference = models.CharField(max_length=80, unique=True, null=True, blank=True)
    legacy_no = models.CharField(max_length=80, unique=True, null=True, blank=True)
    import_rolled_back = models.BooleanField(default=False)
    service = models.ForeignKey("ServiceItem", on_delete=models.PROTECT, null=True, blank=True)
    treatment = models.CharField(max_length=40, blank=True)
    tags = models.JSONField(default=list, blank=True)
    extra = models.JSONField(default=dict, blank=True)
    cc = models.ManyToManyField(User, related_name="copied_tickets", blank=True)
    scheduled_on = models.DateField(null=True, blank=True)
    expected_arrival_at = models.DateTimeField(null=True, blank=True)
    departed_at = models.DateTimeField(null=True, blank=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    wait_since = models.DateTimeField(null=True, blank=True)
    replacement_needed = models.BooleanField(default=False)
    reported_asset = models.ForeignKey("Asset", on_delete=models.PROTECT, null=True, blank=True, related_name="reported_tickets")
    sla_rule = models.ForeignKey("SlaRule", on_delete=models.SET_NULL, null=True, blank=True)
    sla_calendar = models.JSONField(default=dict, blank=True)
    sla_response_seconds = models.PositiveIntegerField(null=True, blank=True)
    sla_resolution_seconds = models.PositiveIntegerField(null=True, blank=True)
    response_due_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    manual_due = models.BooleanField(default=False)
    sla_breached = models.BooleanField(null=True, blank=True)
    sla_imported = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["customer_group", "zone", "status"])]


class DailySequence(models.Model):
    date = models.DateField(primary_key=True)
    last_number = models.PositiveIntegerField(default=0)


class CreateRequest(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    key = models.UUIDField()
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="unique_ticket_request")]


class Activity(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="activities")
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    action = models.CharField(max_length=20)
    body = models.TextField(blank=True)
    private = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class ServiceItem(models.Model):
    code = models.SlugField(max_length=48, unique=True)
    name = models.CharField(max_length=100)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    default_priority = models.CharField(max_length=2, default="P3")
    open_close_kind = models.CharField(max_length=12, blank=True)
    requires_visit = models.BooleanField(default=False)


class SlaCalendar(models.Model):
    name = models.CharField(max_length=100, unique=True)
    timezone = models.CharField(max_length=40, default="Asia/Shanghai")
    weekly = models.JSONField(default=dict)
    exceptions = models.JSONField(default=dict, blank=True)


class SlaPackage(models.Model):
    scope = models.CharField(max_length=12, choices=[("group", "客户组"), ("project", "项目"), ("default", "默认")])
    scope_key = models.CharField(max_length=40, blank=True)
    calendar = models.ForeignKey(SlaCalendar, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope", "scope_key"], name="unique_sla_package")]


class SlaRule(models.Model):
    package = models.ForeignKey(SlaPackage, on_delete=models.CASCADE)
    service = models.ForeignKey(ServiceItem, on_delete=models.PROTECT, null=True, blank=True)
    priority = models.CharField(max_length=2)
    response_minutes = models.PositiveIntegerField()
    resolution_minutes = models.PositiveIntegerField()


class SlaPause(models.Model):
    ticket = models.ForeignKey(Ticket, related_name="pauses", on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)


class Notice(models.Model):
    recipient = models.ForeignKey(User, related_name="notices", on_delete=models.CASCADE)
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, null=True, blank=True)
    key = models.CharField(max_length=100)
    title = models.CharField(max_length=180)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["recipient", "key"], name="unique_notice")]
        ordering = ["-created_at", "-id"]


class MailSnapshot(models.Model):
    message_id = models.CharField(max_length=254, unique=True)
    sender = models.EmailField(blank=True)
    subject = models.CharField(max_length=240, blank=True)
    body = models.TextField(blank=True)
    raw = models.BinaryField()
    charset_info = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=200, blank=True)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=16, default="pending")
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, null=True, blank=True)
    handled_by = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class DeviceModel(models.Model):
    brand = models.CharField(max_length=80, blank=True)
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=80, blank=True)
    projects = models.JSONField(default=list, blank=True)
    field_template = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["brand", "name"], name="unique_device_model")]


class Asset(models.Model):
    class Status(models.TextChoices):
        IN_STOCK = "in_stock", "在库"
        CLOSED = "closed", "闭店"
        SPARE = "spare", "备件"
        PENDING_ARRIVAL = "pending_arrival", "待到店"
        IN_STORE = "in_store", "在店"
        REPAIRING = "repairing", "维修中"
        TO_REPAIR = "to_repair", "待维修"
        SCRAPPED = "scrapped", "报废"
        SPECIAL = "special", "特殊"
        SEALED = "sealed", "封存"

    code = models.CharField(max_length=80, unique=True)
    legacy_code = models.CharField(max_length=80, unique=True, null=True, blank=True)
    name = models.CharField(max_length=120)
    model = models.ForeignKey(DeviceModel, on_delete=models.PROTECT)
    sn = models.CharField(max_length=120, unique=True, null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, null=True, blank=True)
    customer_group = models.ForeignKey(CustomerGroup, on_delete=models.PROTECT)
    zone = models.CharField(max_length=3, choices=Zone.choices)
    warehouse = models.CharField(max_length=100, blank=True)
    custodian = models.CharField(max_length=100, blank=True)
    enabled_on = models.DateField(null=True, blank=True)
    warranty_until = models.DateField(null=True, blank=True)
    special_reason = models.CharField(max_length=200, blank=True)
    attributes = models.JSONField(default=dict, blank=True)
    occupied_by = models.ForeignKey(Ticket, on_delete=models.PROTECT, null=True, blank=True)
    import_rolled_back = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["customer_group", "zone", "status"])]


class AssetEvent(models.Model):
    asset = models.ForeignKey(Asset, related_name="events", on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    source = models.CharField(max_length=24)
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class StockRecord(models.Model):
    class Kind(models.TextChoices):
        OUT = "out", "领取出库"
        IN = "in", "入库"
        REPAIR_OUT = "repair_out", "维修借出"
        REPAIR_IN = "repair_in", "维修返回"
        TRANSFER = "transfer", "调拨"

    class Status(models.TextChoices):
        PENDING = "pending", "未审核"
        APPROVED = "approved", "已审核"
        REJECTED = "rejected", "已驳回"

    kind = models.CharField(max_length=12, choices=Kind.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    ticket = models.ForeignKey(Ticket, related_name="stock_records", on_delete=models.PROTECT, null=True, blank=True)
    repair = models.ForeignKey("Repair", on_delete=models.PROTECT, null=True, blank=True)
    repair_snapshot = models.JSONField(default=dict, blank=True)
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, null=True, blank=True)
    asset_snapshot = models.JSONField(default=dict)
    legacy_key = models.CharField(max_length=80, unique=True, null=True, blank=True)
    import_rolled_back = models.BooleanField(default=False)
    condition = models.CharField(max_length=200, blank=True)
    operator = models.ForeignKey(User, on_delete=models.PROTECT, related_name="stock_operations")
    auditor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="stock_audits", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    audited_at = models.DateTimeField(null=True, blank=True)
    audit_note = models.TextField(blank=True)


class Attachment(models.Model):
    ticket = models.ForeignKey(Ticket, related_name="attachments", on_delete=models.PROTECT)
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT)
    name = models.CharField(max_length=160)
    content_type = models.CharField(max_length=100)
    data = models.BinaryField()
    kind = models.CharField(max_length=16, blank=True)
    private = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class Replacement(models.Model):
    ticket = models.OneToOneField(Ticket, related_name="replacement", on_delete=models.PROTECT)
    old_asset = models.ForeignKey(Asset, related_name="removed_replacements", on_delete=models.PROTECT)
    new_asset = models.ForeignKey(Asset, related_name="installed_replacements", on_delete=models.PROTECT)
    return_reason = models.CharField(max_length=20, blank=True)
    return_note = models.TextField(blank=True)


class RepairVendor(models.Model):
    name = models.CharField(max_length=120, unique=True)
    address = models.CharField(max_length=200, blank=True)
    contact = models.CharField(max_length=120, blank=True)
    models = models.ManyToManyField(DeviceModel, blank=True)


class Repair(models.Model):
    asset = models.ForeignKey(Asset, related_name="repairs", on_delete=models.PROTECT)
    vendor = models.ForeignKey(RepairVendor, on_delete=models.PROTECT, null=True, blank=True)
    operator = models.ForeignKey(User, on_delete=models.PROTECT)
    started_at = models.DateTimeField(auto_now_add=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    voided = models.BooleanField(default=False)
    legacy_key = models.CharField(max_length=80, unique=True, null=True, blank=True)
    result = models.CharField(max_length=20, blank=True)
    note = models.TextField(blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)


class OpenCloseRecord(models.Model):
    kind = models.CharField(max_length=12, choices=[("open", "开店"), ("close", "闭店"), ("renovate_out", "整改撤机"), ("renovate_in", "整改安装")])
    store = models.ForeignKey(Store, on_delete=models.PROTECT)
    ticket = models.OneToOneField(Ticket, on_delete=models.PROTECT, null=True, blank=True)
    planned_on = models.DateField(null=True, blank=True)
    actual_on = models.DateField(null=True, blank=True)
    note = models.TextField(blank=True)


class ImportBatch(models.Model):
    kind = models.CharField(max_length=10)
    period = models.CharField(max_length=8)
    start_on = models.DateField()
    end_on = models.DateField()
    filename = models.CharField(max_length=160, blank=True)
    status = models.CharField(max_length=16, default="created")
    operator = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    changed_at = models.DateTimeField(auto_now=True)


class ImportRow(models.Model):
    batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, related_name="rows")
    row_no = models.PositiveIntegerField()
    legacy_key = models.CharField(max_length=80, blank=True)
    data = models.JSONField()
    status = models.CharField(max_length=16, default="pending")
    message = models.TextField(blank=True)
    target_id = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["row_no"]


class TicketPreference(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="ticket_preferences")
    views = models.JSONField(default=list, blank=True)
    columns = models.JSONField(default=list, blank=True)
