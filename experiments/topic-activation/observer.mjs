// Local bounded observation buffer. No raw conversation text or remote listener.
import {labels,activate} from './activation.mjs';
export function observer({capacity=256,modelVersion,clock=()=>new Date().toISOString()}={}){
  if(!Number.isSafeInteger(capacity)||capacity<1||capacity>10000)throw Error('invalid capacity');
  if(typeof modelVersion!=='string'||!/^[a-zA-Z0-9._-]{1,80}$/.test(modelVersion))throw Error('invalid model version');
  let seq=0,records=[];
  function record(scores,previous=[],enter=.65,exit=.4){
    const active=activate(scores,previous,enter,exit);
    if(previous.some(x=>!labels.includes(x)))throw Error('unknown cluster');
    const entry={seq:++seq,time:clock(),modelVersion,enter,exit,
      clusters:labels.map((label,i)=>({label,score:scores[i],threshold:previous.includes(label)?exit:enter,
        state:active.includes(label)?(previous.includes(label)?'retained':'entered'):(previous.includes(label)?'exited':'inactive')}))};
    records.push(entry);if(records.length>capacity)records.shift();
    return {active,traceId:entry.seq};
  }
  return {record,snapshot:()=>structuredClone(records),since:(cursor=0)=>{
    if(!Number.isSafeInteger(cursor)||cursor<0||cursor>seq)throw Error('invalid cursor');
    return {cursor:seq,gap:records.length>0&&cursor<records[0].seq-1,records:structuredClone(records.filter(r=>r.seq>cursor))};
  }};
}
