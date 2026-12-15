// Offline multi-label activation experiment. No network, permissions or execution hooks.
export const labels = ["engineering","security","governance","miniatures","memory"];
export function encode(s) {
  const v = Array(128).fill(0);
  for (const w of s.toLowerCase().match(/[a-z]+/g)||[]) {
    let h=2166136261;
    for (const c of w) h=Math.imul(h^c.charCodeAt(0),16777619);
    v[(h>>>0)%128]+=1;
  }
  const n=Math.hypot(...v)||1;
  return v.map(x=>x/n);
}
const sigmoid=x=>1/(1+Math.exp(-x));
export function model(seed=42) {
  const rand=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296-.5};
  const W=Array.from({length:16},()=>Array.from({length:129},()=>rand()*.2));
  const V=labels.map(()=>Array.from({length:17},()=>rand()*.2));
  const dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0);
  function forward(s) {
    const x=[...encode(s),1], h=W.map(w=>Math.tanh(dot(w,x))), z=[...h,1];
    return {x,h,z,p:V.map(v=>sigmoid(dot(v,z)))};
  }
  return {predict:s=>forward(s).p, train(s,targets,lr=.1){
    const {x,h,z,p}=forward(s), d=p.map((a,i)=>a-Number(targets.includes(labels[i])));
    const dh=h.map((a,j)=>(1-a*a)*d.reduce((sum,e,i)=>sum+e*V[i][j],0));
    V.forEach((v,i)=>v.forEach((_,j)=>v[j]-=lr*d[i]*z[j]));
    W.forEach((w,i)=>w.forEach((_,j)=>w[j]-=lr*dh[i]*x[j]));
  }};
}
// Per-conversation state, advisory only; separate enter/exit thresholds.
export function activate(scores, previous=[], enter=.65, exit=.4){
  if(scores.length!==labels.length || scores.some(x=>!Number.isFinite(x)||x<0||x>1) || !(0<=exit&&exit<enter&&enter<=1)) throw Error("invalid activation input");
  return labels.filter((l,i)=>scores[i]>=(previous.includes(l)?exit:enter));
}
