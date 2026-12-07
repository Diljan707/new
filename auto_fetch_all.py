import re
import time
import requests
import json
import os
import sys
import base64
from pywidevine.device import Device
from pywidevine.cdm import Cdm
from pywidevine.pssh import PSSH

# ============ ਸੈਟਿੰਗ ============
SESSION_FILE = os.path.expanduser('~/vzy_script/session.json')
WVD_PATH = os.path.expanduser('~/storage/downloads/device.wvd')
OUTPUT_M3U = os.path.expanduser('~/vzy_script/final_playlist.m3u')

BASE_URL = "https://5093.dsp1.ott.kaltura.com/api_v3/service"
LIST_URL = f"{BASE_URL}/asset/action/list"
PLAYBACK_URL = f"{BASE_URL}/asset/action/getPlaybackContext"

HEADERS = {
    "Host": "5093.dsp1.ott.kaltura.com",
    "Content-Type": "application/json",
    "User-Agent": "okhttp/4.12.0",
}

VZY_BASE_URL = "https://vzy-sso.dish.watcho.com"
AUTH_URL = f"{VZY_BASE_URL}/v1/content-auth-token"
LICENSE_URL = 'https://dshp4r35.anycast.nagra.com/DSHP4R35/wvls/contentlicenseservice/v1/licenses'

AUTH_HEADERS = {
    'x-api-key': 'OtQoJFYdAy8H8fOARcvXS39GtcvjCfEF8ZGJujRw',
    'x-partner-name': 'Nagra',
    'Content-Type': 'application/json',
    'User-Agent': 'okhttp/4.12.0',
}

AUTH_BODY_TEMPLATE = {
    "accountId": "", # ਸੈਸ਼ਨ ਤੋਂ ਆਵੇਗਾ
    "contentId": "",
    "deviceId": "",
    "deviceUniqueId": "34",
    "format": "widevine",
    "platform": "android",
    "type": "0"
}
# ================================

def load_session():
    if not os.path.exists(SESSION_FILE):
        print('[!] session.json ਨਹੀਂ ਮਿਲੀ। ਪਹਿਲਾਂ vzy_login.py ਚਲਾਓ।')
        sys.exit(1)
    with open(SESSION_FILE, 'r') as f:
        return json.load(f)

def generate_pssh_from_kid(kid_hex):
    try:
        kid_bytes = bytes.fromhex(kid_hex.replace('-', ''))
        wv_header = bytes.fromhex('edef8ba979d64acea3c827dcd51d21ed')
        data = b'\x12\x10' + kid_bytes
        pssh = b'\x00\x00\x00' + bytes([len(wv_header) + len(data) + 8])
        pssh += b'pssh' + b'\x01\x00\x00\x00' + wv_header + b'\x00\x00\x00\x00' + b'\x00\x00\x00\x00' + data
        return base64.b64encode(pssh).decode('utf-8')
    except:
        return None

def get_pssh_and_contentref(mpd_url):
    try:
        resp = requests.get(mpd_url, timeout=15)
        resp.raise_for_status()
        text = resp.text
        kid_match = re.search(r'default_KID="([^"]+)"', text)
        kid = kid_match.group(1) if kid_match else None
        pssh_match = re.findall(r'<cenc:pssh[^>]*>(.*?)</cenc:pssh>', text)
        pssh = pssh_match[-1].strip() if pssh_match else None
        if not pssh and kid:
            pssh = generate_pssh_from_kid(kid)
        
        content_id = None
        pro_match = re.search(r'<mspr:pro[^>]*>(.*?)</mspr:pro>', text)
        if pro_match:
            try:
                pro_bytes = base64.b64decode(pro_match.group(1))
                pro_text = pro_bytes.decode('utf-16le', errors='ignore')
                ref_match = re.search(r'<ContentRef>([^<]+)</ContentRef>', pro_text)
                if ref_match:
                    content_id = ref_match.group(1)
            except:
                pass
        return pssh, content_id, kid
    except:
        return None, None, None

def get_token(content_id, session_data):
    body = AUTH_BODY_TEMPLATE.copy()
    body['accountId'] = session_data.get('accountId', '')
    body['deviceId'] = session_data.get('deviceId', '')
    body['contentId'] = content_id
    try:
        resp = requests.post(AUTH_URL, json=body, headers=AUTH_HEADERS, timeout=20)
        if resp.status_code == 200:
            return resp.json().get('token')
    except:
        pass
    return None

def get_keys(pssh_str, token):
    try:
        device = Device.load(WVD_PATH)
        cdm = Cdm.from_device(device)
        session_id = cdm.open()
        pssh = PSSH(pssh_str)
        challenge = cdm.get_license_challenge(session_id, pssh)
        headers = {
            'nv-authorizations': token,
            'Content-Type': 'application/octet-stream',
            'User-Agent': 'Dalvik/2.1.0 (Linux; U; Android 16; 2312BPC51H Build/BP2A.250605.031.A3)',
        }
        response = requests.post(LICENSE_URL, data=challenge, headers=headers, timeout=20)
        if response.status_code == 200:
            cdm.parse_license(session_id, response.content)
            keys = []
            for key in cdm.get_keys(session_id):
                if key.type == 'CONTENT':
                    keys.append(f"{key.kid.hex}:{key.key.hex()}")
            cdm.close(session_id)
            return keys
    except:
        pass
    return []

def main():
    session_data = load_session()
    ks = session_data.get('ks')
    
    # 1. ਸਾਰੇ ਚੈਨਲਾਂ ਦੀ ਲਿਸਟ ਲਵੋ
    payload = {
        "language": "eng", "pager": {"objectType": "KalturaFilterPager", "pageIndex": 1, "pageSize": 500},
        "filter": {"idEqual": 366869, "kSql": "(and (and SupportedUserCategory!='1' SupportedUserCategory!='2' SupportedUserCategory!='5' SupportedUserCategory!='6' ContentPartnerName!='amazon_prime') (and ContentPartnerName != 'comedyshots' ContentPartnerName != 'bhaktiflix' ContentPartnerName !='ultra_jhakaas' ContentPartnerName !='stage'))", "objectType": "KalturaChannelFilter"},
        "ks": ks, "apiVersion": "11.2.0.1", "clientTag": "KSPAND-1.0.3(100)",
    }
    print('[*] ਚੈਨਲਾਂ ਦੀ ਲਿਸਟ ਲਈ ਜਾ ਰਹੀ ਹੈ...')
    resp = requests.post(LIST_URL, headers=HEADERS, json=payload, timeout=20)
    channels = resp.json().get("result", {}).get("objects", [])
    
    output_lines = ["#EXTM3U\n"]
    
    print(f'[*] ਕੁੱਲ {len(channels)} ਚੈਨਲ ਮਿਲੇ। ਹੁਣ ਕੀਜ਼ ਕੱਢੀਆਂ ਜਾ ਰਹੀਆਂ ਹਨ...\n')

    for obj in channels:
        asset_id = obj.get("id") or obj.get("assetId")
        if not asset_id: continue
        
        name = obj.get("name") or obj.get("title") or f"Asset_{asset_id}"
        logo = ""
        images = obj.get("images", [])
        if images:
            logo = images[0].get("url", "")

        # 2. MPD ਲਿੰਕ ਲਵੋ
        pb_payload = {
            "assetId": str(asset_id), "assetType": "media",
            "contextDataParams": {"context": "PLAYBACK", "streamerType": "mpegdash", "urlType": "DIRECT"},
            "ks": ks, "apiVersion": "11.2.0.1", "clientTag": "KSPAND-1.0.3(100)",
        }
        try:
            pb_resp = requests.post(PLAYBACK_URL, headers=HEADERS, json=pb_payload, timeout=20)
            sources = pb_resp.json().get("result", {}).get("sources", [])
            mpd_url = sources[0].get("url") if sources else None
        except:
            mpd_url = None

        if not mpd_url:
            continue

        # 3. PSSH ਅਤੇ ContentRef ਲਵੋ
        pssh, content_id, kid = get_pssh_and_contentref(mpd_url)
        
        # ਜੇਕਰ content_id ਨਹੀਂ ਮਿਲਿਆ ਤਾਂ tvg-id (asset_id) ਵਰਤੋ
        final_content_id = content_id if content_id else str(asset_id)

        keys_str = "null:null"
        if pssh:
            token = get_token(final_content_id, session_data)
            if token:
                keys = get_keys(pssh, token)
                if keys:
                    keys_str = ','.join(keys)
                    print(f'[+] {name}: {keys_str}')
                else:
                    print(f'[-] {name}: Keys not found (Token had no keys).')
            else:
                print(f'[-] {name}: Token not found.')
        else:
            print(f'[-] {name}: PSSH not found, trying null:null.')

        # 4. M3U ਵਿੱਚ ਸੇਵ ਕਰੋ
        output_lines.append(f'#EXTINF:-1 tvg-id="{asset_id}" tvg-logo="{logo}",{name}\n')
        output_lines.append(f'#KODIPROP:inputstream=inputstream.adaptive\n')
        output_lines.append(f'#KODIPROP:inputstream.adaptive.manifest_type=mpd\n')
        output_lines.append(f'#KODIPROP:inputstream.adaptive.license_type=clearkey\n')
        output_lines.append(f'#KODIPROP:inputstream.adaptive.license_key={keys_str}\n')
        output_lines.append(f'{mpd_url}\n\n')
        
        time.sleep(0.1) # API ਨੂੰ ਬਲਾਕ ਹੋਣ ਤੋਂ ਬਚਾਉਣ ਲਈ

    with open(OUTPUT_M3U, 'w', encoding='utf-8') as f:
        f.writelines(output_lines)

    print(f'\n[*] ਸਾਰਾ ਕੰਮ ਮੁਕੰਮਲ! ਫਾਈਨਲ ਫਾਈਲ: {OUTPUT_M3U}')

if __name__ == '__main__':
    main()
