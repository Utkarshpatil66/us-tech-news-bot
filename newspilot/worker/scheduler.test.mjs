import test from 'node:test';
import assert from 'node:assert/strict';
import {CronGate,cronSlot,runTrigger,schedulerAuthority} from './scheduler.mjs';

const SLOT=Date.parse('2026-12-12T12:03:00Z');
const interval=12*60000;
function fixture(t) {
  let now=SLOT+500;
  t.mock.method(Date,'now',()=>now);
  const store=new Map(), kv=new Map(), calls=[];
  const variables={};
  let runs=[];
  let error=null;
  t.mock.method(globalThis,'fetch',async (url,opts)=>{
    const path=new URL(url).pathname;
    calls.push({path,method:opts.method,body:opts.body?JSON.parse(opts.body):undefined});
    assert.equal(opts.headers.Authorization,'Bearer cron-test-secret');
    if(path.endsWith('/variables'))return Response.json({variables:Object.entries(variables).map(([name,value])=>({name,value}))});
    if(path.endsWith('/runs'))return Response.json({workflow_runs:runs});
    if(path.endsWith('/dispatches')) {
      if(error) throw error;
      return new Response(null,{status:204});
    }
    if(path.endsWith('/jobs'))return Response.json({jobs:[{name:'cloudflare-probe',conclusion:'success'}]});
    throw new Error('Unexpected call');
  });
  const gate=new CronGate({storage:{kv:{get:key=>structuredClone(store.get(key)),put:(key,value)=>store.set(key,structuredClone(value))},
    transactionSync:fn=>fn(),sync:async()=>{}}},{
    REPOSITORY:'owner/repo',CRON_GH_TOKEN:'cron-test-secret',
    DATA:{put:async (key,value)=>kv.set(key,JSON.parse(value))}
  });
  return {variables,calls,kv,store,run:(r)=>{runs=r;},fail:(reason)=>{error=reason;},
    tick:async (slot=SLOT)=>{now=slot+500;return (await gate.fetch(new Request('https://cron.internal/tick',{
      method:'POST',body:JSON.stringify({scheduledTime:slot})}))).json();}};
}
const dispatched=state=>state.calls.filter(c=>c.method==='POST');
test('native by default; owner and provider triggers remain distinct',async t=>{
  const f=fixture(t);
  assert.equal(schedulerAuthority(undefined),'github');
  assert.equal(schedulerAuthority('unexpected'),'invalid');
  assert.equal(cronSlot(SLOT+60000,SLOT+60500),null);
  assert.equal(cronSlot(SLOT,SLOT+6*60000),null);
  assert.equal((await f.tick()).outcome,'observing');
  assert.equal(dispatched(f).length,0);
  assert.equal(runTrigger({event:'schedule',display_title:'Cloudflare cron '+SLOT}),'schedule');
  assert.equal(runTrigger({event:'workflow_dispatch',display_title:'Cloudflare cron '+SLOT}),'cloudflare');
  assert.equal(runTrigger({event:'workflow_dispatch',display_title:'Cloudflare probe '+SLOT}),'cloudflare_probe');
  assert.equal(runTrigger({event:'workflow_dispatch',display_title:'NewsPilot owner run'}),'workflow_dispatch');
});
test('one actual probe is required before cloudflare can dispatch the production path',async t=>{
  const f=fixture(t);
  f.variables.NEWSPILOT_SCHEDULER='cloudflare';
  assert.equal((await f.tick()).outcome,'verification_required');
  f.variables.NEWSPILOT_SCHEDULER='github';
  f.variables.NEWSPILOT_CLOUDFLARE_PROBE='true';
  const slot=SLOT+interval;
  assert.equal((await f.tick(slot)).outcome,'probe_dispatched');
  assert.equal((await f.tick(slot)).outcome,'duplicate_or_busy');
  assert.deepEqual(dispatched(f)[0].body.inputs,{mode:'cloudflare-probe',scheduler_slot:String(slot)});
  f.run([{id:123,event:'workflow_dispatch',display_title:'Cloudflare probe '+slot,status:'completed',conclusion:'success'}]);
  assert.equal((await f.tick(slot+interval)).outcome,'probe_verified');
  assert.equal(dispatched(f).length,1);
  f.variables.NEWSPILOT_CLOUDFLARE_PROBE='false';
  f.variables.NEWSPILOT_SCHEDULER='cloudflare';
  assert.equal((await f.tick(slot+2*interval)).outcome,'dispatched');
  assert.equal(dispatched(f)[1].body.inputs.mode,'cloudflare-cron');
  assert.equal(f.kv.get('scheduler:latest').probe.verified,true);
  f.variables.NEWSPILOT_SCHEDULER='github';
  assert.equal((await f.tick(slot+3*interval)).outcome,'awaiting_run');
  assert.equal(dispatched(f).length,2);
});
test('a busy workflow or ambiguous dispatch never creates an immediate duplicate',async t=>{
  const f=fixture(t);
  f.variables.NEWSPILOT_CLOUDFLARE_PROBE='true';
  f.run([{id:2,event:'schedule',status:'in_progress'}]);
  assert.equal((await f.tick()).outcome,'workflow_busy');
  assert.equal(dispatched(f).length,0);
  f.run([]);
  f.fail(new Error('timeout after sending request'));
  const slot=SLOT+interval;
  assert.equal((await f.tick(slot)).outcome,'error');
  assert.equal((await f.tick(slot)).outcome,'duplicate_or_busy');
  assert.equal((await f.tick(slot+interval)).outcome,'awaiting_run');
  assert.equal((await f.tick(slot+2*interval)).outcome,'dispatch_unconfirmed');
  assert.equal(dispatched(f).length,1);
});
