# Диаграммы проекта

Ниже — текстовые Mermaid-диаграммы, которые можно вставить в diagrams.net, Mermaid Live Editor или документацию.

## AS IS
```mermaid
flowchart LR
A[Пользователь получает исходный текст] --> B[Сам выделяет структуру]
B --> C[Вручную ищет изображения]
C --> D[Вручную создаёт слайды]
D --> E[Настраивает оформление]
E --> F[Сохраняет PPTX]
```

## TO BE
```mermaid
flowchart LR
A[Текст или DOCX] --> B[Веб-приложение]
B --> C{Роль}
C -->|USER| D[Ручная структура и стандартные стили]
C -->|PREMIUM| E[Автоструктурирование и генерация изображений]
D --> F[Редактор слайдов]
E --> F
F --> G[Экспорт PPTX]
G --> H[История презентаций]
```

## Use Case
```mermaid
flowchart TB
U[Обычный пользователь] --> R1[Регистрация / авторизация]
U --> R2[Загрузка DOCX]
U --> R3[Редактирование слайдов]
U --> R4[Экспорт PPTX]
P[Premium] --> R1
P --> AI1[Автоструктурирование]
P --> AI2[Генерация изображений]
P --> R3
P --> R4
A[Администратор] --> A1[Подтверждение пользователей]
A --> A2[Управление ролями]
A --> A3[Блокировка]
A --> A4[Просмотр журнала]
```

## Sequence: Premium generation
```mermaid
sequenceDiagram
actor User as Premium-пользователь
participant UI
participant API as FastAPI Backend
participant Text as Text service
participant Image as Image service
participant PPTX as python-pptx
User->>UI: Тема / DOCX
UI->>API: Данные проекта
API->>Text: Структурировать текст
Text-->>API: Заголовки и содержание
API->>Image: Промпты изображений
Image-->>API: Изображения
API->>PPTX: Слайды + стиль + изображения
PPTX-->>API: .pptx
API-->>UI: Готовый файл
```

## State: User
```mermaid
stateDiagram-v2
[*] --> New: регистрация
New --> Confirmed: подтверждение
Confirmed --> Premium: назначение Premium
Premium --> Confirmed: возврат роли
Confirmed --> Blocked: блокировка
Premium --> Blocked: блокировка
Blocked --> Confirmed: разблокировка
Confirmed --> Deleted: деактивация
Premium --> Deleted: деактивация
```

## ER
```mermaid
erDiagram
USER ||--o{ PRESENTATION : owns
PRESENTATION ||--o{ SLIDE : contains
USER ||--o{ IMAGE : generates
SLIDE o|--o| IMAGE : uses
USER ||--o{ LAYOUT : owns
USER ||--o{ ADMIN_LOG : creates
USER {
  int id PK
  string email
  string password_hash
  string role
  string status
}
PRESENTATION {
  int id PK
  int user_id FK
  string title
  string status
  string style
  string pptx_path
}
SLIDE {
  int id PK
  int presentation_id FK
  int position
  string title
  text text_content
  string image_path
}
IMAGE {
  int id PK
  int user_id FK
  text prompt
  string status
  string url
}
```
