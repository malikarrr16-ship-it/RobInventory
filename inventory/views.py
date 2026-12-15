import mimetypes
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User, Group
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import IntegrityError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum, Count, F, Case, When, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.http import FileResponse, Http404, JsonResponse
from django.views.decorators.http import require_POST
from .auth import admin_required, operator_required
from .forms import CategoryForm, LocationForm, EquipmentForm, UnitForm, UserForm
from .models import Category, Location, EquipmentType, EquipmentUnit, StockBalance, Condition, AuditLog
from operations.models import IssueItem, Malfunction, StockMovement
from operations.services import create_unit, log


@login_required
def dashboard(request):
    conditions = {x: (StockBalance.objects.filter(equipment__active=True, condition=x).aggregate(n=Sum('quantity'))['n'] or 0) + EquipmentUnit.objects.filter(equipment__active=True, condition=x).count() for x in Condition.values}
    issued = IssueItem.objects.filter(equipment__active=True, returned_quantity__lt=F('quantity')).aggregate(n=Sum('quantity'), r=Sum('returned_quantity'))
    bulk_issued = IssueItem.objects.filter(equipment__active=True, unit__isnull=True, returned_quantity__lt=F('quantity')).aggregate(n=Sum('quantity'), r=Sum('returned_quantity'))
    conditions[Condition.GOOD] += (bulk_issued['n'] or 0) - (bulk_issued['r'] or 0)
    low = []
    open_unit_ids = IssueItem.objects.filter(unit__isnull=False, returned_quantity=0).values_list('unit_id', flat=True)
    for e in EquipmentType.objects.filter(active=True, min_stock__isnull=False).select_related('category'):
        qty = (e.balances.filter(condition=Condition.GOOD).aggregate(n=Sum('quantity'))['n'] or 0) if e.mode == 'bulk' else e.units.filter(condition=Condition.GOOD).exclude(pk__in=open_unit_ids).count()
        if qty <= e.min_stock: low.append((e, qty))
    return render(request, 'dashboard.html', {'names': EquipmentType.objects.filter(active=True).count(), 'total': sum(conditions.values()), 'conditions': conditions, 'issued': (issued['n'] or 0) - (issued['r'] or 0), 'low': low, 'logs': AuditLog.objects.select_related('user')[:8], 'malfunctions': Malfunction.objects.filter(equipment__active=True).select_related('equipment').order_by('-id')[:5]})


@login_required
def equipment_list(request):
    archived = request.GET.get('archive') == '1'
    bulk_all = StockBalance.objects.filter(equipment=OuterRef('pk')).order_by().values('equipment').annotate(n=Sum('quantity')).values('n')[:1]
    bulk_good = StockBalance.objects.filter(equipment=OuterRef('pk'), condition=Condition.GOOD).order_by().values('equipment').annotate(n=Sum('quantity')).values('n')[:1]
    bulk_out = IssueItem.objects.filter(equipment=OuterRef('pk'), unit__isnull=True, returned_quantity__lt=F('quantity')).order_by().values('equipment').annotate(n=Sum(F('quantity') - F('returned_quantity'))).values('n')[:1]
    unit_all = EquipmentUnit.objects.filter(equipment=OuterRef('pk')).order_by().values('equipment').annotate(n=Count('pk')).values('n')[:1]
    unit_good = EquipmentUnit.objects.filter(equipment=OuterRef('pk'), condition=Condition.GOOD).order_by().values('equipment').annotate(n=Count('pk')).values('n')[:1]
    unit_out = IssueItem.objects.filter(equipment=OuterRef('pk'), unit__isnull=False, returned_quantity=0).order_by().values('equipment').annotate(n=Count('pk')).values('n')[:1]
    qs = EquipmentType.objects.filter(active=not archived).select_related('category', 'default_location').annotate(
        bulk_count=Coalesce(Subquery(bulk_all, output_field=IntegerField()), 0),
        bulk_available=Coalesce(Subquery(bulk_good, output_field=IntegerField()), 0),
        bulk_issued=Coalesce(Subquery(bulk_out, output_field=IntegerField()), 0),
        unit_count=Coalesce(Subquery(unit_all, output_field=IntegerField()), 0),
        unit_good=Coalesce(Subquery(unit_good, output_field=IntegerField()), 0),
        unit_issued=Coalesce(Subquery(unit_out, output_field=IntegerField()), 0),
    ).annotate(
        total_count=Case(When(mode='unit', then=F('unit_count')), default=F('bulk_count') + F('bulk_issued'), output_field=IntegerField()),
        available_count=Case(When(mode='unit', then=F('unit_good') - F('unit_issued')), default=F('bulk_available'), output_field=IntegerField()),
        issued_count=Case(When(mode='unit', then=F('unit_issued')), default=F('bulk_issued'), output_field=IntegerField()),
    )
    q = request.GET.get('q', '').strip()
    if q: qs = qs.filter(Q(name__icontains=q) | Q(model__icontains=q) | Q(units__code__icontains=q)).distinct()
    if request.GET.get('category'): qs = qs.filter(category_id=request.GET['category'])
    if request.GET.get('mode'): qs = qs.filter(mode=request.GET['mode'])
    if request.GET.get('location'): qs = qs.filter(Q(default_location_id=request.GET['location']) | Q(balances__location_id=request.GET['location']) | Q(units__location_id=request.GET['location'])).distinct()
    if request.GET.get('condition'): qs = qs.filter(Q(balances__condition=request.GET['condition'], balances__quantity__gt=0) | Q(units__condition=request.GET['condition'])).distinct()
    sort = request.GET.get('sort', 'name')
    qs = qs.order_by({'name': 'name', 'category': 'category__name', 'quantity': '-available_count', 'created': '-created_at'}.get(sort, 'name'))
    return render(request, 'equipment_list.html', {'page': Paginator(qs, 25).get_page(request.GET.get('page')), 'archived': archived, 'categories': Category.objects.all() if archived else Category.objects.filter(active=True), 'locations': Location.objects.all() if archived else Location.objects.filter(active=True), 'condition_choices': Condition.choices, 'mode_choices': EquipmentType.MODES})


@login_required
def equipment_detail(request, pk):
    e = get_object_or_404(EquipmentType.objects.select_related('category', 'default_location'), pk=pk)
    units = list(e.units.select_related('location'))
    open_issues = {item.unit_id: item.issue for item in IssueItem.objects.filter(equipment=e, unit__isnull=False, returned_quantity=0).select_related('issue')}
    for unit in units: unit.current_issue = open_issues.get(unit.pk)
    return render(request, 'equipment_detail.html', {'e': e, 'balances': e.balances.select_related('location').filter(quantity__gt=0), 'units': units, 'movements': StockMovement.objects.filter(equipment=e).select_related('author', 'unit').order_by('-created_at')[:30], 'malfunctions': Malfunction.objects.filter(equipment=e).order_by('-id')[:20]})


@login_required
def equipment_photo(request, filename):
    name = f'equipment/{filename}'
    if not EquipmentType.objects.filter(photo=name).exists():
        raise Http404
    try:
        photo = default_storage.open(name, 'rb')
    except (FileNotFoundError, OSError):
        raise Http404 from None
    return FileResponse(photo, content_type=mimetypes.guess_type(filename)[0] or 'application/octet-stream')


@operator_required
def equipment_form(request, pk=None):
    e = get_object_or_404(EquipmentType, pk=pk) if pk else None
    form = EquipmentForm(request.POST or None, request.FILES or None, instance=e)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            obj = form.save(commit=False)
            if not e: obj.created_by = request.user
            obj.full_clean(); obj.save()
            log(request.user, 'equipment_edit' if e else 'equipment_create', obj, obj.name)
        messages.success(request, 'Карточка сохранена.')
        return redirect('equipment_detail', pk=obj.pk)
    return render(request, 'form.html', {'form': form, 'title': 'Изменить оборудование' if e else 'Добавить оборудование', 'back_url': 'equipment_list', 'quick_location': True, 'quick_location_parents': Location.objects.filter(active=True).select_related('parent').order_by('name')})


@operator_required
def unit_form(request, equipment_pk):
    e = get_object_or_404(EquipmentType, pk=equipment_pk, mode=EquipmentType.UNIT, active=True)
    form = UnitForm(request.POST or None, instance=EquipmentUnit(equipment=e))
    if request.method == 'POST' and form.is_valid():
        try:
            create_unit(equipment=e, user=request.user, **form.cleaned_data)
            messages.success(request, 'Экземпляр добавлен.')
            return redirect('equipment_detail', pk=e.pk)
        except ValidationError as exc: form.add_error(None, exc)
    return render(request, 'form.html', {'form': form, 'title': f'Новый экземпляр: {e.name}', 'back_url': 'equipment_list'})


@admin_required
def category_list(request):
    archived = request.GET.get('archive') == '1'
    return render(request, 'directory.html', {'title': 'Категории', 'items': Category.objects.filter(active=not archived).order_by('name'), 'kind': 'category', 'archived': archived})


@admin_required
def category_form(request, pk=None):
    obj = get_object_or_404(Category, pk=pk) if pk else None
    form = CategoryForm(request.POST or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            obj = form.save(); log(request.user, 'category_save', obj, obj.name)
        return redirect('category_list')
    return render(request, 'form.html', {'title': 'Категория', 'form': form, 'back_url': 'category_list'})


@admin_required
def location_list(request):
    archived = request.GET.get('archive') == '1'
    return render(request, 'directory.html', {'title': 'Места хранения', 'items': Location.objects.filter(active=not archived).select_related('parent').order_by('name'), 'kind': 'location', 'archived': archived})


@admin_required
def location_form(request, pk=None):
    obj = get_object_or_404(Location, pk=pk) if pk else None
    form = LocationForm(request.POST or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            obj = form.save(); log(request.user, 'location_save', obj, str(obj))
        return redirect('location_list')
    return render(request, 'form.html', {'title': 'Место хранения', 'form': form, 'back_url': 'location_list'})


@admin_required
@require_POST
def location_quick_create(request):
    form = LocationForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'errors': {name: [str(error) for error in errors] for name, errors in form.errors.items()}}, status=400)
    try:
        with transaction.atomic():
            obj = form.save()
            log(request.user, 'location_save', obj, str(obj))
    except IntegrityError:
        return JsonResponse({'errors': {'name': ['Место с таким названием уже существует на этом уровне.']}}, status=409)
    return JsonResponse({'id': obj.pk, 'label': str(obj)}, status=201)


@admin_required
@require_POST
def archive(request, kind, pk):
    model = {'category': Category, 'location': Location, 'equipment': EquipmentType}.get(kind)
    if not model: raise ValidationError('Неизвестный тип.')
    with transaction.atomic():
        obj = get_object_or_404(model.objects.select_for_update(), pk=pk)
        obj.active = False; obj.save(update_fields=['active'])
        log(request.user, 'archive', obj, str(obj))
    messages.success(request, 'Запись архивирована; история сохранена.')
    return redirect({'category': 'category_list', 'location': 'location_list', 'equipment': 'equipment_list'}[kind])


@admin_required
@require_POST
def restore_directory(request, kind, pk):
    model = {'category': Category, 'location': Location}.get(kind)
    if not model: raise ValidationError('Неизвестный тип справочника.')
    with transaction.atomic():
        obj = get_object_or_404(model.objects.select_for_update(), pk=pk, active=False)
        if kind == 'location' and obj.parent_id and not obj.parent.active:
            messages.error(request, 'Сначала восстановите родительское место хранения.')
            return redirect('location_list')
        obj.active = True
        obj.save(update_fields=['active'])
        log(request.user, 'restore', obj, str(obj))
    messages.success(request, 'Запись восстановлена и снова доступна в формах.')
    return redirect('category_list' if kind == 'category' else 'location_list')


@admin_required
def user_list(request): return render(request, 'users.html', {'items': User.objects.prefetch_related('groups').order_by('username')})


@admin_required
def user_form(request, pk=None):
    obj = get_object_or_404(User, pk=pk) if pk else None
    form = UserForm(request.POST or None, instance=obj)
    if obj and request.method != 'POST': form.fields['role'].initial = obj.groups.first().name if obj.groups.exists() else 'Оператор'
    if request.method == 'POST' and form.is_valid():
        if obj == request.user and (not form.cleaned_data['is_active'] or form.cleaned_data['role'] != 'Администратор'): form.add_error(None, 'Нельзя отключить себе доступ администратора.')
        else:
            with transaction.atomic():
                obj = form.save(); log(request.user, 'user_save', obj, obj.username)
            return redirect('user_list')
    return render(request, 'form.html', {'title': 'Пользователь', 'form': form, 'back_url': 'user_list'})


@admin_required
def audit_list(request): return render(request, 'audit.html', {'page': Paginator(AuditLog.objects.select_related('user'), 50).get_page(request.GET.get('page'))})
