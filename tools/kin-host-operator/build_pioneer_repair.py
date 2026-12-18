#!/usr/bin/env python3
"""Build the standalone installer from adjacent reviewed recovery source."""
import base64
import hashlib
import json
from pathlib import Path
import zlib

ROOT = Path(__file__).resolve().parent
ACCEPTED = {
    'operator_core.py': [
        'b44d5d1e93e50078312ae93c2d56e33193190cbaebac6707643f841fb263d201',
        '74cb05d015cfb8f820e64aad33dced6e5475ea704a91b76e94b877d4f0201152'],
    'server.py': [
        '32de7748c46a873910867895daf7c7715700f18663584f87bce3b290d8692dbc',
        '5e34de03a03f181317fba4c1c338857c1298fe111e6e260c5079e440e25027bf'],
}

def build():
    payload = {}
    for name, accepted in ACCEPTED.items():
        data = (ROOT / name).read_bytes()
        payload[name] = {'content': data.decode(), 'accepted_sha256': accepted,
                         'sha256': hashlib.sha256(data).hexdigest()}
    bundle = {'components': payload,
              'transport': json.loads((ROOT / 'transport-recovery-spec.json').read_text())}
    encoded = base64.b64encode(zlib.compress(json.dumps(
        bundle, sort_keys=True, separators=(',', ':')).encode(), 9)).decode()
    template = (ROOT / 'repair_pioneer_template.py').read_text()
    marker = 'REPLACE_WITH_REVIEWED_RECOVERY_PAYLOAD'
    if template.count(marker) != 1:
        raise RuntimeError('Payload marker must occur exactly once.')
    target = ROOT / 'repair_pioneer_capacity.py'
    data = template.replace(marker, encoded).encode()
    compile(data, str(target), 'exec')
    target.write_bytes(data)
    return {'file': target.name, 'bytes': len(data),
            'sha256': hashlib.sha256(data).hexdigest()}

if __name__ == '__main__':
    print(json.dumps(build(), sort_keys=True))
