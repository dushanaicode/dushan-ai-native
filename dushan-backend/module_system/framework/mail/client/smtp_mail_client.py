import codecs
import re
from collections.abc import Sequence
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY

import aiosmtplib
from loguru import logger

from framework.common.exception import ConfigurationException, IllegalArgumentException
from framework.starter_mq.public import MessageResultUnknown
from module_system.framework.mail.model.mail_account import MailAccount
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryRequestStartedCallback,
)
from module_system.framework.notification.delivery.delivery_cancelled import DeliveryCancelled
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.delivery.delivery_uncertain_failure import (
    DeliveryUncertainFailure,
)

_HEADER_LABELS = {
    "sender": "发件人邮箱地址",
    "recipient": "收件人邮箱地址",
    "cc": "抄送邮箱地址",
    "bcc": "密送邮箱地址",
    "sender_name": "发件人显示名",
    "subject": "邮件标题",
}


class SmtpMailClient:
    """封装邮件消息构建、SMTP 发送与异常归类。"""

    _ALLOWED_LOG_STAGES: frozenset[str] = frozenset(
        {"connect", "mail_from", "rcpt_to", "request_started", "data", "send"}
    )

    @classmethod
    def _reject_header_control_chars(cls, value: str, field: str) -> None:
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise IllegalArgumentException(
                msg=f"{_HEADER_LABELS[field]}不能包含换行或控制字符",
                message_key=f"system.mail_send.{field}_control_chars",
            )

    @classmethod
    def _validate_addr_spec(cls, value: object, field: str) -> str:
        if not isinstance(value, str):
            raise IllegalArgumentException(
                msg=f"{_HEADER_LABELS[field]}不能为空",
                message_key=f"system.mail_send.{field}_required",
            )
        cls._reject_header_control_chars(value, field)
        normalized = value.strip()
        if not normalized:
            raise IllegalArgumentException(
                msg=f"{_HEADER_LABELS[field]}不能为空",
                message_key=f"system.mail_send.{field}_required",
            )
        try:
            address = Address(addr_spec=normalized)
        except (IndexError, TypeError, ValueError, MessageError) as error:
            raise IllegalArgumentException(
                msg=f"{_HEADER_LABELS[field]}格式无效",
                message_key=f"system.mail_send.{field}_invalid",
            ) from error
        if not address.username or not address.domain or address.addr_spec != normalized:
            raise IllegalArgumentException(
                msg=f"{_HEADER_LABELS[field]}格式无效",
                message_key=f"system.mail_send.{field}_invalid",
            )
        return normalized

    @classmethod
    def validate_sender_and_subject(
        cls,
        *,
        from_address: str | None,
        display_name: str | None,
        subject: str,
    ) -> tuple[str, str]:
        """校验发件人、显示名和邮件标题在构造邮件头前合法，返回归一化发件人与显示名。"""
        normalized_from = cls._validate_addr_spec(from_address, "sender")
        if display_name is None:
            normalized_name = ""
        else:
            if not isinstance(display_name, str):
                raise IllegalArgumentException(
                    msg="发件人显示名格式无效", message_key="system.mail_send.sender_name_invalid"
                )
            cls._reject_header_control_chars(display_name, "sender_name")
            normalized_name = display_name.strip()
        if not isinstance(subject, str):
            raise IllegalArgumentException(
                msg="邮件标题不能为空", message_key="system.mail_send.subject_required"
            )
        cls._reject_header_control_chars(subject, "subject")
        if not subject.strip():
            raise IllegalArgumentException(
                msg="邮件标题不能为空", message_key="system.mail_send.subject_required"
            )
        probe = EmailMessage()
        try:
            probe["From"] = Address(display_name=normalized_name, addr_spec=normalized_from)
            probe["Subject"] = subject
        except (IndexError, TypeError, ValueError, MessageError) as error:
            raise IllegalArgumentException(
                msg="邮件头格式无效", message_key="system.mail_send.headers_invalid"
            ) from error
        return normalized_from, normalized_name

    @classmethod
    def validate_message_headers(
        cls,
        *,
        from_address: str | None,
        display_name: str | None,
        to_emails: Sequence[str],
        cc_emails: Sequence[str] | None,
        bcc_emails: Sequence[str] | None,
        subject: str,
    ) -> tuple[str, str, list[str], list[str] | None, list[str] | None]:
        """在入队或外发前完整校验邮件头部并返回归一化后的地址与显示名。"""
        normalized_from, normalized_name = cls.validate_sender_and_subject(
            from_address=from_address,
            display_name=display_name,
            subject=subject,
        )
        if not to_emails:
            raise IllegalArgumentException(
                msg="收件人邮箱列表不能为空", message_key="system.mail_send.recipients_required"
            )
        validated_to = [cls._validate_addr_spec(mail, "recipient") for mail in to_emails]
        validated_cc = (
            None
            if cc_emails is None
            else [cls._validate_addr_spec(mail, "cc") for mail in cc_emails]
        )
        validated_bcc = (
            None
            if bcc_emails is None
            else [cls._validate_addr_spec(mail, "bcc") for mail in bcc_emails]
        )
        probe = EmailMessage()
        try:
            probe["To"] = ", ".join(validated_to)
            if validated_cc:
                probe["Cc"] = ", ".join(validated_cc)
        except (IndexError, TypeError, ValueError, MessageError) as error:
            raise IllegalArgumentException(
                msg="收件人邮件头格式无效", message_key="system.mail_send.recipient_header_invalid"
            ) from error
        return normalized_from, normalized_name, validated_to, validated_cc, validated_bcc

    @classmethod
    def validate_mail_account(cls, mail_account: MailAccount) -> str:
        """校验 SMTP 主机、端口、发件人与编码配置，缺项或非法直接报配置错误。"""
        if not isinstance(mail_account.host, str) or not mail_account.host.strip():
            raise ConfigurationException(msg="SMTP 服务器主机未配置")
        if type(mail_account.port) is not int or not (1 <= mail_account.port <= 65535):
            raise ConfigurationException(msg="SMTP 服务器端口配置无效")
        if not isinstance(mail_account.from_address, str) or not mail_account.from_address.strip():
            raise ConfigurationException(msg="SMTP 发件人地址未配置")
        if not isinstance(mail_account.charset, str) or not mail_account.charset.strip():
            raise ConfigurationException(msg="SMTP 字符编码未配置")
        charset = mail_account.charset.strip()
        try:
            codecs.lookup(charset)
        except LookupError as error:
            raise ConfigurationException(msg=f"SMTP 字符编码配置无效：{charset}") from error
        return charset

    @staticmethod
    async def send(
        mail_account: MailAccount,
        to_emails: list[str],
        subject: str,
        content: str,
        is_html: bool = False,
        *,
        on_request_started: DeliveryRequestStartedCallback,
    ) -> str | None:
        """发送单封邮件并返回邮件服务器消息编号。"""
        message, normalized_recipients = SmtpMailClient._build_message_with_recipients(
            mail_account, to_emails, None, None, subject, content, is_html
        )
        return await SmtpMailClient._send_message(
            mail_account,
            message,
            normalized_recipients,
            on_request_started,
            "SmtpMailClient.send",
        )

    @staticmethod
    async def send_multiple(
        mail_account: MailAccount,
        to_emails: list[str],
        cc_emails: list[str] | None,
        bcc_emails: list[str] | None,
        subject: str,
        content: str,
        is_html: bool = False,
        *,
        on_request_started: DeliveryRequestStartedCallback,
    ) -> str | None:
        """发送带抄送和密送收件人的邮件。"""
        message, normalized_recipients = SmtpMailClient._build_message_with_recipients(
            mail_account, to_emails, cc_emails, bcc_emails, subject, content, is_html
        )
        return await SmtpMailClient._send_message(
            mail_account,
            message,
            normalized_recipients,
            on_request_started,
            "SmtpMailClient.send_multiple",
        )

    @staticmethod
    def _build_message(
        mail_account: MailAccount,
        to_emails: list[str],
        cc_emails: list[str] | None,
        bcc_emails: list[str] | None,
        subject: str,
        content: str,
        is_html: bool,
    ) -> EmailMessage:
        """根据邮件账号和收件人信息构建标准邮件消息。"""
        message, _ = SmtpMailClient._build_message_with_recipients(
            mail_account, to_emails, cc_emails, bcc_emails, subject, content, is_html
        )
        return message

    @staticmethod
    def _build_message_with_recipients(
        mail_account: MailAccount,
        to_emails: list[str],
        cc_emails: list[str] | None,
        bcc_emails: list[str] | None,
        subject: str,
        content: str,
        is_html: bool,
    ) -> tuple[EmailMessage, list[str]]:
        """校验账号与邮件头，返回归一化邮件消息及信封收件人列表。"""
        charset = SmtpMailClient.validate_mail_account(mail_account)
        (
            normalized_from,
            normalized_name,
            normalized_to,
            normalized_cc,
            normalized_bcc,
        ) = SmtpMailClient.validate_message_headers(
            from_address=mail_account.from_address,
            display_name=mail_account.display_name,
            to_emails=to_emails,
            cc_emails=cc_emails,
            bcc_emails=bcc_emails,
            subject=subject,
        )
        message = EmailMessage()
        message["From"] = Address(display_name=normalized_name, addr_spec=normalized_from)
        message["To"] = ", ".join(normalized_to)
        if normalized_cc:
            message["Cc"] = ", ".join(normalized_cc)
        message["Subject"] = subject
        message.set_charset(charset)
        if is_html:
            message.add_alternative(content, subtype="html")
        else:
            message.set_content(content)
        cc_list = normalized_cc if normalized_cc is not None else []
        bcc_list = normalized_bcc if normalized_bcc is not None else []
        return message, normalized_to + cc_list + bcc_list

    @staticmethod
    async def _send_message(
        mail_account: MailAccount,
        message: EmailMessage,
        recipients: list[str],
        on_request_started: DeliveryRequestStartedCallback,
        operation_name: str,
    ) -> str | None:
        """在 SMTP DATA 前完成序列化、连接、认证和地址拒绝判定。"""
        from_address = SmtpMailClient._validate_addr_spec(mail_account.from_address, "sender")
        normalized_recipients = [
            SmtpMailClient._validate_addr_spec(recipient, "recipient") for recipient in recipients
        ]
        payload = message.as_bytes(policy=SMTP_POLICY)
        smtp = aiosmtplib.SMTP(
            hostname=mail_account.host,
            port=mail_account.port,
            username=mail_account.user,
            password=mail_account.password,
            use_tls=SmtpMailClient._use_implicit_tls(mail_account),
            start_tls=SmtpMailClient._use_explicit_starttls(mail_account),
            timeout=SmtpMailClient._resolve_timeout(mail_account),
        )
        request_started = False
        stage = "connect"
        try:
            await smtp.connect()
            stage = "mail_from"
            await smtp.mail(from_address)
            stage = "rcpt_to"
            for recipient in normalized_recipients:
                await smtp.rcpt(recipient)
            stage = "request_started"
            await on_request_started()
            request_started = True
            stage = "data"
            response = await smtp.data(payload)
            return SmtpMailClient._extract_message_id(response.message)
        except (DeliveryCancelled, MessageResultUnknown):
            raise
        except aiosmtplib.SMTPDataError as error:
            category, code = SmtpMailClient._log_send_exception(
                operation_name, mail_account, error, stage=stage
            )
            raise DeliveryDefiniteFailure(
                SmtpMailClient._format_diagnostic_summary(category, code, stage)
            ) from error
        except Exception as error:
            category, code = SmtpMailClient._log_send_exception(
                operation_name, mail_account, error, stage=stage
            )
            failure_type = DeliveryUncertainFailure if request_started else DeliveryDefiniteFailure
            raise failure_type(
                SmtpMailClient._format_diagnostic_summary(category, code, stage)
            ) from error
        finally:
            smtp.close()

    @staticmethod
    def _use_implicit_tls(mail_account: MailAccount) -> bool:
        """判断当前账号是否使用隐式 TLS 连接。"""
        if mail_account.port == 465:
            return True
        return mail_account.ssl_enable is True and (not mail_account.starttls_enable)

    @staticmethod
    def _use_explicit_starttls(mail_account: MailAccount) -> bool:
        """判断当前账号是否使用显式 STARTTLS 升级连接。"""
        return bool(mail_account.starttls_enable and mail_account.port != 465)

    @staticmethod
    def _resolve_timeout(mail_account: MailAccount) -> float:
        """解析 SMTP 发送超时时间。"""
        if mail_account.timeout and mail_account.timeout > 0:
            return float(mail_account.timeout / 1000)
        return 60.0

    @staticmethod
    def _extract_message_id(message_sent_str: str) -> str | None:
        """从 SMTP 返回文本中提取消息编号，未提供时返回空值。"""
        message_id_match = re.search(
            "(?:id=|as\\s|queued as\\s)([a-zA-Z0-9\\-._@<>]+)", message_sent_str, re.IGNORECASE
        )
        if message_id_match:
            return message_id_match.group(1)
        return None

    @staticmethod
    def _extract_smtp_code(exc: Exception) -> int | None:
        """提取约束在合法 RFC 5321 三位数区间内的 SMTP 响应码。"""
        if isinstance(exc, aiosmtplib.SMTPResponseException):
            code = exc.code
            if type(code) is int and 100 <= code <= 599:
                return code
        return None

    @staticmethod
    def _extract_recipients_refused_code(exc: aiosmtplib.SMTPRecipientsRefused) -> int | None:
        """从收件人拒绝列表中提取首个合法三位数 SMTP 响应码，不读取地址或正文。"""
        for recipient in exc.recipients:
            if isinstance(recipient, aiosmtplib.SMTPRecipientRefused):
                code = recipient.code
                if type(code) is int and 100 <= code <= 599:
                    return code
        return None

    @classmethod
    def _classify_send_exception(cls, exc: Exception) -> tuple[str, int | None]:
        """将 SMTP 发送异常映射为受控分类与约束响应码。"""
        if isinstance(exc, aiosmtplib.SMTPConnectError):
            return ("smtp_connect_error", cls._extract_smtp_code(exc))
        if isinstance(exc, aiosmtplib.SMTPHeloError):
            return ("smtp_helo_error", cls._extract_smtp_code(exc))
        if isinstance(exc, aiosmtplib.SMTPAuthenticationError):
            return ("smtp_auth_error", cls._extract_smtp_code(exc))
        if isinstance(exc, aiosmtplib.SMTPSenderRefused):
            return ("smtp_sender_refused", cls._extract_smtp_code(exc))
        if isinstance(exc, aiosmtplib.SMTPRecipientsRefused):
            return ("smtp_recipients_refused", cls._extract_recipients_refused_code(exc))
        if isinstance(exc, aiosmtplib.SMTPDataError):
            return ("smtp_data_error", cls._extract_smtp_code(exc))
        if isinstance(exc, aiosmtplib.SMTPResponseException):
            return ("smtp_response_error", cls._extract_smtp_code(exc))
        if isinstance(exc, (TimeoutError, aiosmtplib.SMTPTimeoutError)):
            return ("smtp_timeout", None)
        if isinstance(exc, ConnectionResetError):
            return ("connection_reset", None)
        if isinstance(exc, OSError):
            return ("socket_error", None)
        return ("unexpected_error", None)

    @classmethod
    def _format_diagnostic_summary(cls, category: str, code: int | None, stage: str) -> str:
        """生成仅含受控分类、阶段与约束响应码的诊断摘要。"""
        normalized_stage = stage if stage in cls._ALLOWED_LOG_STAGES else "unknown"
        if code is not None:
            return f"SMTP 发送失败（分类：{category}，阶段：{normalized_stage}，响应码：{code}）"
        return f"SMTP 发送失败（分类：{category}，阶段：{normalized_stage}）"

    @classmethod
    def _log_send_exception(
        cls,
        operation_name: str,
        mail_account: MailAccount,
        exc: Exception,
        *,
        stage: str = "send",
    ) -> tuple[str, int | None]:
        """按受控分类、约束响应码与阶段记录 SMTP 异常，禁止输出上游正文、地址、身份或收件人。"""
        del mail_account
        category, code = cls._classify_send_exception(exc)
        normalized_stage = stage if stage in cls._ALLOWED_LOG_STAGES else "unknown"
        code_label = str(code) if code is not None else "none"
        logger.error(
            "【{}】SMTP 发送失败, 分类={}, 阶段={}, 响应码={}",
            operation_name,
            category,
            normalized_stage,
            code_label,
        )
        return (category, code)
