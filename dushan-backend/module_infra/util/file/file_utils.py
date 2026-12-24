import hashlib
import os
import time
from urllib.parse import quote
from uuid import uuid4

from framework.common.exception import IllegalArgumentException
from module_infra.framework.file.core.utils.file_type_utils import FileTypeUtils


class FileUtils:
    """文件路径、名称、类型处理工具"""

    AVATAR_ORIGINAL_NAME_MAX_LENGTH: int = 128
    FILE_NAME_MAX_LENGTH: int = 255
    MAX_URL_LENGTH: int = 255
    DEFAULT_MAX_ENCODED_STORAGE_PATH_LENGTH: int = 160
    RANDOM_SUFFIX_LENGTH: int = 8

    @staticmethod
    def sanitize_original_name(
        name: str | None,
        fallback: str,
        max_length: int = AVATAR_ORIGINAL_NAME_MAX_LENGTH,
    ) -> str:
        """去掉路径分隔符和控制字符并截断到指定长度，清洗后为空时使用回退名称。"""
        if name is None:
            return fallback[:max_length]
        segments = [
            segment
            for segment in name.replace("\\", "/").split("/")
            if segment and segment not in {".", ".."}
        ]
        candidate = segments[-1] if segments else ""
        cleaned = "".join(ch for ch in candidate if ord(ch) >= 32 and ord(ch) != 127).strip()
        if not cleaned or cleaned in {".", ".."}:
            return fallback[:max_length]
        return cleaned[:max_length]

    @staticmethod
    def sanitize_file_name(name: str | None) -> str | None:
        """清洗上传文件名中存储键和下载响应头不接受的字符，保留原有可读部分。"""
        if not name:
            return None
        segments = [
            segment
            for segment in name.replace("\\", "/").split("/")
            if segment and segment not in {".", ".."}
        ]
        if not segments:
            return None
        without_controls = "".join(ch for ch in segments[-1] if ord(ch) >= 32 and ord(ch) != 127)
        if not without_controls.replace(":", "").strip():
            return None
        cleaned = without_controls.replace(":", "_")
        if cleaned in {".", ".."}:
            return None
        return cleaned

    @staticmethod
    def _truncate_to_encoded_length(text: str, max_encoded_length: int) -> str:
        """按 URL 编码后长度逐字符截断，避免截破多字节字符或超出长度预算。"""
        if max_encoded_length <= 0:
            return ""
        kept: list[str] = []
        used = 0
        for ch in text:
            ch_len = len(quote(ch, safe=""))
            if used + ch_len > max_encoded_length:
                break
            kept.append(ch)
            used += ch_len
        return "".join(kept)

    @staticmethod
    def generate_storage_path(
        original_name: str,
        directory: str | None = None,
        timestamp_suffix: bool = True,
        max_encoded_path_length: int = DEFAULT_MAX_ENCODED_STORAGE_PATH_LENGTH,
    ) -> str:
        """生成文件存储路径：清洗非法字符、补充随机成分，并按编码后长度截断可读主名。"""
        cleaned_name = FileUtils.sanitize_file_name(original_name)
        safe_name = cleaned_name if cleaned_name is not None else "file"

        clean_dir = directory.rstrip("/") if directory else ""
        dir_encoded_len = len(quote(clean_dir, safe="/")) + 1 if clean_dir else 0
        remaining = max_encoded_path_length - dir_encoded_len
        if remaining <= 0:
            raise IllegalArgumentException(
                msg="文件存储路径超过长度上限", message_key="infra.file.path_length"
            )

        main_name, ext_name = os.path.splitext(safe_name)
        ext_encoded_len = len(quote(ext_name, safe="")) if ext_name else 0

        if timestamp_suffix:
            random_hex = uuid4().hex[: FileUtils.RANDOM_SUFFIX_LENGTH]
            unique_token = f"{int(time.time() * 1000)}_{random_hex}"
            if ext_name and ext_encoded_len + len(unique_token) > remaining:
                ext_name = ""
                ext_encoded_len = 0
            stem_budget = remaining - ext_encoded_len - len(unique_token) - 1
            truncated_stem = (
                FileUtils._truncate_to_encoded_length(main_name, stem_budget)
                if stem_budget > 0 and main_name
                else ""
            )
            if truncated_stem:
                current_name = f"{truncated_stem}_{unique_token}{ext_name}"
            elif len(unique_token) + ext_encoded_len <= remaining:
                current_name = f"{unique_token}{ext_name}"
            elif len(random_hex) + ext_encoded_len <= remaining:
                current_name = f"{random_hex}{ext_name}"
            else:
                raise IllegalArgumentException(
                    msg="文件存储路径超过长度上限", message_key="infra.file.path_length"
                )
        else:
            if ext_name and ext_encoded_len >= remaining:
                ext_name = ""
                ext_encoded_len = 0
            stem_budget = remaining - ext_encoded_len
            truncated_stem = FileUtils._truncate_to_encoded_length(main_name, stem_budget)
            if not truncated_stem:
                truncated_stem = uuid4().hex[: min(FileUtils.RANDOM_SUFFIX_LENGTH, stem_budget)]
            current_name = f"{truncated_stem}{ext_name}"

        return f"{clean_dir}/{current_name}" if clean_dir else current_name

    @staticmethod
    def resolve_file_name(name: str | None, content: bytes, file_type: str | None) -> str:
        """
        根据原始文件名、内容和MIME类型，生成最终的逻辑文件名。
        - 无名称或清洗后为空时用 SHA256 哈希作为文件名
        - 无扩展名时根据 MIME 类型补充
        - 超过列宽上限时保留扩展名并截断主名
        """
        sanitized = FileUtils.sanitize_file_name(name)
        if sanitized is None:
            base_name = hashlib.sha256(content).hexdigest()
            extension = FileTypeUtils.get_extension(file_type)
            resolved = f"{base_name}{extension}" if extension else base_name
        else:
            _, existing_extension = os.path.splitext(sanitized)
            if not existing_extension and file_type:
                extension = FileTypeUtils.get_extension(file_type)
                resolved = f"{sanitized}{extension}" if extension else sanitized
            else:
                resolved = sanitized
        if len(resolved) > FileUtils.FILE_NAME_MAX_LENGTH:
            stem, ext = os.path.splitext(resolved)
            if ext and len(ext) < FileUtils.FILE_NAME_MAX_LENGTH:
                return f"{stem[: FileUtils.FILE_NAME_MAX_LENGTH - len(ext)]}{ext}"
            return resolved[: FileUtils.FILE_NAME_MAX_LENGTH]
        return resolved

    @staticmethod
    def rename_storage_key(old_key: str, new_name: str) -> str:
        """替换存储键名称，保留父路径和目录尾斜杠，由存储客户端校验最终键。"""
        parent, separator, _ = old_key.rstrip("/").rpartition("/")
        suffix = "/" if old_key.endswith("/") else ""
        return f"{parent}{separator}{new_name}{suffix}"
