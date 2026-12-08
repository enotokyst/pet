-- PresentAI PostgreSQL schema
-- Можно выполнить вручную в pgAdmin 4 -> Query Tool.
-- Предпочтительный способ: python scripts/prepare_database.py

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'USER',
    status VARCHAR(20) NOT NULL DEFAULT 'NEW',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    premium_expiry TIMESTAMPTZ NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT ck_users_role CHECK (role IN ('USER', 'PREMIUM', 'ADMIN', 'SUPERADMIN')),
    CONSTRAINT ck_users_status CHECK (status IN ('NEW', 'CONFIRMED', 'BLOCKED', 'DELETED'))
);

CREATE INDEX IF NOT EXISTS ix_users_email ON users(email);

CREATE TABLE IF NOT EXISTS presentations (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    style VARCHAR(50) NOT NULL DEFAULT 'minimal',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pptx_path VARCHAR(500) NULL,
    source_docx_path VARCHAR(500) NULL,
    source_docx_images_json TEXT NOT NULL DEFAULT '[]',
    CONSTRAINT ck_presentations_status CHECK (status IN ('DRAFT', 'GENERATING', 'READY', 'DELETED'))
);

CREATE INDEX IF NOT EXISTS ix_presentations_user_id ON presentations(user_id);
CREATE INDEX IF NOT EXISTS ix_presentations_updated_at ON presentations(updated_at DESC);

CREATE TABLE IF NOT EXISTS layouts (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    structure_json TEXT NOT NULL DEFAULT '{}',
    owner_id INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
    is_public BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS ix_layouts_owner_id ON layouts(owner_id);

CREATE TABLE IF NOT EXISTS slides (
    id SERIAL PRIMARY KEY,
    presentation_id INTEGER NOT NULL REFERENCES presentations(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    title VARCHAR(255) NOT NULL DEFAULT '',
    text_content TEXT NOT NULL DEFAULT '',
    image_path VARCHAR(500) NULL,
    layout_name VARCHAR(100) NOT NULL DEFAULT 'title_content',
    image_source_mode VARCHAR(20) NOT NULL DEFAULT 'NONE',
    CONSTRAINT ck_slides_image_source CHECK (image_source_mode IN ('NONE', 'BING', 'GENERATED', 'DOCX')),
    CONSTRAINT uq_slides_presentation_position UNIQUE (presentation_id, position)
);

CREATE INDEX IF NOT EXISTS ix_slides_presentation_id ON slides(presentation_id);

CREATE TABLE IF NOT EXISTS images (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    prompt TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'READY',
    url VARCHAR(500) NOT NULL,
    used_in_slide_id INTEGER NULL REFERENCES slides(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_images_status CHECK (status IN ('GENERATING', 'READY', 'REJECTED', 'DELETED'))
);

CREATE INDEX IF NOT EXISTS ix_images_user_id ON images(user_id);
CREATE INDEX IF NOT EXISTS ix_images_used_in_slide_id ON images(used_in_slide_id);

CREATE TABLE IF NOT EXISTS admin_logs (
    id SERIAL PRIMARY KEY,
    admin_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_type VARCHAR(50) NOT NULL,
    target_id INTEGER NULL,
    message TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_admin_logs_admin_id ON admin_logs(admin_id);
CREATE INDEX IF NOT EXISTS ix_admin_logs_timestamp ON admin_logs(timestamp DESC);

-- Non-destructive additions for layered slide designs and user tag formatting.
CREATE TABLE IF NOT EXISTS slide_designs (
    slide_id INTEGER PRIMARY KEY REFERENCES slides(id) ON DELETE CASCADE,
    document_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS designer_preferences (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    tag_styles_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS layout_uses (
    layout_id INTEGER NOT NULL REFERENCES layouts(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (layout_id, user_id)
);

ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role;
ALTER TABLE users ADD CONSTRAINT ck_users_role CHECK (role IN ('USER', 'PREMIUM', 'ADMIN', 'SUPERADMIN'));
