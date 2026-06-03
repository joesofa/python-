# -*- coding: utf-8 -*-
import json
import os
import oss2

AK = os.environ.get("OSS_ACCESS_KEY_ID") or os.environ.get("ALIYUN_ACCESS_KEY_ID")
SK = os.environ.get("OSS_ACCESS_KEY_SECRET") or os.environ.get("ALIYUN_ACCESS_KEY_SECRET")
if not AK or not SK:
    raise SystemExit("请设置 OSS_ACCESS_KEY_ID 与 OSS_ACCESS_KEY_SECRET（或 ALIYUN_ACCESS_KEY_*）。")

auth = oss2.Auth(AK, SK)
bucket = oss2.Bucket(auth, "https://oss-cn-shanghai.aliyuncs.com", "quantstategy-fwh")

OBJECT_KEY = "ETF动量轮动5m/tradelog.txt"
# 正规 JSON UTF-8 文本（与 .txt + json 语义一致）
body = json.dumps({"示例": True, "msg": "ok"}, ensure_ascii=False)
print("本地待上传字节长度:", len(body.encode("utf-8")))

r = bucket.put_object(
    OBJECT_KEY,
    body,
    headers={"Content-Type": "application/json; charset=utf-8"},
)
print("PutObject HTTP:", r.status)
print("ETag:", r.etag)
print("request_id:", r.request_id)

# 读回核对（避免控制台预览乱显 / 误判为空）
blob = bucket.get_object(OBJECT_KEY).read()
print("读回字节长度:", len(blob))
print("读回正文:", blob.decode("utf-8"))
# 或 bucket.put_object_from_file(OBJECT_KEY, r"本地文件路径")
