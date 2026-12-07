# ER-диаграмма RoboInventory

Файлы `ER_каталог_и_остатки.png` и `ER_операции.png` показывают сущности и основные поля. Ниже — полная карта внешних ключей и кратностей. `1 → 0..N` означает: запись слева может иметь ноль или много дочерних записей. `0..1` у дочерней записи означает nullable FK. Все PK — `bigint`, если не указано иначе.

```mermaid
erDiagram
    User ||--o{ EquipmentType : created_by
    User o|--o{ AuditLog : user
    User ||--o{ StockMovement : author
    User ||--o{ Malfunction : author
    User ||--o{ Repair : responsible
    User ||--o{ Issue : author
    User ||--o{ Issue : responsible
    User ||--o{ InventoryCheck : author
    Category ||--o{ EquipmentType : category
    Location o|--o{ Location : parent
    Location o|--o{ EquipmentType : default_location
    Location o|--o{ EquipmentUnit : location
    Location ||--o{ StockBalance : location
    Location o|--o{ StockMovement : source_location
    Location o|--o{ StockMovement : destination_location
    Location o|--o{ Malfunction : location
    Location ||--o{ IssueItem : source_location
    Location o|--o{ InventoryCheckItem : location
    EquipmentType ||--o{ EquipmentUnit : equipment
    EquipmentType ||--o{ StockBalance : equipment
    EquipmentType ||--o{ StockMovement : equipment
    EquipmentType ||--o{ Malfunction : equipment
    EquipmentType ||--o{ IssueItem : equipment
    EquipmentType ||--o{ InventoryCheckItem : equipment
    EquipmentUnit o|--o{ StockMovement : unit
    EquipmentUnit o|--o{ Malfunction : unit
    EquipmentUnit o|--o{ IssueItem : unit
    EquipmentUnit o|--o{ InventoryCheckItem : unit
    Malfunction ||--o{ Repair : malfunction
    Issue ||--o{ IssueItem : issue
    InventoryCheck ||--o{ InventoryCheckItem : inventory_check

    User {
        bigint id PK
        string username UK
    }
    Category {
        bigint id PK
        string name UK
        bool active
    }
    Location {
        bigint id PK
        bigint parent_id FK
        string name
        bool active
    }
    EquipmentType {
        bigint id PK
        bigint category_id FK
        bigint default_location_id FK
        bigint created_by_id FK
        string mode
        int min_stock
        bool active
    }
    EquipmentUnit {
        bigint id PK
        bigint equipment_id FK
        bigint location_id FK
        string code UK
        string condition
    }
    StockBalance {
        bigint id PK
        bigint equipment_id FK
        bigint location_id FK
        string condition
        int quantity
    }
    AuditLog {
        bigint id PK
        bigint user_id FK
        string action
        datetime created_at
    }
    StockMovement {
        bigint id PK
        bigint equipment_id FK
        bigint unit_id FK
        bigint source_location_id FK
        bigint destination_location_id FK
        bigint author_id FK
        int quantity
    }
    Malfunction {
        bigint id PK
        bigint equipment_id FK
        bigint unit_id FK
        bigint location_id FK
        bigint author_id FK
        int quantity
    }
    Repair {
        bigint id PK
        bigint malfunction_id FK
        bigint responsible_id FK
    }
    Issue {
        bigint id PK
        bigint author_id FK
        bigint responsible_id FK
        string recipient
        string status
    }
    IssueItem {
        bigint id PK
        bigint issue_id FK
        bigint equipment_id FK
        bigint unit_id FK
        bigint source_location_id FK
        int quantity
        int returned_quantity
        json returned_by_condition
    }
    InventoryCheck {
        bigint id PK
        bigint author_id FK
        string name
        string status
    }
    InventoryCheckItem {
        bigint id PK
        bigint inventory_check_id FK
        bigint equipment_id FK
        bigint unit_id FK
        bigint location_id FK
        int expected_quantity
        int actual_quantity
    }
```

`InventoryCheckItem` дополнительно хранит текстовый снимок названия, модели, категории, места, единицы измерения, кода и серийного номера, режима учёта и данных о выдаче. Позднейшее изменение исходной карточки не меняет эти поля.

Ограничения БД: уникальны `StockBalance(equipment, location, condition)`, `EquipmentUnit.code`, имя корневого места и пара `(parent, name)` дочернего места; `quantity > 0` у движений и выдач; `returned_quantity <= quantity`; у одного экземпляра только одна открытая строка выдачи. Для количественной позиции состояние и место входят в ключ текущего остатка.

Правила учёта: поступление увеличивает остаток, выдача уменьшает доступное количество и создаёт невозвращённую позицию `IssueItem`, возврат возвращает количество в выбранном состоянии. Перемещение и смена состояния вычитают из исходной ячейки и добавляют в конечную. Списание выводит оборудование из доступного остатка. Минимальный остаток предупреждает, но не запрещает выдачу. Для поштучного режима доступность определяется отдельным экземпляром с уникальным кодом и отсутствием открытой выдачи. Завершение инвентаризации показывает расхождение «факт − учёт», не изменяя остаток: исправление оформляют отдельной корректировкой с причиной.
