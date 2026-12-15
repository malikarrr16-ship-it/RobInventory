import csv
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.db.models import Q, F
from inventory.models import EquipmentType, EquipmentUnit, StockBalance, Condition, Category, Location
from operations.models import IssueItem, InventoryCheckItem, StockMovement

REPORTS = [('equipment', 'Полная ведомость'), ('balances', 'Остатки по категориям и местам'), ('conditions', 'Состояния оборудования'), ('repair', 'Оборудование на ремонте'), ('issued', 'Выданное и просроченное'), ('inventory', 'Результаты инвентаризации'), ('history', 'История операций')]

def report_data(request):
    kind = request.GET.get('type', 'equipment')
    if kind not in dict(REPORTS): kind = 'equipment'
    rows = []
    if kind == 'equipment':
        headers = ['Наименование', 'Категория', 'Модель', 'Тип учёта', 'Единица', 'Активно']
        qs = EquipmentType.objects.select_related('category').all()
        if request.GET.get('q'): qs = qs.filter(Q(name__icontains=request.GET['q']) | Q(model__icontains=request.GET['q']) | Q(units__code__icontains=request.GET['q'])).distinct()
        if request.GET.get('category'): qs = qs.filter(category_id=request.GET['category'])
        if request.GET.get('mode'): qs = qs.filter(mode=request.GET['mode'])
        if request.GET.get('location'): qs = qs.filter(Q(default_location_id=request.GET['location']) | Q(balances__location_id=request.GET['location']) | Q(units__location_id=request.GET['location'])).distinct()
        if request.GET.get('condition'): qs = qs.filter(Q(balances__condition=request.GET['condition'], balances__quantity__gt=0) | Q(units__condition=request.GET['condition'])).distinct()
        rows = [[x.name, x.category.name, x.model, x.get_mode_display(), x.unit_name, 'Да' if x.active else 'Нет'] for x in qs]
    elif kind in ('balances', 'conditions', 'repair'):
        headers = ['Наименование', 'Категория', 'Место', 'Состояние', 'Количество', 'Код экземпляра']
        bq = StockBalance.objects.select_related('equipment__category', 'location').filter(quantity__gt=0)
        uq = EquipmentUnit.objects.select_related('equipment__category', 'location')
        if kind == 'repair': bq = bq.filter(condition=Condition.REPAIR); uq = uq.filter(condition=Condition.REPAIR)
        if kind == 'conditions': bq = bq.exclude(condition=Condition.WRITTEN_OFF); uq = uq.exclude(condition=Condition.WRITTEN_OFF)
        if request.GET.get('condition'): bq = bq.filter(condition=request.GET['condition']); uq = uq.filter(condition=request.GET['condition'])
        if request.GET.get('category'): bq = bq.filter(equipment__category_id=request.GET['category']); uq = uq.filter(equipment__category_id=request.GET['category'])
        if request.GET.get('location'): bq = bq.filter(location_id=request.GET['location']); uq = uq.filter(location_id=request.GET['location'])
        if request.GET.get('mode') == 'unit': bq = bq.none()
        if request.GET.get('mode') == 'bulk': uq = uq.none()
        if request.GET.get('q'): bq = bq.filter(Q(equipment__name__icontains=request.GET['q']) | Q(equipment__model__icontains=request.GET['q'])); uq = uq.filter(Q(equipment__name__icontains=request.GET['q']) | Q(equipment__model__icontains=request.GET['q']) | Q(code__icontains=request.GET['q']))
        rows = [[x.equipment.name, x.equipment.category.name, str(x.location), x.get_condition_display(), x.quantity, ''] for x in bq]
        rows += [[x.equipment.name, x.equipment.category.name, str(x.location or ''), x.get_condition_display(), 1, x.code] for x in uq]
    elif kind == 'issued':
        headers = ['Получатель', 'Группа', 'Оборудование', 'Код экземпляра', 'Выдано', 'Возвращено', 'Плановый срок', 'Статус']
        qs = IssueItem.objects.select_related('issue', 'equipment', 'unit').filter(returned_quantity__lt=F('quantity'))
        if request.GET.get('q'): qs = qs.filter(Q(equipment__name__icontains=request.GET['q']) | Q(equipment__model__icontains=request.GET['q']) | Q(unit__code__icontains=request.GET['q']) | Q(issue__recipient__icontains=request.GET['q']))
        if request.GET.get('category'): qs = qs.filter(equipment__category_id=request.GET['category'])
        if request.GET.get('location'): qs = qs.filter(source_location_id=request.GET['location'])
        if request.GET.get('mode'): qs = qs.filter(equipment__mode=request.GET['mode'])
        if request.GET.get('condition') and request.GET['condition'] != Condition.GOOD: qs = qs.none()
        rows = [[x.issue.recipient, x.issue.group, x.equipment.name, x.unit.code if x.unit else '', x.quantity, x.returned_quantity, x.issue.due_at or '', 'Просрочено' if x.issue.due_at and x.issue.due_at < timezone.localdate() else x.issue.get_status_display()] for x in qs]
    elif kind == 'inventory':
        headers = ['Проверка', 'Оборудование', 'Модель', 'Категория', 'Место', 'Состояние', 'Код', 'Выдано кому', 'Выдано количество', 'Учётное', 'Фактическое', 'Разница']
        qs = InventoryCheckItem.objects.select_related('inventory_check')
        if request.GET.get('q'): qs = qs.filter(Q(equipment_name__icontains=request.GET['q']) | Q(equipment_model__icontains=request.GET['q']) | Q(unit_code__icontains=request.GET['q']))
        if request.GET.get('category'): qs = qs.filter(equipment__category_id=request.GET['category'])
        if request.GET.get('location'): qs = qs.filter(location_id=request.GET['location'])
        if request.GET.get('condition'): qs = qs.filter(condition=request.GET['condition'])
        if request.GET.get('mode'): qs = qs.filter(mode=request.GET['mode'])
        rows = [[x.inventory_check.name, x.equipment_name, x.equipment_model, x.category_name, x.location_name, x.get_condition_display(), x.unit_code, x.issued_to, x.issued_quantity, x.expected_quantity, x.actual_quantity if x.actual_quantity is not None else '', x.difference if x.difference is not None else ''] for x in qs]
    else:
        headers = ['Дата', 'Действие', 'Оборудование', 'Количество', 'Откуда', 'Куда', 'Причина', 'Автор']
        qs = StockMovement.objects.select_related('equipment', 'source_location', 'destination_location', 'author').order_by('-created_at')
        if request.GET.get('q'): qs = qs.filter(Q(equipment__name__icontains=request.GET['q']) | Q(equipment__model__icontains=request.GET['q']) | Q(unit__code__icontains=request.GET['q']))
        if request.GET.get('category'): qs = qs.filter(equipment__category_id=request.GET['category'])
        if request.GET.get('location'): qs = qs.filter(Q(source_location_id=request.GET['location']) | Q(destination_location_id=request.GET['location']))
        if request.GET.get('condition'): qs = qs.filter(Q(source_condition=request.GET['condition']) | Q(destination_condition=request.GET['condition']))
        if request.GET.get('mode'): qs = qs.filter(equipment__mode=request.GET['mode'])
        rows = [[timezone.localtime(x.created_at).strftime('%d.%m.%Y %H:%M'), x.get_kind_display(), x.equipment.name, x.quantity, str(x.source_location or ''), str(x.destination_location or ''), x.reason, x.author.username] for x in qs]
    return kind, headers, rows

@login_required
def reports(request):
    kind, headers, rows = report_data(request)
    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="roboinventory_{kind}.csv"'
        response.write('\ufeff')
        writer = csv.writer(response, delimiter=';'); writer.writerow(headers); writer.writerows(rows)
        return response
    if request.GET.get('export') == 'xlsx':
        workbook = Workbook(write_only=False)
        sheet = workbook.active
        sheet.title = 'RoboInventory'
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='148A80')
        for row in rows: sheet.append([str(value) if value is not None else '' for value in row])
        output = BytesIO(); workbook.save(output)
        response = HttpResponse(output.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="roboinventory_{kind}.xlsx"'
        return response
    return render(request, 'reports.html', {'reports': REPORTS, 'kind': kind, 'headers': headers, 'rows': rows[:100], 'total': len(rows), 'categories': Category.objects.filter(active=True), 'locations': Location.objects.filter(active=True), 'conditions': Condition.choices, 'modes': EquipmentType.MODES})
