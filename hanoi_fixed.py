def move(n, a, b, c):
    if n == 1:
        print(a, '--->', c)
        return
    # 把上面 n-1 个从 A 移到 B（借助 C）
    move(n - 1, a, c, b)
    # 把最大的盘从 A 移到 C
    print(a, '--->', c)
    # 把 n-1 个从 B 移到 C（借助 A）
    move(n - 1, b, a, c)
    return 'over'

print(move(3, 'A', 'B', 'C'))
