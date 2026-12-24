from framework.common.exception import ErrorCode, error_code


@error_code
class ErrorCodeConstants:
    CUSTOMER_NOT_EXISTS = ErrorCode(
        code=1_004_001_000, description="档案不存在", message_key="crm.customer_not_exists"
    )
    VERSION_CONFLICT = ErrorCode(
        code=1_004_001_001,
        description="档案已更新，请刷新后重试",
        message_key="crm.version_conflict",
    )
    ALREADY_CONVERTED = ErrorCode(
        code=1_004_001_002, description="该线索已转为客户", message_key="crm.already_converted"
    )
    CONTACT_NOT_EXISTS = ErrorCode(
        code=1_004_001_003,
        description="该档案下不存在此联系人",
        message_key="crm.contact_not_exists",
    )
    CUSTOMER_REQUIRED = ErrorCode(
        code=1_004_001_004, description="请先将线索转为客户", message_key="crm.customer_required"
    )
    ENTRY_CONFLICT = ErrorCode(
        code=1_004_001_005,
        description="登记单号已被另一笔款项使用",
        message_key="crm.entry_conflict",
    )
    RECEIVABLE_NOT_EXISTS = ErrorCode(
        code=1_004_001_006, description="应收款不存在", message_key="crm.receivable_not_exists"
    )
    STATE_CONFLICT = ErrorCode(
        code=1_004_001_007,
        description="该笔应收款已关闭，不能更改结果",
        message_key="crm.state_conflict",
    )
    RULE_INVALID = ErrorCode(
        code=1_004_002_000,
        description="审批规则缺失或无效，请检查审批设置",
        message_key="crm.bpm.rule_invalid",
    )
    RULE_CHANGED = ErrorCode(
        code=1_004_002_001,
        description="审批规则已变更，请刷新后重新确认",
        message_key="crm.bpm.rule_changed",
    )
    PARTICIPANT_INVALID = ErrorCode(
        code=1_004_002_002,
        description="审批或抄送人员不可用，请检查分组、权限和可见范围",
        message_key="crm.bpm.participant_invalid",
    )
    SELF_APPROVAL = ErrorCode(
        code=1_004_002_003,
        description="发起人不能审批自己的申请",
        message_key="crm.bpm.self_approval",
    )
    ALREADY_RUNNING = ErrorCode(
        code=1_004_002_004,
        description="该笔应收款正在审批中",
        message_key="crm.bpm.already_running",
    )
    REQUEST_CONFLICT = ErrorCode(
        code=1_004_002_005,
        description="请求标识已绑定其他应收款或规则版本",
        message_key="crm.bpm.request_conflict",
    )
    REQUEST_USED = ErrorCode(
        code=1_004_002_006,
        description="本次申请已结束，请查看原申请",
        message_key="crm.bpm.request_used",
    )
    NOT_VISIBLE = ErrorCode(
        code=1_004_002_007, description="审批记录不存在或不可见", message_key="crm.bpm.not_visible"
    )
    TASK_CLOSED = ErrorCode(
        code=1_004_002_008, description="任务已失效，请刷新待办", message_key="crm.bpm.task_closed"
    )
    WITHDRAW_DENIED = ErrorCode(
        code=1_004_002_009,
        description="申请已处理或已结束，无法撤回",
        message_key="crm.bpm.withdraw_denied",
    )
    RECEIVABLE_CHANGED = ErrorCode(
        code=1_004_002_010,
        description="应收款已变化，请核对原单",
        message_key="crm.bpm.receivable_changed",
    )
    AUTH_CHANGED = ErrorCode(
        code=1_004_002_011, description="授权已变化，请刷新权限", message_key="crm.bpm.auth_changed"
    )
    TERMINATE_DENIED = ErrorCode(
        code=1_004_002_012,
        description="不满足终止失效申请的条件",
        message_key="crm.bpm.terminate_denied",
    )
