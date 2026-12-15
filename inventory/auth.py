from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

def admin_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_superuser or request.user.groups.filter(name='Администратор').exists()): raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper

def operator_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_superuser or request.user.groups.filter(name__in=['Администратор', 'Оператор']).exists()): raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper
