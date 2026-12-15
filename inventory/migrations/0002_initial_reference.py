from django.db import migrations

CATEGORIES = ['Микроконтроллерные платы', 'Датчики расстояния', 'Датчики окружающей среды', 'Датчики движения и положения', 'Датчики освещённости', 'Исполнительные устройства', 'Драйверы двигателей', 'Индикация и отображение', 'Световые и звуковые компоненты', 'Электронные компоненты', 'Коммутационные элементы', 'Макетные платы и соединения', 'Провода', 'Источники питания', 'Беспроводные модули', 'Робототехнические платформы', 'Инструменты', 'Компьютерное оборудование', 'Прочее']

def seed(apps, schema_editor):
    Category = apps.get_model('inventory', 'Category')
    Group = apps.get_model('auth', 'Group')
    for name in CATEGORIES: Category.objects.get_or_create(name=name)
    for name in ['Администратор', 'Оператор']: Group.objects.get_or_create(name=name)

class Migration(migrations.Migration):
    dependencies = [('inventory', '0001_initial'), ('auth', '0012_alter_user_first_name_max_length')]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
