import logging
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import render

logger = logging.getLogger(__name__)

class FriendlyErrorsMiddleware:
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request): return self.get_response(request)
    def process_exception(self, request, exception):
        if isinstance(exception, (PermissionDenied, Http404, SuspiciousOperation)):
            return None
        if isinstance(exception, ValidationError):
            return render(request, 'error.html', {'message': '; '.join(exception.messages)}, status=400)
        if isinstance(exception, IntegrityError):
            return render(request, 'error.html', {'message': 'Операция не выполнена: данные конфликтуют с существующими записями.'}, status=400)
        logger.exception('Ошибка при обработке запроса', exc_info=exception)
        return render(request, 'error.html', {'message': 'Произошла внутренняя ошибка. Данные не сохранены. Повторите действие позже.'}, status=500)
