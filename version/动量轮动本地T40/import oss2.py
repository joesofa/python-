# -*- coding: utf-8 -*-
"""生成 OSS 对象的临时下载链接（公网可访问）。

常见报错「Failed to resolve / getaddrinfo failed」：
  使用接入点时，默认会访问「bucket.接入点别名.oss-xx.oss-accesspoint...」这一类主机名。
  若接入点是 VPC 专享、或名称与控制台不一致，公网 DNS 可能根本解析不到该主机。

本脚本默认只使用华东2（上海）地域公网 Endpoint，外链形态与控制台一致：
  https://<bucket>.oss-cn-shanghai.aliyuncs.com/<object>
若需其它地域公网，可设置环境变量 OSS_ENDPOINT 为对应「外网 Endpoint」
（不要使用带 -internal 的内网域名，也不要填接入点域名）。
"""
import os
import oss2

# 华东2（上海）地域公网 Endpoint（浏览器可解析）。
PUBLIC_OSS_ENDPOINT_CN_SHANGHAI = "https://oss-cn-shanghai.aliyuncs.com"


def _resolve_public_endpoint():
    """返回用于 sign_url 的地域公网 endpoint；禁止内网 / 接入点以免外链无法在公网打开。"""
    raw = os.environ.get("OSS_ENDPOINT", "").strip()
    if not raw:
        return PUBLIC_OSS_ENDPOINT_CN_SHANGHAI
    low = raw.lower()
    if "-internal." in low or "oss-accesspoint" in low:
        raise SystemExit(
            "OSS_ENDPOINT 当前为内网或接入点域名，无法在公网直接打开生成的链接。\n"
            "请取消设置 OSS_ENDPOINT，或改为该 Bucket 所在地域的「公网 Endpoint」\n"
            "（本仓库默认上海公网）：\n  %s" % PUBLIC_OSS_ENDPOINT_CN_SHANGHAI
        )
    return raw


ENDPOINT = _resolve_public_endpoint()
# 虚拟主机风格（默认 False）：Host 为 <bucket>.oss-cn-shanghai.aliyuncs.com，与控制台外链一致。
USE_PATH_STYLE = os.environ.get("OSS_USE_PATH_STYLE", "").strip().lower() in (
    "1",
    "true",
    "yes",
)

BUCKET_NAME = os.environ.get("OSS_BUCKET", "quantstategy-fwh")
OBJECT_KEY = os.environ.get("OSS_OBJECT_KEY", "ETF动量轮动5m/position.json")

AK = os.environ.get("OSS_ACCESS_KEY_ID") or os.environ.get("ALIYUN_ACCESS_KEY_ID")
SK = os.environ.get("OSS_ACCESS_KEY_SECRET") or os.environ.get("ALIYUN_ACCESS_KEY_SECRET")

if not AK or not SK:
    raise SystemExit(
        "请设置 OSS_ACCESS_KEY_ID 与 OSS_ACCESS_KEY_SECRET（或 ALIYUN_ACCESS_KEY_*），"
        "勿在代码里写死密钥。"
    )

auth = oss2.Auth(AK, SK)
bucket = oss2.Bucket(auth, ENDPOINT, BUCKET_NAME, is_path_style=USE_PATH_STYLE)

try:
    bucket.head_object(OBJECT_KEY)
except oss2.exceptions.NoSuchKey as e:
    raise SystemExit("对象不存在或路径不对: %s" % OBJECT_KEY) from e
except oss2.exceptions.OssError as e:
    raise SystemExit(
        "请求失败（地域 endpoint、Bucket 名、密钥权限等）：%s" % e
    ) from e

url = bucket.sign_url("GET", OBJECT_KEY, 7200, slash_safe=True)
print(url)
