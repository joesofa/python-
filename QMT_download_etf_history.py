#encoding:gbk
'''
QMT helper script: download history data for ETF CODE_LIST.

Usage:
1. Put this file into QMT strategy/python script area.
2. Run it once in QMT.
3. It downloads 1d, 5m and 1m history for all codes in CODE_LIST.

This is a standalone helper, not a trading strategy.
'''
from datetime import datetime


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

# QMT period names commonly used by your current scripts.
PERIOD_LIST = ['1d', '5m', '1m']

# Empty END_TIME means download to latest available data.
START_TIME = '20150101'
END_TIME = ''


def log_info(msg):
    print('[%s] %s' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg))


def download_all_history():
    total = len(CODE_LIST) * len(PERIOD_LIST)
    done = 0
    failed = []

    log_info('Start QMT history download: codes=%d periods=%s start=%s end=%s'
             % (len(CODE_LIST), ','.join(PERIOD_LIST), START_TIME, END_TIME or 'latest'))

    for code in CODE_LIST:
        for period in PERIOD_LIST:
            done += 1
            try:
                log_info('[%d/%d] download %s %s ...' % (done, total, code, period))
                download_history_data(code, period, START_TIME, END_TIME)
                log_info('[%d/%d] ok %s %s' % (done, total, code, period))
            except Exception as e:
                failed.append((code, period, str(e)))
                log_info('[%d/%d] failed %s %s: %s' % (done, total, code, period, e))

    if failed:
        log_info('Download finished with %d failures:' % len(failed))
        for code, period, err in failed:
            log_info('  %s %s -> %s' % (code, period, err))
    else:
        log_info('Download finished: all ok.')


def init(ContextInfo):
    download_all_history()


def handlebar(ContextInfo):
    pass


# If you run this file outside QMT, QMT global function download_history_data
# will not exist. In QMT, init(ContextInfo) is the normal entry point.
if __name__ == '__main__':
    try:
        download_all_history()
    except NameError:
        log_info('This helper must run inside QMT because download_history_data is a QMT function.')
