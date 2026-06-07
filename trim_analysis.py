# 原始代码
def trim(s):
    if s[0]==' 'and s[-1]!=' ':
        s=s[1:]
    elif s[0]!=' 'and s[-1]==' ':
        s=s[:-1]
    elif s[0]==' 'and s[-1]==' ':
        s=s[1:-1]
    else:
        s=s[:]
    return s

print(trim('hello world '))

# ========== 代码分析 ==========
"""
原代码功能：
- 尝试去除字符串首尾的空格
- 但只处理首尾各一个空格的情况

存在的问题：
1. 如果字符串为空，s[0] 和 s[-1] 会引发 IndexError
2. 只能去除首尾各一个空格，如果有多个空格（如 '  hello  '），只会去除一个
3. 逻辑冗余：else 分支中的 s=s[:] 是多余的（创建副本但不改变值）
4. Python 已有内置的 str.strip() 方法可以完成这个功能
"""

# ========== 简化方案 ==========

# 方案1：使用 Python 内置方法（推荐）
def trim_simple(s):
    return s.strip()

# 方案2：如果需要自己实现，可以这样写
def trim_manual(s):
    if not s:  # 处理空字符串
        return s
    # 去除开头空格
    while s and s[0] == ' ':
        s = s[1:]
    # 去除结尾空格
    while s and s[-1] == ' ':
        s = s[:-1]
    return s

# 方案3：更简洁的实现
def trim_manual2(s):
    start = 0
    end = len(s)
    # 找到第一个非空格字符的位置
    while start < end and s[start] == ' ':
        start += 1
    # 找到最后一个非空格字符的位置
    while end > start and s[end-1] == ' ':
        end -= 1
    return s[start:end]

# ========== 测试对比 ==========
test_cases = [
    'hello world ',      # 末尾有空格
    ' hello world',      # 开头有空格
    ' hello world ',     # 首尾都有空格
    '  hello world  ',   # 首尾都有多个空格
    'hello world',       # 没有空格
    '',                  # 空字符串
    '   ',               # 只有空格
]

print("\n=== 测试结果对比 ===")
print(f"{'输入':<20} {'原函数':<20} {'strip()':<20} {'手动实现':<20}")
print("-" * 80)

for test in test_cases:
    try:
        original = trim(test)
    except IndexError:
        original = "ERROR"
    
    simple = trim_simple(test)
    manual = trim_manual(test)
    
    print(f"{repr(test):<20} {repr(original):<20} {repr(simple):<20} {repr(manual):<20}")
