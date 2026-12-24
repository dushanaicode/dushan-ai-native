"""七库测试和开发库漂移检查共用，独立核对 Docker 的发布顺序。"""

from pathlib import Path

TABLE_COUNTS = {
    "system": 33,
    "infra": 18,
    "member": 15,
    "crm": 8,
    "im": 8,
    "pay": 9,
    "product": 8,
    "trade": 3,
    "ai": 7,
}
# 全量装表不代表启用 AI。默认部署无需主密钥。
DEFAULT_MODULES = ("framework", *(name for name in TABLE_COUNTS if name != "ai"))
RELEASE_SQL_FILES = (
    "system/00_module_system.sql",
    "system/01_system_data.sql",
    "system/02_system_dict_data.sql",
    "system/03_system_menu_data_system.sql",
    "infra/00_module_infra.sql",
    "infra/01_infra_data.sql",
    "infra/02_system_menu_data_infra.sql",
    "infra/03_infra_mq_data.sql",
    "member/00_module_member.sql",
    "member/01_member_data.sql",
    "member/02_system_dict_data_member.sql",
    "member/03_system_menu_data_member.sql",
    "crm/00_module_crm.sql",
    "crm/01_bpm_data.sql",
    "crm/02_system_dict_data_bpm.sql",
    "crm/03_system_menu_data_crm.sql",
    "im/00_module_im.sql",
    "im/01_im_data.sql",
    "im/03_system_menu_data_im.sql",
    "pay/00_module_pay.sql",
    "pay/01_pay_data.sql",
    "pay/03_system_menu_data_pay.sql",
    "product/00_module_product.sql",
    "product/03_system_menu_data_product.sql",
    "trade/00_module_trade.sql",
    "trade/01_trade_data.sql",
    "ai/00_module_ai.sql",
    "ai/01_ai_data.sql",
    "ai/02_system_dict_data_ai.sql",
    "ai/03_system_menu_data_ai.sql",
)


def resolve_release_sql_files(sql_root: Path) -> list[Path]:
    """按清单顺序返回所有 SQL，缺件和额外模块均报错。"""
    files = [sql_root / relative for relative in RELEASE_SQL_FILES]
    for path in files:
        if not path.is_file():
            raise FileNotFoundError(f"缺少发布 SQL 文件：{path}")
    extra = sorted(set(sql_root.rglob("*.sql")) - set(files))
    if extra:
        raise ValueError(f"方言目录 {sql_root} 存在未登记 SQL：{extra}")
    return files
