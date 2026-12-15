"""Offline batch-review rendering; no network or authorization is performed."""
import argparse
import html
import json
from pathlib import Path
import re


def render(rows):
    if type(rows) is not list or len(rows) > 100:
        raise ValueError("invalid review batch")
    cards = []
    for row in rows:
        rid, digest = row.get("request_id"), row.get("digest")
        if not (type(rid) is str and re.fullmatch(r"[0-9a-f-]{36}", rid)
                and type(digest) is str and re.fullmatch(r"[0-9a-f]{64}", digest)
                and row.get("state") in ("pending", "approved", "running", "unknown")):
            raise ValueError("invalid review record")
        envelope = row.get("envelope")
        if type(envelope) is not dict:
            raise ValueError("invalid review envelope")
        encoded = json.dumps(envelope, indent=2, sort_keys=True, allow_nan=False)
        if len(encoded) > 16384:
            raise ValueError("review record too large")
        selectable = row["state"] == "pending"
        cards.append('<article><label><input type="checkbox" data-id="' + rid +
                     '" data-digest="' + digest + '"' + ('' if selectable else ' disabled') +
                     '> <strong>' + html.escape(str(envelope.get("control", ""))) +
                     '</strong> · ' + html.escape(str(envelope.get("profile", ""))) +
                     '</label><span>' + html.escape(row["state"]) + '</span><details><summary>Exact operation and scope</summary><pre>' +
                     html.escape(encoded) + '</pre><p>Action digest: <code>' + digest +
                     '</code></p></details></article>')
    return '''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kin controls — review packet</title><style>
body{font:16px/1.55 system-ui;margin:2rem auto;max-width:850px;padding:0 1rem;background:#111827;color:#f3f4f6}
article{background:#1f2937;border:1px solid #374151;border-radius:12px;padding:1rem;margin:1rem 0}
span{float:right;color:#a7f3d0}button,select{font:inherit;padding:.6rem;margin:.3rem;border-radius:8px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#111827;padding:1rem}code{overflow-wrap:anywhere}
summary{cursor:pointer;margin-top:.7rem}.note{color:#cbd5e1}input{width:1.2rem;height:1.2rem}
</style><h1>Controls on rails</h1><p>Review a batch. Open any operation for its exact scope.</p>
<p class="note">Offline review packet. Exporting a selection does not execute or authorize anything.
The authenticated owner route must verify every selected digest against the current policy.</p>
<button id="select">Select all pending</button><select id="decision"><option value="approve">Approve selection</option>
<option value="reject">Reject selection</option></select><button id="export">Export selection</button>
<p id="status" role="status"></p>''' + ''.join(cards) + '''<script>
const boxes=[...document.querySelectorAll('input[type=checkbox]:not(:disabled)')];
document.getElementById('select').onclick=()=>boxes.forEach(b=>b.checked=true);
document.getElementById('export').onclick=()=>{
 const selections=boxes.filter(b=>b.checked).map(b=>({request_id:b.dataset.id,digest:b.dataset.digest}));
 if(!selections.length){document.getElementById('status').textContent='Select an operation first.';return;}
 const packet={schema:'kin.review-selection/1',decision:document.getElementById('decision').value,selections};
 const url=URL.createObjectURL(new Blob([JSON.stringify(packet,null,2)+'\\n'],{type:'application/json'}));
 const a=document.createElement('a');a.href=url;a.download='kin-review-selection.json';a.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
 document.getElementById('status').textContent='Exported '+selections.length+' selections. No operations executed.';
};</script></html>'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="bounded pending() JSON from the trusted broker")
    parser.add_argument("output", type=Path, help="offline HTML review packet")
    args = parser.parse_args()
    raw = args.input.read_bytes()
    if len(raw) > 2_000_000:
        parser.error("input too large")
    args.output.write_text(render(json.loads(raw)), encoding="utf-8")
