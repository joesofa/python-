#encoding:gbk
'''
QMT 一键下载：候选池 ETF 最近约一年 日线 / 5 分钟 / 1 分钟历史数据

与「ETF动量轮动5m」策略 v8 中 CODE_LIST 保持一致。

用法（必须在迅投 QMT 内置 Python 环境中运行）：
1. 将此文件放到 QMT userdata 的 python / 策略目录（与平时策略相同）。
2. 在 QMT 里作为「仅下载用」策略运行一次即可；或在本机用 QMT 控制台执行 init。

说明：
- download_history_data(code, period, start_time, end_time) 为 QMT 内置函数，空 end 一般表示下载到当前可见最新。
- 1m/5m 数据量远大于日线，全池下载可能耗时数分钟至更久，请看终端输出进度。
- 若个别品种上市不足一年，QMT 会按实际可得区间下载。

可调：LOOKBACK_DAYS（默认 365）、PERIODS。
'''
from datetime import datetime, timedelta

# ---------- 与 version v8 策略 CODE_LIST 同步 ----------
CODE_LIST = [
    '159949.SZ',
    '513100.SH',
    '518880.SH',
    '159928.SZ',
    '515200.SH',
    '159819.SZ',
    '512710.SH',
    '515880.SH',
    '588000.SH',
    '515790.SH',
    '515630.SH',
    '159865.SZ',
    '159869.SZ',
    '159796.SZ',
    '562800.SH',
    '159766.SZ',
    '159851.SZ',
    '562500.SH',
    '588200.SH',
    '561560.SH',
    '159622.SZ',
]

PERIODS = ('1d', '5m', '1m')
LOOKBACK_DAYS = 365
END_TIME = ''

def _start_ymd():
    d = datetime.now().date() - timedelta(days=int(LOOKBACK_DAYS))
    return d.strftime('%Y%m%d')


def log_info(msg):
    print('[%s] %s' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg))


def download_all():
    start = _start_ymd()
    total = len(CODE_LIST) * len(PERIODS)
    done = 0
    failed = []

    log_info(
        '开始下载 标的=%d 周期=%s 起点=%s 终点=%s'
        % (len(CODE_LIST), ','.join(PERIODS), start, END_TIME if END_TIME else '最新')
    )

    for code in CODE_LIST:
        for period in PERIODS:
            done += 1
            try:
                log_info('[%d/%d] download_history_data(%s, %s, %s, %s)'
                         % (done, total, code, period, start, repr(END_TIME)))
                download_history_data(code, period, start, END_TIME)
                log_info('[%d/%d] ok %s %s' % (done, total, code, period))
            except Exception as e:
                failed.append((code, period, str(e)))
                log_info('[%d/%d] fail %s %s -> %s' % (done, total, code, period, e))

    if failed:
        log_info('结束：失败 %d 条' % len(failed))
        for code, period, err in failed:
            log_info('  %s %s: %s' % (code, period, err))
    else:
        log_info('结束：全部成功')


def init(ContextInfo):
    download_all()


def handlebar(ContextInfo):
    pass


if __name__ == '__main__':
    try:
        download_all()
    except NameError as e:
        if 'download_history_data' in str(e):
            log_info('错误：须在 QMT 策略引擎内运行，无法找到 download_history_data')
        else:
            raise
