{
    "name": "AI Agent Hub",
    "version": "19.0.9.0.0",
    "summary": "Configurable AI agents with ORM tools and Discuss chat (Community)",
    "category": "Productivity/AI",
    "license": "LGPL-3",
    "author": "TT99",
    "depends": ["base", "mail", "web"],
    # pdfplumber/openpyxl/docx/pytesseract/pdf2image power document reading.
    # They are imported lazily — a missing one degrades to a friendly notice,
    # so they are intentionally NOT hard manifest requirements. OCR also needs
    # the system binaries `tesseract` (+ vie/eng lang) and `poppler`.
    "external_dependencies": {"python": ["markdown"]},
    "data": [
        "security/ai_agent_groups.xml",
        "security/ir.model.access.csv",
        "security/ai_agent_rules.xml",
        "data/ir_config_parameter.xml",
        "data/ir_cron.xml",
        "data/aih_provider_data.xml",
        "data/aih_agent_data.xml",
        "data/aih_agent_avatar_data.xml",
        "views/aih_provider_views.xml",
        "views/aih_agent_views.xml",
        "views/aih_tool_invocation_views.xml",
        "views/aih_usage_log_views.xml",
        "views/aih_knowledge_views.xml",
        "views/aih_search_engine_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": ["ai_agent/static/src/**/*"],
    },
    "application": True,
    "installable": True,
}
