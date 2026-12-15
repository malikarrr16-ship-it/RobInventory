# Резервное копирование PostgreSQL

Делайте копию еженедельно и перед крупными изменениями. Храните файл отдельно от рабочей базы и компьютера приложения. Используйте установленный с PostgreSQL `pg_dump`:

```powershell
pg_dump -h localhost -U roboinventory -Fc -f C:\backup\roboinventory.dump roboinventory
```

Пароль вводится интерактивно или передаётся через защищённое окружение; не добавляйте его в команду или репозиторий. Проверяйте размер файла и срок хранения копий.

Проверка восстановления на отдельной пустой БД:

```powershell
createdb -h localhost -U roboinventory roboinventory_restore_test
pg_restore -h localhost -U roboinventory -d roboinventory_restore_test C:\backup\roboinventory.dump
psql -h localhost -U roboinventory -d roboinventory_restore_test -c "SELECT COUNT(*) FROM inventory_equipmenttype;"
```

Для восстановления рабочей базы сначала остановите приложение и сохраните текущую базу отдельной копией. Затем создайте пустую БД и выполните `pg_restore` аналогично тестовому примеру. После восстановления проверьте вход, карточки и остатки. Не восстанавливайте копию поверх работающей БД.
