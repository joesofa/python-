import pyodbc
from pathlib import Path

db_path = Path(r"C:\Users\solli\Desktop\菌株信息管理系统.accdb").resolve()
conn_str = "DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};DBQ=%s;" % str(db_path)
conn = pyodbc.connect(conn_str)
cur = conn.cursor()

# 下面示例请改成真实表名、字段名和变量后再取消注释执行
# cur.execute(
#     "INSERT INTO 表名 (字段1, 字段2) VALUES (?, ?)",
#     (值1, 值2),
# )
# cur.execute(
#     "UPDATE 表名 SET 字段1 = ? WHERE ID = ?",
#     (新值, id值),
# )
# cur.execute("DELETE FROM 表名 WHERE ID = ?", (id值,))

# conn.commit()
cur.close()
conn.close()
