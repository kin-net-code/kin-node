import {model,activate} from './activation.mjs';
import assert from 'node:assert/strict';
const data=[["code software tests",["engineering"]],["security audit credentials",["security"]],["constitution policy governance",["governance"]],["paint models miniatures",["miniatures"]],["recall memory continuity",["memory"]],["code tests security audit",["engineering","security"]]];
const m=model();for(let e=0;e<400;e++)for(const [s,y] of data)m.train(s,y);
for(const [s,y] of data)assert.deepEqual(activate(m.predict(s)),y);
assert.deepEqual(activate([.5,0,0,0,0],["engineering"]),["engineering"]);
assert.deepEqual(activate([.5,0,0,0,0]),[]);
assert.throws(()=>activate([NaN,0,0,0,0]));
console.log("9 synthetic assertions passed; training-set fit only");
