#encoding:utf-8
"""
从 588200 的 60m 导出文件生成训练集（列与 参数优化_趋势线策略.load_data 一致: time,open,high,low,close,vol）

支持:
- 58820060m.csv: 同花顺/导出，首行为标题、列名为 日期,时间,开盘,…
- 588200_60m.csv: 已整理格式，列 datetime,open,high,low,close,volume
"""
import os
import pandas as pd

HERE = os.path.dirname(__file__)
# 与当前数据一致时默认用 58820060m.csv
SRC = os.path.join(HERE, '58820060m.csv')
OUT = os.path.join(HERE, '588200_60m_train.csv')


def _is_cn_head(text):
    return '分钟线' in text or ('日期' in text and '收盘' in text and 'datetime' not in text.lower())


def _read_csv_autoline(path, skiprows=0):
    for enc in ('utf-8-sig', 'gbk', 'gb18030'):
        try:
            return pd.read_csv(path, skiprows=skiprows, encoding=enc)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(path, skiprows=skiprows, encoding='gbk', errors='replace')


def _load_cn_export(path):
    df = _read_csv_autoline(path, skiprows=1)
    df = df.rename(columns={
        '开盘': 'open', '最高': 'high', '最低': 'low', '收盘': 'close', '成交量': 'vol',
    })
    for c in ['open', 'high', 'low', 'close', 'vol']:
        df[c] = pd.to_numeric(df[c], errors='coerce')

    def row_time(r):
        d = pd.to_datetime(r['日期'], errors='coerce')
        t = r['时间']
        try:
            ts = str(int(float(t))).zfill(4)
        except (TypeError, ValueError):
            return pd.NaT
        h, mi = int(ts[:2]), int(ts[2:])
        if pd.isna(d):
            return pd.NaT
        return d.replace(hour=h, minute=mi, second=0, microsecond=0)

    df['time'] = df.apply(row_time, axis=1)
    return df


def _load_flat(path):
    df = _read_csv_autoline(path, skiprows=0)
    if 'datetime' in df.columns:
        df = df.rename(columns={'datetime': 'time'})
    if 'volume' in df.columns:
        df = df.rename(columns={'volume': 'vol'})
    if 'time' not in df.columns or 'vol' not in df.columns:
        raise SystemExit('expected time/vol or datetime/volume: ' + path)
    df['time'] = pd.to_datetime(df['time'])
    return df


def main():
    src = os.environ.get('TREND_TRAIN_SRC', SRC)
    if not os.path.isfile(src):
        # 回退旧文件名
        alt = os.path.join(HERE, '588200_60m.csv')
        if os.path.isfile(alt):
            src = alt
    if not os.path.isfile(src):
        raise SystemExit('no source csv: 58820060m.csv or 588200_60m.csv')

    def _read_head():
        for enc in ('utf-8-sig', 'gbk', 'gb18030'):
            try:
                with open(src, 'r', encoding=enc, errors='strict') as f:
                    return f.read(4000)
            except (UnicodeDecodeError, UnicodeError):
                continue
        with open(src, 'r', encoding='gbk', errors='replace') as f:
            return f.read(4000)

    head = _read_head()
    if _is_cn_head(head):
        df = _load_cn_export(src)
    else:
        df = _load_flat(src)

    df = df.sort_values('time').dropna(subset=['time']).reset_index(drop=True)
    cols = ['time', 'open', 'high', 'low', 'close', 'vol']
    for c in cols:
        if c not in df.columns:
            raise SystemExit('missing column: ' + c)
    out = df[cols].copy()
    out.to_csv(OUT, index=False, encoding='utf-8-sig')
    d = out['time'].diff()
    long_gaps = d[d > pd.Timedelta('3D')]
    print('source', src)
    print('rows', len(out))
    print('time', out['time'].min(), '->', out['time'].max())
    print('written', OUT)
    print('gaps > 3d:', len(long_gaps))
    if len(long_gaps):
        for idx in long_gaps.index[:10]:
            g = long_gaps.loc[idx]
            t0 = out['time'].iloc[idx - 1] if idx > 0 else None
            t1 = out['time'].iloc[idx]
            print(' ', g, t0, '->', t1)


if __name__ == '__main__':
    main()
