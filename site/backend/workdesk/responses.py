from uuid import uuid4

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


def response(data, status=200, message=""):
    return Response(
        {"code": 0 if status < 400 else status, "message": message, "data": data, "traceId": uuid4().hex},
        status=status,
    )


def exception_handler(exc, context):
    result = drf_exception_handler(exc, context)
    if result is None:
        return None
    data = result.data
    message = (data.get("message") or data.get("detail")) if isinstance(data, dict) else None
    if not message and isinstance(data, dict):
        message = next((str(value[0]) for value in data.values() if isinstance(value, list) and value), None)
    result.data = {
        "code": result.status_code,
        "message": str(message or "请求未能完成"),
        "data": data,
        "traceId": uuid4().hex,
    }
    return result
