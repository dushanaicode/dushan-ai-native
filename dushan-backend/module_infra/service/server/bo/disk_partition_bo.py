from framework.common.schemas import BaseBO


class DiskPartitionBO(BaseBO):
    """本地固定磁盘分区采集结果。"""

    device: str
    mountpoint: str
    fstype: str
