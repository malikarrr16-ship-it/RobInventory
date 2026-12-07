from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from django.utils import timezone
from inventory.models import Category, Location, EquipmentType, EquipmentUnit, StockBalance
from operations.services import move_stock, create_unit

class Command(BaseCommand):
    help = 'Создать демонстрационные записи без персональных данных и паролей'
    def handle(self, *args, **options):
        user = get_user_model().objects.filter(is_superuser=True).first()
        if not user: raise CommandError('Сначала создайте администратора: python manage.py createsuperuser')
        location, _ = Location.objects.get_or_create(name='Шкаф № 1')
        led, _ = EquipmentType.objects.get_or_create(name='Светодиод 5 мм', category=Category.objects.get(name='Световые и звуковые компоненты'), defaults={'mode': 'bulk', 'unit_name': 'шт.', 'default_location': location, 'min_stock': 10, 'created_by': user})
        if not StockBalance.objects.filter(equipment=led).exists():
            move_stock(equipment=led, kind='receipt', quantity=50, user=user, reason='Демонстрационное поступление', destination_location=location, destination_condition='good')
        arduino, _ = EquipmentType.objects.get_or_create(name='Arduino UNO', category=Category.objects.get(name='Микроконтроллерные платы'), defaults={'mode': 'unit', 'unit_name': 'шт.', 'default_location': location, 'created_by': user})
        if not EquipmentUnit.objects.filter(code='ROB-ARD-0001').exists():
            create_unit(equipment=arduino, code='ROB-ARD-0001', location=location, condition='good', received_at=timezone.localdate(), user=user)
        self.stdout.write(self.style.SUCCESS('Демонстрационные данные созданы.'))
