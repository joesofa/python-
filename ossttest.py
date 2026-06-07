
import hmac, hashlib, base64, datetime
from urllib.parse import quote
import urllib.request

AK = ''
SK = ''
ENDPOINT = 'https://qmt-fwh-1227871515774657.oss-cn-shanghai.oss-accesspoint.aliyuncs.com'
AP_ARN = 'acs:oss:cn-shanghai:1227871515774657:accesspoint/qmt-fwh'

date_gmt = datetime.datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
resource = '/accesspoint/' + AP_ARN + '/'
sts = 'GET\n\n\n' + date_gmt + '\n' + resource
sig = base64.b64encode(hmac.new(SK.encode(), sts.encode(), hashlib.sha1).digest()).decode()
auth = 'OSS ' + AK + ':' + sig
print('STS:', repr(sts))
print('Auth:', auth[:30])

