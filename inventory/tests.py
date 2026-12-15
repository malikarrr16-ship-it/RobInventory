from django.test import TestCase, Client, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth.models import User, Group
from django.urls import reverse
from django.utils import timezone
from django.core.exceptions import ValidationError
from unittest.mock import patch
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
import re
from openpyxl import load_workbook
from .models import Category, Location, EquipmentType, EquipmentUnit, StockBalance, Condition, AuditLog
from operations.models import Issue, IssueItem, Repair
from operations.services import move_stock, create_issue, return_item, register_malfunction, start_inventory, complete_inventory, complete_repair, create_unit

class RequiredScenarios(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('admin', password='StrongPass123!')
        cls.operator = User.objects.create_user('operator', password='StrongPass123!')
        cls.admin.groups.add(Group.objects.get(name='Администратор'))
        cls.operator.groups.add(Group.objects.get(name='Оператор'))
        cls.category = Category.objects.get(name='Электронные компоненты')
        cls.location = Location.objects.create(name='Шкаф 1')
        cls.equipment = EquipmentType.objects.create(name='Светодиод', category=cls.category, mode='bulk', unit_name='шт.', created_by=cls.admin)
        cls.unit_equipment = EquipmentType.objects.create(name='Arduino UNO', category=Category.objects.get(name='Микроконтроллерные платы'), mode='unit', unit_name='шт.', created_by=cls.admin)
    def receipt(self, n=10):
        move_stock(equipment=self.equipment, kind='receipt', quantity=n, user=self.admin, reason='Поставка', destination_location=self.location, destination_condition='good')
    def issue(self, n=3):
        return create_issue(recipient='Студент', group='306', due_at=timezone.localdate(), responsible=self.admin, author=self.admin, note='', entries=[{'equipment': self.equipment, 'location': self.location, 'quantity': n}])
    def balance(self, condition='good'):
        return StockBalance.objects.get(equipment=self.equipment, location=self.location, condition=condition).quantity
    def test_01_login_valid(self):
        self.assertTrue(self.client.login(username='admin', password='StrongPass123!'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
    def test_02_login_invalid(self):
        self.assertFalse(self.client.login(username='admin', password='wrong'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 302)
    def test_login_csrf_retry_after_stale_form(self):
        client = Client(enforce_csrf_checks=True)
        url = reverse('login') + '?next=/issues/8/'
        fresh = client.get(url)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', fresh.content.decode()).group(1)
        client.cookies['csrftoken'] = 'a' * 32
        stale = client.post(url, {'username': 'admin', 'password': 'StrongPass123!', 'csrfmiddlewaretoken': token, 'next': '/issues/8/'})
        self.assertEqual(stale.status_code, 403)
        self.assertContains(stale, 'Форма устарела', status_code=403)
        self.assertContains(stale, '/login/?next=%2Fissues%2F8%2F', status_code=403)
        self.assertNotContains(stale, 'Reason given for failure', status_code=403)
        refreshed = client.get(url)
        new_token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', refreshed.content.decode()).group(1)
        successful = client.post(url, {'username': 'admin', 'password': 'StrongPass123!', 'csrfmiddlewaretoken': new_token, 'next': '/issues/8/'})
        self.assertRedirects(successful, '/issues/8/', fetch_redirect_response=False)
    def test_03_category_create(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('category_add'), {'name': 'Тестовая'}).status_code, 302)
        self.assertTrue(Category.objects.filter(name='Тестовая').exists())
    def test_04_equipment_create(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('equipment_add'), {'name': 'Провод', 'category': self.category.pk, 'mode': 'bulk', 'unit_name': 'шт.'}).status_code, 302)
        self.assertTrue(EquipmentType.objects.filter(name='Провод').exists())
    def test_photo_upload_and_display_with_debug_disabled(self):
        image = BytesIO()
        Image.new('RGB', (2, 2), 'red').save(image, format='PNG')
        with TemporaryDirectory(dir=Path(__file__).resolve().parent.parent) as media_root, override_settings(MEDIA_ROOT=media_root, DEBUG=False):
            self.client.force_login(self.admin)
            response = self.client.post(reverse('equipment_edit', args=[self.equipment.pk]), {
                'name': self.equipment.name, 'category': self.category.pk,
                'mode': 'bulk', 'unit_name': 'шт.',
                'photo': SimpleUploadedFile('photo.png', image.getvalue(), content_type='image/png'),
            })
            self.assertEqual(response.status_code, 302)
            self.equipment.refresh_from_db()
            self.assertTrue(self.equipment.photo.name.startswith('equipment/'))
            self.assertTrue(self.equipment.photo.url.startswith('/media/equipment/'))
            delivered = self.client.get(self.equipment.photo.url)
            self.assertEqual(delivered.status_code, 200)
            self.assertEqual(delivered['Content-Type'], 'image/png')
            self.assertTrue(b''.join(delivered.streaming_content).startswith(b'\x89PNG'))
            self.client.logout()
            self.assertEqual(self.client.get(self.equipment.photo.url).status_code, 302)
    def test_quick_location_from_equipment_form(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('equipment_add')), '+ Новое место')
        response = self.client.post(reverse('location_quick_create'), {'name': 'Полка компонентов', 'parent': self.location.pk})
        self.assertEqual(response.status_code, 201)
        location = Location.objects.get(pk=response.json()['id'])
        self.assertEqual(response.json()['label'], str(location))
        self.assertTrue(AuditLog.objects.filter(action='location_save', object_id=location.pk).exists())
        saved = self.client.post(reverse('equipment_add'), {'name': 'Конденсатор', 'category': self.category.pk, 'mode': 'bulk', 'unit_name': 'шт.', 'default_location': location.pk})
        self.assertEqual(saved.status_code, 302)
        self.assertTrue(EquipmentType.objects.filter(name='Конденсатор', default_location=location).exists())
    def test_quick_location_is_admin_only_and_validates_duplicates(self):
        self.client.force_login(self.operator)
        self.assertNotContains(self.client.get(reverse('equipment_add')), '+ Новое место')
        self.assertEqual(self.client.post(reverse('location_quick_create'), {'name': 'Полка'}).status_code, 403)
        self.assertFalse(Location.objects.filter(name='Полка').exists())
        self.client.force_login(self.admin)
        self.client.post(reverse('archive', args=['location', self.location.pk]))
        duplicate = self.client.post(reverse('location_quick_create'), {'name': self.location.name, 'parent': ''})
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn('уже находится в архиве', duplicate.json()['errors']['name'][0])
    def test_05_required_field(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.post(reverse('equipment_add'), {'name': '', 'category': self.category.pk, 'mode': 'bulk', 'unit_name': 'шт.'}), 'Обязательное поле')
    def test_numeric_unit_name_rejected(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('equipment_add'), {'name': 'Резистор', 'category': self.category.pk, 'mode': 'bulk', 'unit_name': '50'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Здесь нужна единица измерения')
        self.assertFalse(EquipmentType.objects.filter(name='Резистор').exists())
    def test_06_search_partial(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('equipment_list'), {'q': 'свет'}), 'Светодиод')
    def test_07_category_condition_filter(self):
        self.receipt(); self.client.force_login(self.admin)
        r = self.client.get(reverse('equipment_list'), {'category': self.category.pk, 'condition': 'good'})
        self.assertContains(r, 'Светодиод'); self.assertNotContains(r, 'Arduino UNO')
    def test_08_receipt_ten(self):
        self.receipt(); self.assertEqual(self.balance(), 10)
    def test_09_excess_issue_atomic(self):
        self.receipt()
        with self.assertRaises(ValidationError): self.issue(11)
        self.assertEqual(self.balance(), 10); self.assertFalse(IssueItem.objects.exists())
    def test_10_issue(self):
        self.receipt(); obj = self.issue(3)
        self.assertEqual(obj.items.count(), 1); self.assertEqual(self.balance(), 7)
    def test_list_separates_total_available_and_issued(self):
        self.receipt(50)
        self.issue(19)
        unit = create_unit(equipment=self.unit_equipment, code='ROB-ARD-0200', location=self.location, condition='good', received_at=timezone.localdate(), user=self.admin)
        issue = create_issue(recipient='Студент', group='', due_at=None, responsible=self.admin, author=self.admin, note='', entries=[{'equipment': self.unit_equipment, 'unit': unit, 'location': self.location, 'quantity': 1}])
        self.client.force_login(self.admin)
        response = self.client.get(reverse('equipment_list'))
        rows = {row.pk: row for row in response.context['page'].object_list}
        self.assertEqual((rows[self.equipment.pk].total_count, rows[self.equipment.pk].available_count, rows[self.equipment.pk].issued_count), (50, 31, 19))
        self.assertEqual((rows[self.unit_equipment.pk].total_count, rows[self.unit_equipment.pk].available_count, rows[self.unit_equipment.pk].issued_count), (1, 0, 1))
        self.assertContains(self.client.get(reverse('equipment_detail', args=[self.unit_equipment.pk])), 'Выдано: Студент')
        return_item(item=issue.items.get(), quantity=1, condition='good', user=self.admin)
        returned = {row.pk: row for row in self.client.get(reverse('equipment_list')).context['page'].object_list}
        self.assertEqual((returned[self.unit_equipment.pk].available_count, returned[self.unit_equipment.pk].issued_count), (1, 0))
    def post_issue_form(self, location, quantity):
        self.client.force_login(self.admin)
        return self.client.post(reverse('issue_add'), {'recipient': 'Студент', 'group': '306', 'responsible': self.admin.pk, 'note': '', 'due_at': '', 'items-TOTAL_FORMS': '1', 'items-INITIAL_FORMS': '0', 'items-MIN_NUM_FORMS': '1', 'items-MAX_NUM_FORMS': '1000', 'items-0-equipment': self.equipment.pk, 'items-0-unit': '', 'items-0-location': location.pk, 'items-0-quantity': quantity})
    def test_issue_ten_with_minimum_ten(self):
        self.equipment.min_stock = 10; self.equipment.save(update_fields=['min_stock'])
        self.receipt(50)
        response = self.post_issue_form(self.location, 10)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.balance(), 40)
    def test_issue_wrong_location_shows_prominent_detail(self):
        self.receipt(50)
        other = Location.objects.create(name='Бокс')
        response = self.post_issue_form(other, 10)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Выдача не оформлена')
        self.assertContains(response, 'здесь доступно 0 шт.')
        self.assertContains(response, 'В других местах доступно 50 шт.')
        self.assertContains(response, 'role="alert"')
        self.assertEqual(self.balance(), 50)
        self.assertFalse(Issue.objects.exists())
    def test_11_partial_return(self):
        self.receipt(); obj = self.issue(3)
        return_item(item=obj.items.first(), quantity=2, condition='good', user=self.admin)
        self.assertEqual(self.balance(), 9)
        obj.refresh_from_db(); self.assertEqual(obj.status, 'partial')
        with self.assertRaises(ValidationError): return_item(item=obj.items.first(), quantity=2, condition='good', user=self.admin)
    def test_dashboard_excludes_archived_equipment_totals(self):
        self.receipt(10)
        self.issue(2)
        self.client.force_login(self.admin)
        before = self.client.get(reverse('dashboard')).context
        self.assertEqual((before['total'], before['issued']), (10, 2))
        self.client.post(reverse('archive', args=['equipment', self.equipment.pk]))
        after = self.client.get(reverse('dashboard')).context
        self.assertEqual((after['names'], after['total'], after['issued']), (1, 0, 0))
        self.assertEqual(after['conditions'][Condition.GOOD], 0)
    def test_split_return_by_condition(self):
        self.receipt(20)
        issue = self.issue(10)
        item = issue.items.get()
        self.client.force_login(self.admin)
        invalid = self.client.post(reverse('return_item', args=[item.pk]), {'good': 11, 'broken': 0, 'check': 0, 'repair': 0, 'written_off': 0})
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(invalid, 'осталось вернуть 10')
        item.refresh_from_db()
        self.assertEqual(item.returned_quantity, 0)
        response = self.client.post(reverse('return_item', args=[item.pk]), {'good': 6, 'broken': 2, 'check': 1, 'repair': 0, 'written_off': 0, 'note': 'Проверка после занятия'})
        self.assertRedirects(response, reverse('issue_detail', args=[issue.pk]))
        item.refresh_from_db()
        self.assertEqual(item.returned_quantity, 9)
        self.assertEqual(item.returned_by_condition, {'good': 6, 'broken': 2, 'check': 1})
        self.assertEqual((self.balance(), self.balance('broken'), self.balance('check')), (16, 2, 1))
        self.assertContains(self.client.get(reverse('issue_detail', args=[issue.pk])), 'Исправно: 6')
        self.assertContains(self.client.get(reverse('issue_detail', args=[issue.pk])), 'Неисправно: 2')
        self.assertContains(self.client.get(reverse('return_item', args=[item.pk])), 'Списано / выведено')
        self.assertContains(self.client.get(reverse('return_item', args=[item.pk])), 'На ремонте')
        self.client.post(reverse('return_item', args=[item.pk]), {'good': 0, 'broken': 0, 'check': 0, 'repair': 0, 'written_off': 1})
        item.refresh_from_db()
        self.assertEqual(item.returned_by_condition['written_off'], 1)
        self.assertEqual(self.balance('written_off'), 1)
        issue.refresh_from_db()
        self.assertEqual(issue.status, 'returned')
    def test_split_return_rolls_back_if_one_condition_fails(self):
        from operations.services import return_by_condition
        self.receipt(10)
        item = self.issue(3).items.get()
        with patch('operations.services.move_stock', side_effect=[None, ValidationError('Вторая операция отклонена')]):
            with self.assertRaises(ValidationError):
                return_by_condition(item=item, quantities={'good': 1, 'broken': 1}, user=self.admin)
        item.refresh_from_db()
        self.assertEqual(item.returned_quantity, 0)
        self.assertEqual(item.returned_by_condition, {})
        self.assertEqual(self.balance(), 7)
    def test_unit_return_form_still_uses_single_condition(self):
        unit = create_unit(equipment=self.unit_equipment, code='ROB-ARD-RETURN', location=self.location, condition='good', received_at=timezone.localdate(), user=self.admin)
        issue = create_issue(recipient='Студент', group='', due_at=None, responsible=self.admin, author=self.admin, note='', entries=[{'equipment': self.unit_equipment, 'unit': unit, 'location': self.location, 'quantity': 1}])
        item = issue.items.get()
        self.client.force_login(self.admin)
        form = self.client.get(reverse('return_item', args=[item.pk]))
        self.assertContains(form, 'Состояние')
        response = self.client.post(reverse('return_item', args=[item.pk]), {'quantity': 1, 'condition': 'good', 'note': ''})
        self.assertRedirects(response, reverse('issue_detail', args=[issue.pk]))
        item.refresh_from_db()
        self.assertEqual(item.returned_by_condition, {'good': 1})
    def test_12_malfunction_once(self):
        self.receipt(); register_malfunction(equipment=self.equipment, unit=None, location=self.location, quantity=2, description='Не горят', discovered_by='Преподаватель', user=self.admin)
        self.assertEqual(self.balance(), 8); self.assertEqual(self.balance('broken'), 2)
    def test_13_repair_authorized(self):
        self.receipt(); fault = register_malfunction(equipment=self.equipment, unit=None, location=self.location, quantity=2, description='Не горят', discovered_by='Преподаватель', user=self.admin)
        move_stock(equipment=self.equipment, kind='condition', quantity=2, user=self.admin, reason='Ремонт', source_location=self.location, destination_location=self.location, source_condition='broken', destination_condition='repair')
        fault.status = 'repair'; fault.save()
        repair = Repair.objects.create(malfunction=fault, started_at=timezone.localdate(), work='Замена', responsible=self.admin)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(reverse('repair_complete', args=[repair.pk]), {'result': 'Готово'}).status_code, 403)
        complete_repair(repair=repair, result='Готово', user=self.admin)
        self.assertEqual(self.balance(), 10)
    def test_14_inventory_difference(self):
        self.receipt(); check = start_inventory(name='Проверка', comment='', user=self.admin)
        item = check.items.get(equipment=self.equipment); item.actual_quantity = 8; item.save()
        check.items.filter(actual_quantity__isnull=True).update(actual_quantity=0)
        self.assertEqual(item.difference, -2); complete_inventory(check, self.admin)
        self.assertEqual(self.balance(), 10)
    def test_15_csv(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse('reports'), {'type': 'equipment', 'q': 'Свет', 'export': 'csv'})
        self.assertEqual(r.status_code, 200); self.assertIn('Светодиод'.encode(), r.content); self.assertNotIn('Arduino UNO'.encode(), r.content)
    def test_xlsx_filtered(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse('reports'), {'type': 'equipment', 'q': 'Свет', 'export': 'xlsx'})
        self.assertEqual(r.status_code, 200)
        rows = list(load_workbook(BytesIO(r.content), read_only=True).active.values)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][0], 'Светодиод')
    def test_16_operator_forbidden(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(reverse('category_add'), {'name': 'Чужая'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('audit_list')).status_code, 403)
    def test_17_persistence(self):
        self.receipt(); self.assertEqual(self.balance(), 10)
    def test_18_archive_history(self):
        self.receipt(); self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('archive', args=['equipment', self.equipment.pk])).status_code, 302)
        self.equipment.refresh_from_db(); self.assertFalse(self.equipment.active)
        self.assertTrue(StockBalance.objects.filter(equipment=self.equipment).exists())
        self.assertTrue(AuditLog.objects.filter(action='archive', object_id=self.equipment.pk).exists())
        self.assertNotContains(self.client.get(reverse('equipment_list')), 'Светодиод')
        self.assertContains(self.client.get(reverse('equipment_list'), {'archive': '1'}), 'Светодиод')
        self.assertContains(self.client.get(reverse('equipment_list'), {'archive': '1', 'q': 'Свет'}), 'Светодиод')
        detail = self.client.get(reverse('equipment_detail', args=[self.equipment.pk]))
        self.assertContains(detail, 'Поставка')
        self.assertNotContains(detail, '+ Операция')
    def test_directory_archives_are_separate(self):
        category = Category.objects.create(name='Архивная тестовая категория')
        location = Location.objects.create(name='Архивный тестовый шкаф')
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('archive', args=['category', category.pk])).status_code, 302)
        self.assertEqual(self.client.post(reverse('archive', args=['location', location.pk])).status_code, 302)
        self.assertNotContains(self.client.get(reverse('category_list')), category.name)
        self.assertContains(self.client.get(reverse('category_list'), {'archive': '1'}), category.name)
        self.assertNotContains(self.client.get(reverse('location_list')), location.name)
        self.assertContains(self.client.get(reverse('location_list'), {'archive': '1'}), location.name)
    def test_archived_location_duplicate_can_be_restored_for_equipment(self):
        location = Location.objects.create(name='404')
        self.client.force_login(self.admin)
        self.client.post(reverse('archive', args=['location', location.pk]))
        response = self.client.post(reverse('location_add'), {'name': '404', 'description': '', 'parent': ''})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'уже находится в архиве')
        self.assertNotContains(response, 'unique_root_location')
        self.assertEqual(Location.objects.filter(name='404').count(), 1)
        response = self.client.post(reverse('restore_directory', args=['location', location.pk]))
        self.assertRedirects(response, reverse('location_list'))
        location.refresh_from_db()
        self.assertTrue(location.active)
        response = self.client.post(reverse('equipment_add'), {'name': 'Новый датчик', 'category': self.category.pk, 'mode': 'bulk', 'unit_name': 'шт.', 'default_location': location.pk})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(EquipmentType.objects.filter(name='Новый датчик', default_location=location).exists())
    def test_unit_double_issue(self):
        unit = create_unit(equipment=self.unit_equipment, code='ROB-ARD-0001', location=self.location, condition='good', received_at=timezone.localdate(), user=self.admin)
        entry = {'equipment': self.unit_equipment, 'unit': unit, 'location': self.location, 'quantity': 1}
        create_issue(recipient='Студент', group='', due_at=None, responsible=self.admin, author=self.admin, note='', entries=[entry])
        with self.assertRaises(ValidationError): create_issue(recipient='Другой', group='', due_at=None, responsible=self.admin, author=self.admin, note='', entries=[entry])
    def test_unit_creation_through_form(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('unit_add', args=[self.unit_equipment.pk]), {'code': 'ROB-ARD-0099', 'serial_number': '', 'inventory_number': '', 'condition': 'good', 'location': self.location.pk, 'received_at': timezone.localdate().isoformat(), 'note': ''})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(EquipmentUnit.objects.filter(equipment=self.unit_equipment, code='ROB-ARD-0099').exists())
        self.assertEqual(self.unit_equipment.units.count(), 1)
    def test_unexpected_error_has_no_traceback(self):
        self.client.force_login(self.admin)
        with patch.object(EquipmentUnit, 'clean', side_effect=RuntimeError('internal detail')):
            with self.assertLogs('inventory.middleware', level='ERROR'):
                response = self.client.post(reverse('unit_add', args=[self.unit_equipment.pk]), {'code': 'ROB-ARD-0100', 'condition': 'good', 'location': self.location.pk, 'received_at': timezone.localdate().isoformat()})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(b'internal detail', response.content)
        self.assertNotIn(b'Traceback', response.content)
    def test_stock_unique(self):
        self.receipt(); self.receipt()
        self.assertEqual(StockBalance.objects.filter(equipment=self.equipment, location=self.location, condition='good').count(), 1)
    def test_pages_render(self):
        self.client.force_login(self.admin)
        for name in ['dashboard', 'equipment_list', 'equipment_add', 'equipment_detail', 'category_list', 'location_list', 'user_list', 'audit_list', 'malfunction_list', 'malfunction_add', 'issue_list', 'issue_add', 'inventory_list', 'inventory_add', 'reports']:
            args = [self.equipment.pk] if name == 'equipment_detail' else []
            with self.subTest(page=name): self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)
    def test_form_labels_are_russian(self):
        from inventory.forms import CategoryForm, LocationForm, EquipmentForm, UnitForm, UserForm
        from operations.forms import MovementForm, MalfunctionForm, RepairForm, IssueForm, IssueItemForm, ReturnForm, InventoryForm
        for form_class in [CategoryForm, LocationForm, EquipmentForm, UnitForm, UserForm, MovementForm, MalfunctionForm, RepairForm, IssueForm, IssueItemForm, ReturnForm, InventoryForm]:
            for field in form_class().fields.values():
                with self.subTest(form=form_class.__name__, label=field.label):
                    self.assertIsNone(re.search(r'[A-Za-z]', str(field.label)))
    def test_multi_issue_rollback(self):
        self.receipt()
        entries = [{'equipment': self.equipment, 'location': self.location, 'quantity': 3}, {'equipment': self.equipment, 'location': self.location, 'quantity': 8}]
        with self.assertRaises(ValidationError): create_issue(recipient='Студент', group='', due_at=None, responsible=self.admin, author=self.admin, note='', entries=entries)
        self.assertEqual(self.balance(), 10)
        self.assertFalse(IssueItem.objects.exists())
    def test_inventory_snapshot_keeps_original_values(self):
        self.receipt(); check = start_inventory(name='Снимок', comment='', user=self.admin)
        item = check.items.get(equipment=self.equipment)
        self.receipt(4)
        item.refresh_from_db()
        self.assertEqual(item.expected_quantity, 10)
    def test_operator_cannot_restore_condition(self):
        self.receipt()
        register_malfunction(equipment=self.equipment, unit=None, location=self.location, quantity=1, description='Поломка', discovered_by='Тест', user=self.operator)
        with self.assertRaises(ValidationError):
            move_stock(equipment=self.equipment, kind='condition', quantity=1, user=self.operator, reason='Без ремонта', source_location=self.location, destination_location=self.location, source_condition='broken', destination_condition='good')
    def test_issued_unit_cannot_move(self):
        unit = create_unit(equipment=self.unit_equipment, code='ROB-ARD-0002', location=self.location, condition='good', received_at=timezone.localdate(), user=self.admin)
        create_issue(recipient='Студент', group='', due_at=None, responsible=self.admin, author=self.admin, note='', entries=[{'equipment': self.unit_equipment, 'unit': unit, 'location': self.location, 'quantity': 1}])
        with self.assertRaises(ValidationError):
            move_stock(equipment=self.unit_equipment, unit=unit, kind='writeoff', quantity=1, user=self.admin, reason='Пока выдан', source_location=self.location, source_condition='good')
