from framework.common.enums import BaseEnum

SOCIAL_TYPE_DISPLAY_NAMES: dict[int, str] = {
    10: "支付宝",
    20: "钉钉",
    30: "企业微信",
    31: "微信公众号",
    32: "微信开放平台",
    33: "微信小程序",
    34: "企业微信(V2)",
    40: "支付宝(证书)",
    41: "阿里云",
    42: "Apple",
    43: "百度",
    44: "CSDN",
    45: "钉钉(账号)",
    46: "钉钉(V2)",
    47: "Discord",
    48: "抖音",
    49: "饿了么",
    50: "飞书",
    51: "Gitee",
    52: "GitLab",
    53: "GitHub",
    54: "Google",
    55: "华为",
    56: "华为(V3)",
    57: "京东",
    58: "LinkedIn",
    59: "美团",
    60: "Microsoft",
    61: "QQ 小程序",
    62: "QQ",
    63: "Slack",
    64: "淘宝",
    65: "今日头条",
    66: "企业微信(自建应用)",
    67: "微博",
    68: "小米",
}


class SocialTypeEnum(BaseEnum):
    ALIPAY = (10, "ALIPAY")
    DINGTALK = (20, "DINGTALK")
    WECHAT_ENTERPRISE = (30, "WECHAT_ENTERPRISE")
    WECHAT_MP = (31, "WECHAT_MP")
    WECHAT_OPEN = (32, "WECHAT_OPEN")
    WECHAT_MINI_PROGRAM = (33, "WECHAT_MINI_PROGRAM")
    WECHAT_ENTERPRISE_V2 = (34, "WECHAT_ENTERPRISE_V2")
    ALIPAY_CERT = (40, "ALIPAY_CERT")
    ALIYUN = (41, "ALIYUN")
    APPLE = (42, "APPLE")
    BAIDU = (43, "BAIDU")
    CSDN = (44, "CSDN")
    DINGTALK_ACCOUNT = (45, "DINGTALK_ACCOUNT")
    DINGTALK_V2 = (46, "DINGTALK_V2")
    DISCORD = (47, "DISCORD")
    DOUYIN = (48, "DOUYIN")
    ELEME = (49, "ELEME")
    FEISHU = (50, "FEISHU")
    GITEE = (51, "GITEE")
    GITLAB = (52, "GITLAB")
    GITHUB = (53, "GITHUB")
    GOOGLE = (54, "GOOGLE")
    HUAWEI = (55, "HUAWEI")
    HUAWEI_V3 = (56, "HUAWEI_V3")
    JD = (57, "JD")
    LINKEDIN = (58, "LINKEDIN")
    MEITUAN = (59, "MEITUAN")
    MICROSOFT = (60, "MICROSOFT")
    QQ_MINI_PROGRAM = (61, "QQ_MINI_PROGRAM")
    QQ = (62, "QQ")
    SLACK = (63, "SLACK")
    TAOBAO = (64, "TAOBAO")
    TOUTIAO = (65, "TOUTIAO")
    WECHAT_ENTERPRISE_CORP_APP = (66, "WECHAT_ENTERPRISE_CORP_APP")
    WEIBO = (67, "WEIBO")
    MI = (68, "MI")

    @property
    def auth_source(self) -> str:
        return "WECHAT_ENTERPRISE_WEB" if self is self.WECHAT_ENTERPRISE_V2 else self.label

    @property
    def display_name(self) -> str:
        return SOCIAL_TYPE_DISPLAY_NAMES[self.code]
