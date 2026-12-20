from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import User
from .phase_views import validate
from .responses import response


def reset_mail(email):
    if not settings.PASSWORD_RESET_BASE_URL.startswith("https://") or not settings.EMAIL_HOST:
        return
    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if not user or not user.has_usable_password():
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    url = f"{settings.PASSWORD_RESET_BASE_URL.rstrip('/')}/reset-password?uid={uid}&token={token}"
    send_mail("IT 服务台密码重置", f"请打开以下链接重置密码：\n{url}", settings.DEFAULT_FROM_EMAIL, [user.email])


def set_password(user, password):
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        raise ValidationError({"password": exc.messages}) from exc
    user.set_password(password)
    user.save(update_fields=["password"])


class PasswordReset(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        values = validate({"email": serializers.EmailField()}, request.data)
        if settings.PASSWORD_RESET_BASE_URL and settings.EMAIL_HOST:
            from .tasks import send_reset_mail
            send_reset_mail.delay(values["email"])
        return response({}, message="如邮箱对应的账号可用且已配置邮件服务，系统将发送重置链接。")


class PasswordConfirm(PasswordReset):
    @transaction.atomic
    def post(self, request):
        values = validate({
            "uid": serializers.CharField(max_length=60), "token": serializers.CharField(max_length=120),
            "password": serializers.CharField(min_length=12, max_length=128, trim_whitespace=False),
        }, request.data)
        try:
            uid = int(urlsafe_base64_decode(values["uid"]))
        except (UnicodeError, ValueError, OverflowError):
            uid = None
        if uid is not None and not 0 < uid < 2**63:
            uid = None
        user = User.objects.select_for_update().filter(pk=uid, is_active=True).first()
        if user is None or not default_token_generator.check_token(user, values["token"]):
            raise ValidationError("重置链接已失效")
        set_password(user, values["password"])
        return response({})


class ChangePassword(APIView):
    @transaction.atomic
    def post(self, request):
        values = validate({
            "current": serializers.CharField(max_length=128, trim_whitespace=False),
            "password": serializers.CharField(min_length=12, max_length=128, trim_whitespace=False),
        }, request.data)
        user = User.objects.select_for_update().get(pk=request.user.pk)
        if not user.check_password(values["current"]):
            raise ValidationError("当前密码错误")
        if values["current"] == values["password"]:
            raise ValidationError("请输入不同的新密码")
        set_password(user, values["password"])
        return response({})
