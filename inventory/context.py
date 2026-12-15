def nav_context(request):
    return {'is_admin_role': request.user.is_authenticated and (request.user.is_superuser or request.user.groups.filter(name='Администратор').exists()), 'is_operator_role': request.user.is_authenticated and (request.user.is_superuser or request.user.groups.filter(name__in=['Администратор', 'Оператор']).exists())}
