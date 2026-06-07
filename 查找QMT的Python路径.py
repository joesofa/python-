#encoding:gbk
'''
在 QMT 里运行此脚本：会打印 Python 路径，并把安装 xgboost 的命令写到桌面。
运行方式：在 QMT 中打开「Python研究」或任意可运行 Python 的窗口，粘贴并运行本脚本。
'''
import sys
import os

# 当前 Python 解释器路径（即 QMT 正在用的 Python）
python_exe = sys.executable
python_dir = os.path.dirname(python_exe)

# 桌面路径
desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
out_file = os.path.join(desktop, 'QMT安装xgboost命令.txt')

# 要写入的命令（PowerShell 和 CMD 两种）
cmd_install = f'"{python_exe}" -m pip install xgboost'
cmd_upgrade = f'"{python_exe}" -m pip install --upgrade pip'

lines = [
    '=== QMT 当前使用的 Python ===',
    python_exe,
    '',
    '=== 在 CMD 或 PowerShell 中执行以下命令安装 xgboost ===',
    cmd_install,
    '',
    '若提示先升级 pip，可先执行：',
    cmd_upgrade,
    '',
    '然后执行：',
    cmd_install,
]

text = '\n'.join(lines)
print(text)

try:
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(text)
    print(f'\n已把上述内容写入: {out_file}')
    print('请打开桌面上的「QMT安装xgboost命令.txt」，复制命令到 CMD 运行。')
except Exception as e:
    print(f'\n写入文件失败: {e}')
    print('请直接复制上面打印的命令到 CMD 运行。')
