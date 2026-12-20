from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.views import APIView

from .models import CustomerGroup, ServiceItem, SkillGroup, SlaCalendar, SlaPackage, SlaRule, Store, Ticket, User
from .phase_views import lookup, page, require
from .responses import response
from .selectors import ASSIGNMENT_ROLES, visible_to
from .serializers import StoreSerializer

CONFIGS = {
    "users": (User, ["username", "first_name", "email", "phone", "external_id", "role", "zone", "store", "skill_groups", "is_active"]),
    "skill-groups": (SkillGroup, ["name"]),
    "customer-groups": (CustomerGroup, ["name", "project", "email_domains", "skill_groups"]),
    "stores": (Store, ["number", "name", "group", "zone", "contact_email", "aliases"]),
    "services": (ServiceItem, ["code", "name", "parent", "default_priority", "open_close_kind", "requires_visit"]),
    "calendars": (SlaCalendar, ["name", "timezone", "weekly", "exceptions"]),
    "packages": (SlaPackage, ["scope", "scope_key", "calendar"]),
    "sla-rules": (SlaRule, ["package", "service", "priority", "response_minutes", "resolution_minutes"]),
}


def validation_errors(exc):
    return ValidationError(exc.messages)


class ConfigSerializer(serializers.ModelSerializer):
    def validate(self, values):
        model = self.Meta.model
        if model is User:
            role = values.get("role", getattr(self.instance, "role", None))
            store = values.get("store", getattr(self.instance, "store", None))
            if role == User.Role.STORE and store is None:
                raise serializers.ValidationError("门店账号须绑定门店")
            if not self.instance and not any(values.get(field) for field in ("email", "phone", "external_id")):
                raise serializers.ValidationError("请输入邮箱、手机号或 External ID")
            if password := values.get("password"):
                try:
                    validate_password(password, self.instance)
                except DjangoValidationError as exc:
                    raise validation_errors(exc) from exc
            if self.instance and self.instance.pk == self.context["user"].pk and (
                values.get("is_active") is False or role != User.Role.ADMIN
            ):
                raise serializers.ValidationError("无法禁用或移除当前管理员身份")
        if model is SlaCalendar:
            try:
                ZoneInfo(values.get("timezone", getattr(self.instance, "timezone", "Asia/Shanghai")))
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise serializers.ValidationError("无效时区") from exc
            weekly = values.get("weekly", getattr(self.instance, "weekly", {}))
            exceptions = values.get("exceptions", getattr(self.instance, "exceptions", {}))
            if not isinstance(weekly, dict) or not any(weekly.values()) or not isinstance(exceptions, dict):
                raise serializers.ValidationError("每周至少需要一个服务时段")
            if set(weekly) - {str(day) for day in range(7)}:
                raise serializers.ValidationError("每周时段以 0–6 标识星期一至星期日")
            for windows in [*weekly.values(), *exceptions.values()]:
                last_end = 0
                if not isinstance(windows, list):
                    raise serializers.ValidationError("服务时段须为分钟范围数组")
                for pair in windows:
                    if (
                        not isinstance(pair, list) or len(pair) != 2 or any(type(item) is not int for item in pair)
                        or not last_end <= pair[0] < pair[1] <= 1440
                    ):
                        raise serializers.ValidationError("服务时段须依序排列且不得重叠")
                    last_end = pair[1]
        if model is SlaRule:
            package = values.get("package", getattr(self.instance, "package", None))
            service = values.get("service", getattr(self.instance, "service", None))
            priority = values.get("priority", getattr(self.instance, "priority", None))
            if priority not in {"P1", "P2", "P3", "P4", "P5"}:
                raise serializers.ValidationError("优先级须为 P1 至 P5")
            if SlaRule.objects.filter(package=package, service=service, priority=priority).exclude(pk=getattr(self.instance, "pk", None)).exists():
                raise serializers.ValidationError("此规则已存在")
        if model is ServiceItem and self.instance and "parent" in values:
            ancestor = values["parent"]
            visited = {self.instance.pk}
            while ancestor is not None:
                if ancestor.pk in visited:
                    raise serializers.ValidationError("服务目录不能循环引用")
                visited.add(ancestor.pk)
                ancestor = ancestor.parent
        return values

    def create(self, values):
        password = values.pop("password", None)
        item = super().create(values)
        if isinstance(item, User):
            item.set_password(password)
            item.save(update_fields=["password"])
        return item

    def update(self, instance, values):
        password = values.pop("password", None)
        item = super().update(instance, values)
        if password:
            item.set_password(password)
            item.save(update_fields=["password"])
        return item


def config(resource, *, writing=False):
    try:
        model, fields = CONFIGS[resource]
    except KeyError as exc:
        raise NotFound() from exc
    attrs = {"Meta": type("Meta", (), {"model": model, "fields": ["id", *fields]})}
    if model is User:
        attrs["Meta"].fields.append("password")
        attrs["password"] = serializers.CharField(
            write_only=True, min_length=12, max_length=128, required=writing, trim_whitespace=False,
        )
    return model, type("ResourceSerializer", (ConfigSerializer,), attrs)


class Config(APIView):
    def get(self, request, resource):
        require(request.user, {User.Role.ADMIN})
        model, serializer = config(resource)
        return page(request, model.objects.order_by("pk"), lambda rows: serializer(rows, many=True).data)

    @transaction.atomic
    def post(self, request, resource):
        require(request.user, {User.Role.ADMIN})
        _, serializer = config(resource, writing=True)
        item = serializer(data=request.data, context={"user": request.user})
        return self.save(item, 201)

    @transaction.atomic
    def patch(self, request, resource, item_id):
        require(request.user, {User.Role.ADMIN})
        model, serializer = config(resource)
        item = serializer(lookup(model.objects.all(), pk=item_id), data=request.data, partial=True, context={"user": request.user})
        return self.save(item, 200)

    def save(self, serializer, status):
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except IntegrityError as exc:
            raise ValidationError("配置与既有记录冲突") from exc
        return response(serializer.data, status=status)


class Customers(APIView):
    def get(self, request):
        require(request.user, ASSIGNMENT_ROLES)
        query = visible_to(Store.objects.select_related("group").order_by("group__name", "number"), request.user)
        return response(StoreSerializer(query, many=True).data)
