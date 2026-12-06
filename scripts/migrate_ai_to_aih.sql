-- Migrate một DB đã cài bộ cũ ai_agent / ai_sale / ai_account / ai_purchase / ai_stock sang tên mới
-- aih_agent / aih_agent_sale / aih_agent_account / aih_agent_purchase / aih_agent_stock, GIỮ dữ liệu
-- (provider + API key, agent, kênh chat, invocation, log).
--
-- Lý do đổi tên: Odoo 19 Enterprise có module `ai_account`, và module `ai` khai báo trên discuss.channel
-- đúng field `ai_agent_id` (→ ai.agent) + channel_type 'ai_chat'.
--
-- Cách dùng (CHỤP DB TRƯỚC):
--   1. Gỡ thư mục ai_* cũ khỏi addons_path, đặt thư mục aih_* mới vào.
--   2. psql -v ON_ERROR_STOP=1 -d <db> -f migrate_ai_to_aih.sql
--   3. odoo -d <db> -u aih_agent[,aih_agent_sale,...] --stop-after-init   (chỉ những module đã cài)
--   4. Restart Odoo.
-- Chạy lại lần hai không làm gì (mọi câu lệnh lọc theo tên cũ).
BEGIN;

CREATE TEMP TABLE _aih_map(old text PRIMARY KEY, new text NOT NULL) ON COMMIT DROP;
INSERT INTO _aih_map VALUES
    ('ai_agent', 'aih_agent'),
    ('ai_sale', 'aih_agent_sale'),
    ('ai_account', 'aih_agent_account'),
    ('ai_purchase', 'aih_agent_purchase'),
    ('ai_stock', 'aih_agent_stock');

-- Chặn nhầm DB Enterprise có ai_account CHÍNH HÃNG (của Odoo): bản đó không phụ thuộc ai_agent.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM ir_module_module m
               WHERE m.name = 'ai_account' AND m.state <> 'uninstalled'
                 AND NOT EXISTS (SELECT 1 FROM ir_module_module_dependency d
                                 WHERE d.module_id = m.id AND d.name = 'ai_agent')) THEN
        RAISE EXCEPTION 'ai_account ở DB này không phải module của bộ AI Agent Hub — dừng.';
    END IF;
END $$;

-- 1. Module, phụ thuộc, xmlid
UPDATE ir_module_module m SET name = x.new FROM _aih_map x WHERE m.name = x.old;
UPDATE ir_module_module_dependency d SET name = x.new FROM _aih_map x WHERE d.name = x.old;
UPDATE ir_model_data d SET module = x.new FROM _aih_map x WHERE d.module = x.old;
UPDATE ir_model_data d SET name = 'module_' || x.new
  FROM _aih_map x WHERE d.module = 'base' AND d.model = 'ir.module.module' AND d.name = 'module_' || x.old;

-- 2. Field của ta trên discuss.channel
CREATE TEMP TABLE _aih_fields(old text PRIMARY KEY, new text NOT NULL, stored bool NOT NULL) ON COMMIT DROP;
INSERT INTO _aih_fields VALUES
    ('ai_agent_id', 'aih_agent_id', true),
    ('ai_context_summary', 'aih_context_summary', true),
    ('ai_compaction_watermark_id', 'aih_compaction_watermark_id', true),
    ('ai_total_tokens', 'aih_total_tokens', true),
    ('ai_max_context_tokens', 'aih_max_context_tokens', false);

DO $$
DECLARE f record; r record;
BEGIN
    FOR f IN SELECT * FROM _aih_fields WHERE stored LOOP
        IF EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_name = 'discuss_channel' AND column_name = f.old) THEN
            EXECUTE format('ALTER TABLE discuss_channel RENAME COLUMN %I TO %I', f.old, f.new);
        END IF;
        -- index + ràng buộc mang tên cột cũ: đổi theo, nếu không -u sẽ tạo bản trùng
        FOR r IN SELECT indexname AS n FROM pg_indexes
                 WHERE tablename = 'discuss_channel' AND indexname LIKE '%\_\_' || f.old || '\_%' LOOP
            EXECUTE format('ALTER INDEX %I RENAME TO %I', r.n, replace(r.n, '__' || f.old || '_', '__' || f.new || '_'));
        END LOOP;
        FOR r IN SELECT conname AS n FROM pg_constraint
                 WHERE conrelid = 'discuss_channel'::regclass AND conname LIKE 'discuss\_channel\_' || f.old || '\_%' LOOP
            EXECUTE format('ALTER TABLE discuss_channel RENAME CONSTRAINT %I TO %I',
                           r.n, replace(r.n, 'discuss_channel_' || f.old || '_', 'discuss_channel_' || f.new || '_'));
            UPDATE ir_model_constraint SET name = replace(name, 'discuss_channel_' || f.old || '_', 'discuss_channel_' || f.new || '_')
             WHERE name = r.n;
        END LOOP;
    END LOOP;
END $$;

UPDATE ir_model_fields fl SET name = f.new FROM _aih_fields f WHERE fl.model = 'discuss.channel' AND fl.name = f.old;
UPDATE ir_model_data d SET name = 'field_discuss_channel__' || f.new
  FROM _aih_fields f WHERE d.model = 'ir.model.fields' AND d.name = 'field_discuss_channel__' || f.old;

-- 3. Loại kênh 'ai_chat' → 'aih_chat'
UPDATE discuss_channel SET channel_type = 'aih_chat' WHERE channel_type = 'ai_chat';
UPDATE ir_model_fields_selection s SET value = 'aih_chat'
  FROM ir_model_fields fl WHERE s.field_id = fl.id AND fl.model = 'discuss.channel' AND fl.name = 'channel_type' AND s.value = 'ai_chat';
UPDATE ir_model_data SET name = 'selection__discuss_channel__channel_type__aih_chat'
 WHERE model = 'ir.model.fields.selection' AND name = 'selection__discuss_channel__channel_type__ai_chat';

-- 4. Tham số cấu hình
UPDATE ir_config_parameter SET key = 'aih_agent.' || substr(key, length('ai_agent.') + 1)
 WHERE key LIKE 'ai\_agent.%';

COMMIT;
