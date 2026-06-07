# -*- coding: utf-8 -*-
"""连接 Access .accdb：-1044「文件名无效」多为 DBQ 外层加了引号，驱动把引号算进路径。"""
import pyodbc
from pathlib import Path

# 改成你本机实际存在的 .accdb（建议与资源管理器地址栏复制的一致）
db_path = Path(r"C:\Users\solli\Desktop\菌株信息管理系统.accdb").expanduser().resolve()

if not db_path.is_file():
    raise FileNotFoundError("找不到数据库文件: %s" % db_path)

# 无空格时：不要给 DBQ 加双引号；用 Windows 反斜杠
dbq = str(db_path)


def _connect():
    # 先试标准写法
    s1 = "DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};DBQ=%s;" % dbq
    try:
        return pyodbc.connect(s1)
    except pyodbc.Error:
        pass
    # 再试正斜杠（少数环境可用）
    s2 = "DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};DBQ=%s;" % dbq.replace("\\", "/")
    try:
        return pyodbc.connect(s2)
    except pyodbc.Error:
        pass
    # 路径里若含空格，可再试花括号形式（整段路径放在一对 {} 内，仍不要加双引号）
    s3 = "DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};DBQ={%s};" % dbq
    return pyodbc.connect(s3)


conn = _connect()
print("已连接:", db_path)
conn.close()
