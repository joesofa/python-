# -*- coding: utf-8 -*-
import os
import sys

def init(ContextInfo):
    print()
    print(75 * '-')
    print('Python版本：', sys.version[:6])
    print('QMT软件安装路径：', os.getcwd())
    print('第三方库需要安装在：', os.path.join(os.getcwd(), 'Lib', 'site-packages'))
    print(75 * '-')
