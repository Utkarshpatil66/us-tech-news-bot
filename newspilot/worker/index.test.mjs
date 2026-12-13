import test from 'node:test';
import assert from 'node:assert/strict';
import worker,{addTelemetry,publishingCapacity,validControl} from './index.mjs';

const store=new Map();
const env={
  OWNER_KEY:'newsowner-test-only'.repeat(3),SESSION_KEY:'newssession-test-only'.repeat(3),
  INGEST_KEY:'testing-only',REPOSITORY:'example/news-public',GH_TOKEN:'testing-only',
  LIMIT:{limit:async()=>({success:true})},
  DATA:{get:async k=>store.get(k),put:async(k,v)=>store.set(k,JSON.parse(v)),list:async()=>({keys:[]})}
};
const request=(route,options={})=>worker.fetch(new Request('https://news.example/api/'+route,options),env);
const post=(payload,cookie='',origin='https://news.example')=>({method:'POST',headers:{origin,'content-type':'application/json',cookie},body:JSON.stringify(payload)});
test('private dashboard and controls reject anonymous and cross-origin requests',async()=>{
  assert.equal((await request('dashboard')).status,401);
  assert.equal((await request('control',post({action:'pause'}))).status,401);
  const denied=await request('login',post({secret:env.OWNER_KEY},'','https://other.example'));
  assert.equal(denied.status,403);
});
test('auth requires the owner key and issues a protected cookie',async()=>{
  assert.equal((await request('login',post({secret:'wrong'}))).status,401);
  const login=await request('login',post({secret:env.OWNER_KEY}));
  assert.equal(login.status,200);
  const setCookie=login.headers.get('set-cookie');
  for(const flag of ['Secure','HttpOnly','SameSite=Strict','Path=/'])assert.ok(setCookie.includes(flag));
  const cookie=setCookie.split(';')[0];
  assert.equal((await (await request('status',{headers:{cookie}})).json()).authenticated,true);
  assert.equal((await (await request('status',{headers:{cookie:cookie+'a'}})).json()).authenticated,false);
  assert.equal((await request('control',post({action:'limit',value:6},cookie))).status,400);
  assert.equal((await request('logout',post({},cookie))).status,200);
});
test('only permitted control inputs are accepted',()=>{
  assert.equal(validControl({action:'limit',value:5}),true);
  assert.equal(validControl({action:'limit',value:'5'}),false);
  assert.equal(validControl({action:'importance',value:59}),false);
  assert.equal(validControl({action:'importance',value:60}),true);
  assert.equal(validControl({action:'importance',value:80}),true);
  assert.equal(validControl({action:'run',url:'https://example.com'}),false);
});
test('capacity respects daily reservations, Pacific usage, and reported free Buffer quota',()=>{
  const settings={enabled:true,dailyLimit:5,aiLimit:10,timezone:'UTC'};
  const now=new Date('2026-12-12T02:00:00Z');
  const posts=[{day:'2026-12-12',status:'pending'}];
  assert.deepEqual(publishingCapacity(settings,posts,{'2026-12-11':8},6,now),{batches:8,estimate:1});
  assert.equal(publishingCapacity(settings,posts,{},undefined,now).estimate,undefined);
  assert.equal(publishingCapacity(settings,[{...posts[0],controlled_launch:true}],{},1000,now).estimate,0);
});
test('telemetry is authenticated, bounded and idempotent',async()=>{
  const started=new Date().toISOString();
  const payload={run:{id:'123-1',started,trigger:'schedule',status:'success',counts:{selected:2,other:99},bufferRemaining:982},
    stories:[{id:'story',title:'Test story',status:'selected',firstSeen:started,url:'javascript:void(0)'}]};
  const history=addTelemetry(undefined,payload);
  const result=addTelemetry(history,payload);
  assert.equal(result.days[started.slice(0,10)].selected,2);
  assert.equal(result.days[started.slice(0,10)].other,undefined);
  assert.equal(result.stories[0].url,undefined);
  assert.equal((await request('ingest',post(payload))).status,401);
  const authorized=post(payload);
  authorized.headers.authorization='Bearer '+env.INGEST_KEY;
  assert.equal((await request('ingest',authorized)).status,200);
});
test('controls persist requested and confirmed audit events and use only the intended repo and variables',async t=>{
  const login=await request('login',post({secret:env.OWNER_KEY}));
  const cookie=login.headers.get('set-cookie').split(';')[0];
  let current='true'; const actions=[];
  t.mock.method(globalThis,'fetch',async (url,opts)=>{
    actions.push([url,opts.method]);
    assert.equal(url,'https://api.github.com/repos/example/news-public/actions/variables/ENABLE_TECH_PUBLISHING');
    if(opts.method==='PATCH'){current=JSON.parse(opts.body).value;return new Response(null,{status:204});}
    return Response.json({name:'ENABLE_TECH_PUBLISHING',value:current});
  });
  const audit=[];
  const original=env.DATA.put;
  env.DATA.put=async(_k,_v,options)=>audit.push(options.metadata.outcome);
  try {
    assert.equal((await request('control',post({action:'pause'},cookie))).status,200);
    assert.deepEqual(actions.map(([,method])=>method),['GET','PATCH','GET']);
    assert.deepEqual(audit,['requested','confirmed']);
  } finally {env.DATA.put=original;}
});
