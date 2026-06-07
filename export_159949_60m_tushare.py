# -*- coding: utf-8 -*-
"""
用 Tushare Pro「ETF 历史分钟行情」接口 stk_mins 拉取 159949.SZ 的 60 分钟 K 线，并导出 CSV。
文档: https://tushare.pro/document/2?doc_id=387
权限以 Tushare 账号为准；单次最多 8000 行，本脚本按时间窗口分段请求后去重合并。

用法:
  1) 设置 token: 环境变量 TUSHARE_TOKEN，或修改下方 TOKEN 变量
  2) 运行: python export_159949_60m_tushare.py

导出列: datetime, open, high, low, close, volume, amount
  - 与 XGBoost159949_60m_调参.py 的 CSV 读取兼容（含 datetime + OHLCV）
  - 若特征提取.py 需要列名 date，读入后: df.rename(columns={"datetime": "date"})
"""
import os
import sys
from datetime import datetime, timedelta

import pandas as pd

try:
    import tushare as ts
except ImportError:
    print("请先安装: pip install tushare pandas")
    sys.exit(1)

# ---------- 可改 ----------
TS_CODE = "588200.SH"
FREQ = "60min"
START = "2025-12-26 09:00:00"
# 结束时间；None 表示到当前时刻
END = "2026-01-15 15:00:00"
# 每段跨度（天）。60m 约 4 根/交易日，8000 行约覆盖很多年；设小一点更稳妥
CHUNK_DAYS = 120
OUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "588200_60m.csv")
# token 只从环境变量 TUSHARE_TOKEN 读取；勿把 token 写进 get() 的第一个参数
# 本机临时填写可改下面 _TOKEN_LOCAL（勿提交 git）；留空则用 $env:TUSHARE_TOKEN
_TOKEN_LOCAL = "3664fe220cb675ae1661e7ad96c51e2592a0ef72c93d29da3d65b692"
TOKEN = (_TOKEN_LOCAL or os.environ.get("3664fe220cb675ae1661e7ad96c51e2592a0ef72c93d29da3d65b692") or "").strip()

def fetch_range(pro, start_s: str, end_s: str) -> pd.DataFrame:
    df = pro.stk_mins(ts_code=TS_CODE, freq=FREQ, start_date=start_s, end_date=end_s)
    return df if df is not None else pd.DataFrame()


def fetch_all_chunks(pro, start: str, end: str) -> pd.DataFrame:
    parts = []
    cur = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    while cur < end_ts:
        nxt = min(cur + timedelta(days=CHUNK_DAYS), end_ts)
        start_s = cur.strftime("%Y-%m-%d %H:%M:%S")
        end_s = nxt.strftime("%Y-%m-%d %H:%M:%S")
        try:
            df = fetch_range(pro, start_s, end_s)
        except Exception as e:
            print("分段失败 %s ~ %s: %s" % (start_s, end_s, e))
            df = pd.DataFrame()
        n = len(df)
        if n > 0:
            parts.append(df)
            print("  %s ~ %s  -> %d 行" % (start_s, end_s, n))
            if n >= 8000:
                print("  警告: 本段已达 8000 行上限，可能截断。请减小 CHUNK_DAYS 后重跑该时段。")
        cur = nxt
    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts, ignore_index=True)
    out = out.drop_duplicates(subset=["trade_time"]).sort_values("trade_time")
    return out.reset_index(drop=True)


def main():
    if not TOKEN:
        print("未找到 Tushare token。任选其一：")
        print("  1) PowerShell 当前窗口（仅本次会话有效）:")
        print('       $env:TUSHARE_TOKEN="你的tushare_pro_token"')
        print("     然后再运行: python export_159949_60m_tushare.py")
        print("  2) 编辑本脚本顶部: _TOKEN_LOCAL = \"你的token\"（勿提交 git）")
        sys.exit(1)

    end = END or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ts.set_token(TOKEN)
    pro = ts.pro_api()

    print("拉取 %s %s  %s ~ %s ..." % (TS_CODE, FREQ, START, end))
    df = fetch_all_chunks(pro, START, end)
    if df.empty:
        print("无数据：请检查 ts_code、积分权限、日期区间及接口文档。")
        sys.exit(2)

    out = df.rename(columns={"trade_time": "datetime", "vol": "volume"})
    cols = ["datetime", "open", "high", "low", "close", "volume", "amount"]
    for c in cols:
        if c not in out.columns:
            print("返回列异常，实际列:", list(out.columns))
            sys.exit(3)
    out = out[cols]
    out.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print("已保存 %d 行 -> %s" % (len(out), OUT_CSV))


if __name__ == "__main__":
    main()
