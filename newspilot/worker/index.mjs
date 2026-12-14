import {runTrigger,schedulerAuthority} from './scheduler.mjs';
export {CronGate} from './scheduler.mjs';

const COOKIE = '__Host-newspilot';
const encoder = new TextEncoder();
const stats = ['discovered','selected','rejected','duplicates','image_unavailable','buffer_calls','image_uploads','gemini_batches','gemini_requests','feed_failures','outside_freshness','source_or_caption_filtered','invalid_evaluations','thin_rss','article_evidence_added','article_evidence_unavailable','eligibility_rejected','evidence_rejected','score_sum','score_count','unique_candidates','cached_decisions','cache_only_runs','newly_evaluated','newly_eligible'];
const BASE_HEADERS = {'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'"};
const clean = (value, max = 200) => typeof value === 'string' ? value.slice(0,max) : '';
const int = (value,min,max) => Number.isInteger(value) && value >= min && value <= max;
const configured = env => Boolean(env.DATA && env.LIMIT && env.REPOSITORY && env.OWNER_KEY?.length >= 32 && env.SESSION_KEY?.length >= 32 && env.GH_TOKEN);
const json = (value,status=200,extra={}) => Response.json(value,{status,headers:{...BASE_HEADERS,...extra}});
const failure = (error,status) => json({error},status);
const unix = () => Math.floor(Date.now()/1000);
const base64 = bytes => btoa(String.fromCharCode(...bytes)).replaceAll('+','-').replaceAll('/','_').replace(/=+$/,'');
function safeUrl(value) {
  try {const u=new URL(value); return u.protocol==='https:'&&!u.username&&!u.password?u.href:undefined;} catch {return undefined;}
}
async function equal(a,b) {
  const [x,y] = await Promise.all([crypto.subtle.digest('SHA-256',encoder.encode(a)),crypto.subtle.digest('SHA-256',encoder.encode(b))]);
  const left=new Uint8Array(x), right=new Uint8Array(y);
  return left.reduce((result,byte,i)=>result|(byte^right[i]),0)===0;
}
async function signature(payload,secret) {
  const key=await crypto.subtle.importKey('raw',encoder.encode(secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  return base64(new Uint8Array(await crypto.subtle.sign('HMAC',key,encoder.encode(payload))));
}
async function auth(request,env) {
  const token=request.headers.get('Cookie')?.split(';').map(x=>x.trim()).find(v=>v.startsWith(COOKIE+'='))?.slice(COOKIE.length+1);
  if(!token||token.length>160)return false;
  const [exp,nonce,sig,...extra]=token.split('.');
  if(extra.length||!/^\d{10}$/.test(exp)||!/^[\w-]{22}$/.test(nonce||'')||!/^[\w-]{43}$/.test(sig||'')||Number(exp)<=unix()||Number(exp)>unix()+86400)return false;
  return equal(sig,await signature(exp+'.'+nonce,env.SESSION_KEY));
}
function sessionCookie(value,age) {return COOKIE+'='+value+'; Max-Age='+age+'; Path=/; HttpOnly; Secure; SameSite=Strict';}
async function body(request,max) {
  if (request.headers.get('Content-Type')?.split(';')[0] !== 'application/json') throw new Error('Expected JSON.');
  if (Number(request.headers.get('Content-Length')) > max) throw new Error('Request is too large.');
  const reader=request.body?.getReader();
  if(!reader)throw new Error('Request body required.');
  const decoder=new TextDecoder();let data='',length=0;
  for(;;){const next=await reader.read();if(next.done)break;length+=next.value.byteLength;if(length>max){await reader.cancel();throw new Error('Request is too large.');}data+=decoder.decode(next.value,{stream:true});}
  const value=JSON.parse(data+decoder.decode());
  if(!value||Array.isArray(value)||typeof value!=='object')throw new Error('Expected an object.');
  return value;
}
async function gh(env,path,options={}) {
  const response=await fetch('https://api.github.com/repos/'+env.REPOSITORY+path,{
    redirect:'error',method:options.method||'GET',headers:{
      Authorization:'Bearer '+env.GH_TOKEN,'User-Agent':'NewsPilot','X-GitHub-Api-Version':'2022-11-28',
      Accept:'application/vnd.github+json',...(options.body?{'Content-Type':'application/json'}:{})
    },body:options.body?JSON.stringify(options.body):undefined});
  if(!response.ok&&!(options.allowMissing&&response.status===404))throw new Error('GitHub request failed ('+response.status+').');
  if(response.status===204||response.status===404)return null;
  return response.json();
}
const limits={limit:['TECH_DAILY_LIMIT',1,5],importance:['TECH_IMPORTANCE_THRESHOLD',60,100]};
const defaults={dailyLimit:5,aiLimit:10,importance:60};
async function repoSettings(env) {
  const result=await gh(env,'/actions/variables?per_page=50');
  const vars=Object.fromEntries(result.variables.map(v=>[v.name,v.value]));
  return {enabled:vars.ENABLE_TECH_PUBLISHING==='true',emergency:vars.NEWSPILOT_EMERGENCY_STOP==='true',
    scheduler:schedulerAuthority(vars.NEWSPILOT_SCHEDULER),
    dailyLimit:Number(vars.TECH_DAILY_LIMIT||defaults.dailyLimit),aiLimit:Number(vars.TECH_AI_DAILY_LIMIT||defaults.aiLimit),
    importance:Number(vars.TECH_IMPORTANCE_THRESHOLD||defaults.importance), timezone:vars.BOT_TIMEZONE||'UTC'};
}
async function setVariable(env,name,value) {
  const path='/actions/variables/'+name;
  const existing=await gh(env,path,{allowMissing:true});
  await gh(env,existing?path:'/actions/variables',{method:existing?'PATCH':'POST',body:{name,value:String(value)}});
  const confirmed=await gh(env,path);
  if(String(confirmed?.value)!==String(value))throw new Error('GitHub did not confirm the new value.');
}
export function validControl(payload) {
  if (Object.keys(payload).some(key=>!['action','value'].includes(key))) return false;
  const limit=limits[payload.action];
  return limit ? int(payload.value,limit[1],limit[2]) : ['pause','resume','emergency','run'].includes(payload.action)&&payload.value===undefined;
}
async function control(env,payload) {
  const {action,value}=payload;
  if(action==='run'){
    const status=await repoSettings(env);
    if(!status.enabled||status.emergency)throw new Error('Resume publishing before requesting a run.');
    await gh(env,'/actions/workflows/news_bot.yml/dispatches',{method:'POST',body:{ref:env.DEFAULT_BRANCH||'main',inputs:{mode:'newspilot-run'}}});
    return 'GitHub accepted the run. Delivery is reported separately.';
  }
  if(action==='pause')await setVariable(env,'ENABLE_TECH_PUBLISHING',false);
  if(action==='emergency'){
    await setVariable(env,'NEWSPILOT_EMERGENCY_STOP',true);
    await setVariable(env,'ENABLE_TECH_PUBLISHING',false);
  }
  if(action==='resume'){
    await setVariable(env,'ENABLE_TECH_PUBLISHING',true);
    await setVariable(env,'NEWSPILOT_EMERGENCY_STOP',false);
  }
  if(limits[action])await setVariable(env,limits[action][0],value);
  return 'GitHub confirmed the updated setting.';
}
export function addTelemetry(ledger,payload,now=new Date()) {
  const history=ledger||{runs:[],stories:[],days:{}};
  const incoming=payload.run;
  if(!incoming||typeof incoming.id!=='string'||!/^\d+-\d+$/.test(incoming.id)
      ||!['schedule','workflow_dispatch'].includes(incoming.trigger)||!Number.isFinite(Date.parse(incoming.started))
      ||!['success','failure','cancelled','skipped'].includes(incoming.status))throw new Error('Invalid run.');
  const day=incoming.started.slice(0,10), cutoff=new Date(now-30*86400000).toISOString().slice(0,10);
  if(day<cutoff||day>new Date(+now+86400000).toISOString().slice(0,10))throw new Error('Run is outside the telemetry window.');
  history.days=Object.fromEntries(Object.entries(history.days).filter(([key])=>key>=cutoff));
  const bucket=history.days[day]||{_ids:[]};
  if(bucket._ids.includes(incoming.id))return history;
  if(bucket._ids.length>=240)throw new Error('Daily telemetry limit reached.');
  bucket._ids.push(incoming.id);
  const counts={};
  for(const key of [...stats,'gemini_deferred','buffer_scheduled','publications_confirmed','breaking_batches','breaking_shortlisted','unconfirmed_incidents'])if(int(incoming.counts?.[key],0,100000)){
    counts[key]=incoming.counts[key];bucket[key]=(bucket[key]||0)+counts[key];
  }
  history.days[day]=bucket;
  history.runs=[{id:incoming.id,trigger:incoming.trigger,status:incoming.status,started:incoming.started,
    finished:clean(incoming.finished,40),counts,error:clean(incoming.error,80),url:safeUrl(incoming.url),
    outcome:clean(incoming.outcome,120),
    feeds:Object.fromEntries(Object.entries(incoming.feeds||{}).slice(0,48)
      .filter(([name,values])=>name.length<=80&&Array.isArray(values)&&values.length===2&&values.every(value=>int(value,0,10000)))),
    ...(int(incoming.editorialThreshold,60,100)?{editorialThreshold:incoming.editorialThreshold}:{}),
    ...(int(incoming.bufferRemaining,0,1000000)?{bufferRemaining:incoming.bufferRemaining}:{})},
    ...history.runs.filter(r=>r.started.slice(0,10)>=cutoff)].slice(0,80);
  const stories=(Array.isArray(payload.stories)?payload.stories:[]).slice(0,12).map(s=>({
    id:clean(s.id,64),title:clean(s.title,240),source:clean(s.source,90),url:safeUrl(s.url),
    firstSeen:clean(s.firstSeen,40),status:clean(s.status,32),score:int(s.score,0,100)?s.score:undefined,
    image:safeUrl(s.image),reason:clean(s.reason,120),company:clean(s.company,60),category:clean(s.category,60)
  })).filter(s=>s.id&&s.title&&Number.isFinite(Date.parse(s.firstSeen)));
  const current=new Set(stories.map(s=>s.id));
  history.stories=[...stories,...history.stories.filter(s=>!current.has(s.id)&&s.firstSeen.slice(0,10)>=cutoff)].slice(0,160);
  return history;
}
function cleanPost(p) {
  const image=p.image||{};
  return {headline:clean(p.headline,280),status:clean(p.status,30),scheduled_at:clean(p.scheduled_at,40),
    published_at:clean(p.published_at,40),external_link:safeUrl(p.external_link),verified_source:safeUrl(p.verified_source),
    article_urls:(Array.isArray(p.article_urls)?p.article_urls:[]).slice(0,4).map(safeUrl).filter(Boolean),
    image:{url:safeUrl(image.url),article_url:safeUrl(image.article_url),permission_url:safeUrl(image.permission_url),credit:clean(image.credit,140)}};
}
function dayAt(now,timezone) {
  const parts=new Intl.DateTimeFormat('en',{year:'numeric',month:'2-digit',day:'2-digit',timeZone:timezone}).formatToParts(now);
  return ['year','month','day'].map(type=>parts.find(part=>part.type===type)?.value).join('-');
}
export function editorialQuota(now, used, limit, limitedDay) {
  const zone='America/Los_Angeles', today=dayAt(now,zone);
  let left=Math.floor(+now/60000), right=left+27*60;
  while(right-left>1) {
    const middle=Math.floor((left+right)/2);
    if(dayAt(new Date(middle*60000),zone)===today)left=middle;
    else right=middle;
  }
  const providerLimited=limitedDay===today;
  return {used,limit,remaining:providerLimited?0:Math.max(0,limit-used),
    nextReset:new Date(right*60000).toISOString(),providerLimited};
}
export function publishingCapacity(settings,posts,aiUsage,bufferRemaining,now=new Date()) {
  const pacific=dayAt(now,'America/Los_Angeles');
  const batches=aiUsage[pacific]||0;
  if(!settings.enabled||settings.emergency)return {batches,estimate:0};
  if(!Number.isFinite(bufferRemaining))return {batches,estimate:undefined};
  const day=dayAt(now,settings.timezone||'UTC');
  const todays=posts.filter(p=>p.day===day&&p.status!=='rejected');
  const ceiling=todays.some(p=>p.controlled_launch)?1:settings.dailyLimit;
  return {batches,estimate:Math.max(0,Math.min(ceiling-todays.length,settings.aiLimit-batches,
    Math.floor((bufferRemaining-1)/5)))};
}
async function dashboard(env) {
  const [work,runs,settings,doc,ledger,audits,scheduler]=await Promise.all([
    gh(env,'/actions/workflows/news_bot.yml'),gh(env,'/actions/workflows/news_bot.yml/runs?per_page=50'),
    repoSettings(env),gh(env,'/contents/data/state.json'),env.DATA.get('telemetry','json'),
    env.DATA.list({prefix:'audit:',limit:20}),env.DATA.get('scheduler:latest','json')]);
  const state=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(doc.content.replace(/\s/g,'')),x=>x.charCodeAt(0))));
  const rows=runs.workflow_runs.map(r=>{
    const detail=ledger?.runs.find(l=>l.id===String(r.id)+'-'+String(r.run_attempt));
    return {...detail,id:String(r.id),trigger:runTrigger(r),status:r.conclusion||r.status,
      started:r.run_started_at||r.created_at, finished:r.status==='completed'?r.updated_at:undefined,
      duration:r.status==='completed'&&r.run_started_at?Math.max(0,Math.round((Date.parse(r.updated_at)-Date.parse(r.run_started_at))/1000)):undefined,
      url:r.html_url};
  });
  const desk=state.tech_news||{};
  const posts=(desk.posts||[]).slice(-200);
  const latest=new Map(posts.map(p=>[p.cluster_id,p]));
  const stories=(ledger?.stories||[]).map(story=>{
    const match=latest.get(story.id);
    if(!match)return story;
    const status={published:'published',needs_review:'failed',rejected:'failed',pending:'pending',scheduled:'scheduled'}[match.status];
    return {...story,status:status||story.status,image:safeUrl(match.image?.url)||story.image};
  });
  const bufferRemaining=ledger?.runs.find(r=>r.bufferRemaining!=null)?.bufferRemaining;
  const capacity=publishingCapacity(settings,desk.posts||[],desk.ai_usage||{},bufferRemaining);
  const now=new Date();
  const delivered=(desk.posts||[]).filter(p=>p.status==='published'&&Number.isFinite(Date.parse(p.published_at)));
  const lastPublished=delivered.map(p=>p.published_at).sort().at(-1);
  const publishing={target:Math.min(5,settings.dailyLimit),lastPublished,
    today:delivered.filter(p=>dayAt(new Date(p.published_at),settings.timezone)===dayAt(now,settings.timezone)).length};
  return {private:true,updated:new Date().toISOString(),workflow:work.state,settings,
    runs:rows,posts:posts.map(cleanPost),stories,
    days:Object.fromEntries(Object.entries(ledger?.days||{}).map(([day,{_ids,...counts}])=>[day,counts])),
    bufferRemaining, geminiBatchesPacific:capacity.batches, estimatedCapacity:capacity.estimate,
    editorialQuota:editorialQuota(now,capacity.batches,settings.aiLimit,desk.gemini_limited_day),
    scheduler,publishing,
    audit:audits.keys.map(item=>item.metadata).filter(Boolean)};
}
export default {
  async scheduled(controller,env) {
    const gate=env.CRON_GATE.get(env.CRON_GATE.idFromName('news-bot'));
    await gate.fetch('https://cron.internal/tick',{
      method:'POST',body:JSON.stringify({scheduledTime:controller.scheduledTime})
    });
  },
  async fetch(request,env) {
  const url=new URL(request.url), path=url.pathname;
  if(!path.startsWith('/api/')) return env.ASSETS.fetch(request);
  if(path==='/api/status'&&request.method==='GET')return json({configured:configured(env),authenticated:configured(env)&&await auth(request,env)});
  if(!configured(env))return failure('Private service is not configured.',503);
  const ip=request.headers.get('CF-Connecting-IP')||'unknown';
  if(!(await env.LIMIT.limit({key:path==='\/api/login'?'login:'+ip:'request:'+ip})).success)return failure('Too many requests. Try again in a minute.',429);
  if(path==='/api/ingest'&&request.method==='POST'){
    if(!env.INGEST_KEY||!await equal(request.headers.get('Authorization')||'','Bearer '+env.INGEST_KEY))return failure('Unauthorized.',401);
    try{
      const payload=await body(request,50000);
      const ledger=addTelemetry(await env.DATA.get('telemetry','json'),payload);
      await env.DATA.put('telemetry',JSON.stringify(ledger));
      return json({accepted:true});
    }catch{return failure('Telemetry could not be saved.',422);}
  }
  if(request.method==='POST'&&request.headers.get('Origin')!==url.origin)return failure('Origin not allowed.',403);
  if(path==='/api/login'&&request.method==='POST'){
    try{
      const {secret}=await body(request,1024);
      if(typeof secret!=='string'||!await equal(secret,env.OWNER_KEY))return failure('The access key is incorrect.',401);
      const payload=(unix()+86400)+'.'+base64(crypto.getRandomValues(new Uint8Array(16)));
      return json({authenticated:true},200,{'Set-Cookie':sessionCookie(payload+'.'+await signature(payload,env.SESSION_KEY),86400)});
    }catch{return failure('Invalid sign-in request.',400);}
  }
  if(!await auth(request,env))return failure('Owner sign-in required.',401);
  if(path==='/api/logout'&&request.method==='POST')return json({ok:true},200,{'Set-Cookie':sessionCookie('',0)});
  if(path==='/api/dashboard'&&request.method==='GET'){
    try{return json(await dashboard(env));}catch{return failure('GitHub data is temporarily unavailable.',502);}
  }
  if(path==='/api/control'&&request.method==='POST'){
    let payload;
    try{payload=await body(request,1024);}catch{return failure('Invalid control request.',400);}
    if(!validControl(payload))return failure('Invalid action or value.',400);
    if(!(await env.LIMIT.limit({key:'control:owner'})).success)return failure('Too many control requests.',429);
    const at=new Date().toISOString();
    const key='audit:'+String(9999999999999-Date.now()).padStart(13,'0')+':'+crypto.randomUUID();
    const entry={action:payload.action,at,value:payload.value};
    try{
      await env.DATA.put(key,'requested',{expirationTtl:2592000,metadata:{...entry,outcome:'requested'}});
      const message=await control(env,payload);
      // A distinct key avoids the KV same-key write limit on quick requests.
      await env.DATA.put(key+':result','confirmed',{expirationTtl:2592000,metadata:{...entry,outcome:'confirmed'}});
      return json({message});
    }catch(error){
      try{await env.DATA.put(key+':result','unconfirmed',{expirationTtl:2592000,metadata:{...entry,outcome:'unconfirmed'}});}catch{/* Keep the original audit entry. */}
      return failure(clean(error.message,120)||'GitHub could not confirm the action.',502);
    }
  }
  return failure('Unknown endpoint.',404);
}};
