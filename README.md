# odoo-ai-agent

AI agent cho Odoo 19 Community: agent cấu hình được, chat trong Discuss, tool ORM có thẻ xác nhận
trước khi ghi, cùng các module nghiệp vụ đăng ký tool qua `ToolRegistry`.

Mỗi phiên bản Odoo là một nhánh (`19.0`), và module nằm ở gốc nhánh.

| Module | Vai trò | Phụ thuộc chính |
|---|---|---|
| `aih_agent` | Lõi: provider, agent, chat engine, tool executor, thẻ xác nhận, RAG, web search | `mail`, `web` |
| `aih_agent_sale` | Tool bán hàng: tạo/xác nhận/huỷ đơn, gửi báo giá | `sale_management` |
| `aih_agent_account` | Tool kế toán: post hoá đơn, thanh toán, đảo bút toán | `account` |
| `aih_agent_purchase` | Tool mua hàng | `purchase` |
| `aih_agent_stock` | Tool kho | `stock` |

Thư viện Python bắt buộc: `markdown`. Đọc tài liệu (pdfplumber, openpyxl, python-docx, OCR) là tuỳ chọn.

## Chạy test

```bash
odoo-bin --addons-path=<odoo>/addons,<thư mục repo này> -d <db test> -u aih_agent \
  --test-enable --stop-after-init --test-tags=/aih_agent
```

Đừng để một bản `aih_agent` khác đứng trước repo này trong `addons_path`: khi trùng tên, Odoo lấy bản
đứng trước mà không báo lỗi.
