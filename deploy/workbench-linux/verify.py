"""Operator-run read-only portal smoke check. Password/session never printed."""
import argparse
import getpass
import ipaddress
import json
import urllib.request
import http.cookiejar
from urllib.parse import urlsplit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',required=True)
    parser.add_argument('--allow-company-ip',action='store_true')
    args=parser.parse_args()
    base=args.url.rstrip('/')
    origin=urlsplit(base)
    ip=ipaddress.IPv4Address(origin.hostname)
    company=args.allow_company_ip and not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip in ipaddress.ip_network('0.0.0.0/8'))
    if origin.scheme!='http' or origin.path or origin.query or origin.fragment or origin.username or (origin.port is not None and not 1<=origin.port<=65535) or not (company or any(ip in ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))):
        raise SystemExit('Use the configured http://private-IP[:port] portal URL.')
    username=input('Login account: ')
    password=getpass.getpass('Password (not echoed): ')
    jar=http.cookiejar.CookieJar()
    opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    def request(path,body=None):
        data=json.dumps(body).encode() if body is not None else None
        req=urllib.request.Request(base+path,data=data,headers={'Origin':base,'Content-Type':'application/json'})
        with opener.open(req,timeout=30) as response:return json.load(response)
    try:
        assert request('/health')['status']=='ok'
        session=request('/api/workbench/v1/login',{'username':username,'password':password})
        del password
        assert request('/api/workbench/v1/session')['user']['id']==session['user']['id']
        capabilities=request('/api/workbench/v1/capabilities')
        assert capabilities['access_mode']=='shared_authenticated'
        assert capabilities['input_limits']['max_upload_bytes']>=1024**3
        assert isinstance(request('/api/workbench/v1/projects')['items'],list)
        print('PASS: HTTP health, login/session, shared projects, 1GiB upload configuration.')
    finally:
        if 'session' in locals():
            req=urllib.request.Request(base+'/api/workbench/v1/logout',data=b'{}',headers={
                'Origin':base,'X-CSRF-Token':session['csrf'],'Content-Type':'application/json'})
            with opener.open(req,timeout=30):pass


if __name__=='__main__':main()
