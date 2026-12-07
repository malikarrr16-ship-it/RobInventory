from django import template
register = template.Library()
@register.filter
def at(value, key): return value.get(key, 0)
@register.simple_tag(takes_context=True)
def page_query(context, number):
    q = context['request'].GET.copy(); q['page'] = number; return '?' + q.urlencode()
@register.filter
def action_label(value):
    return {'receipt':'Поступление','issue':'Выдача','return':'Возврат','transfer':'Перемещение','condition':'Смена состояния','writeoff':'Списание','adjustment':'Корректировка','equipment_create':'Создание карточки','equipment_edit':'Изменение карточки','category_save':'Категория','location_save':'Место хранения','archive':'Архивирование','user_save':'Пользователь','malfunction':'Неисправность','malfunction_status':'Статус неисправности','repair_start':'Начало ремонта','repair':'Ремонт','inventory_start':'Начало проверки','inventory_count':'Фактическое количество','inventory_complete':'Завершение проверки','issue_overdue':'Просрочка'}.get(value, value)
@register.filter
def object_label(value):
    return {'EquipmentType':'Оборудование','Category':'Категория','Location':'Место хранения','User':'Пользователь','StockMovement':'Операция','Issue':'Выдача','IssueItem':'Позиция выдачи','Malfunction':'Неисправность','Repair':'Ремонт','InventoryCheck':'Проверка','InventoryCheckItem':'Строка проверки'}.get(value, value)
