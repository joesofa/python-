#encoding:gbk
''' 在 QMT 里运行此脚本，会在桌面生成“用这个路径装xgboost.txt” '''
import sys
import os
p = sys.executable
desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
f = os.path.join(desktop, '用这个路径装xgboost.txt')
cmd = f'"{p}" -m pip install xgboost'
with open(f, 'w', encoding='utf-8') as out:
    out.write('QMT 正在用的 Python：\n')
    out.write(p + '\n\n')
    out.write('请打开 CMD，复制下面这一行整行，粘贴到 CMD 里回车执行：\n\n')
    out.write(cmd)
print('Python 路径:', p)
print('已写入桌面: 用这个路径装xgboost.txt')
print('请打开该文件，复制其中的命令到 CMD 执行。')
