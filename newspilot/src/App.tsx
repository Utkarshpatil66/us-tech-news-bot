import { useEffect, useMemo, useRef, useState } from 'react';
import { Activity, ArrowDownRight, ArrowDownToLine, ArrowLeft, ArrowRight, ArrowUpRight, BarChart3, CircleAlert, Clock3, CloudOff, Compass, ExternalLink, Gauge, Layers3, LockKeyhole, Menu, Newspaper, Pause, Play, Radio, RefreshCw, Search, Settings, ShieldCheck, Sparkles, Zap, X, type LucideIcon } from 'lucide-react';
import { BRAND, display, formatDate, imageUrl, isDelivered, privateRequest, publicDashboard, readPublicCache, safeUrl, schedulerStatus, triggerLabel, utcDay, xPermalink, type Dashboard, type Post, type Run, type Story } from './data';

type Tab = 'Home' | 'News' | 'Posts' | 'Analytics' | 'Settings';
type Sheet = { title:string; description?:string; action?:string; value?:number; url?:string; image?:string; imageOnly?:boolean; details?: [string,string][] };
const tabs: [Tab,LucideIcon][] = [['Home',Compass],['News',Newspaper],['Posts',Layers3],['Analytics',BarChart3],['Settings',Settings]];
const rangeLabels = ['Today','7 days','30 days','All time'];
const statusLabel = (status:string) => ({published:'Delivered',scheduled:'Scheduled in Buffer',pending:'Delivery uncertain',needs_review:'Needs review',rejected:'Rejected',failure:'Failed',image_unavailable:'Image unavailable',success:'Succeeded'}[status] || status.replaceAll('_',' '));
const deliveryLabel = (post:Post) => isDelivered(post) ? (xPermalink(post) ? 'Delivered · X link' : 'Sent · Buffer reported') : statusLabel(post.status);

function Flag({children,tone='neutral'}:{children:React.ReactNode;tone?:string}) {return <span className={'flag '+tone}><i/>{children}</span>;}
function Blank({icon:Icon=Layers3,title,description}:{icon?:LucideIcon;title:string;description:string}) {
  return <div className="blank"><span className="blank-icon"><Icon size={22}/></span><h3>{title}</h3><p>{description}</p></div>;
}
function ImageView({url,alt,onClick}:{url?:string;alt:string;onClick?:()=>void}) {
  const [failed,setFailed]=useState(false);
  useEffect(()=>setFailed(false),[url]);
  if (!url || failed) return <div className="image-placeholder" aria-label="Image unavailable"><Layers3 size={25}/></div>;
  const img=<img alt={alt} src={url} loading="lazy" referrerPolicy="no-referrer" onError={()=>setFailed(true)}/>;
  return onClick ? <button className="image-button" onClick={onClick} aria-label="Open image preview">{img}</button> : img;
}
function Ring({tone}:{tone:string}) {
  const dots = useMemo(()=>Array.from({length:240},(_,i)=>{
    const angle=i*2.3999632297, r=75+((i*73)%61)/2, strength=.15+((i*27)%13)/21;
    return {cx:120+Math.cos(angle)*r,cy:120+Math.sin(angle)*r,r:(i%15===0?1.7:1),opacity:strength};
  }),[]);
  return <svg className={'ring '+tone} viewBox="0 0 240 240" aria-hidden="true">
    <circle cx="120" cy="120" r="72" className="orbit"/><circle cx="120" cy="120" r="111" className="orbit"/>
    <g className="particle-core">{dots.map((dot,i)=><circle key={i} {...dot}/>)}</g>
    <g className="particle-sweep">{dots.filter(d=>d.cx>152&&d.cy<146).map((dot,i)=><circle key={i} {...dot} opacity={Math.min(1,dot.opacity+.42)} r={dot.r+0.45}/>)}</g>
  </svg>;
}
function Counter({value}:{value?:number|null}) {
  const [shown,setShown]=useState(value);
  useEffect(()=>{
    if (value==null || matchMedia('(prefers-reduced-motion: reduce)').matches) { setShown(value); return; }
    const start=performance.now();
    let frame:number;
    function animate(now:number) { const p=Math.min(1,(now-start)/430);setShown(Math.round(value!*(1-(1-p)**3)));if(p<1)frame=requestAnimationFrame(animate); }
    frame=requestAnimationFrame(animate); return()=>cancelAnimationFrame(frame);
  },[value]);
  return <>{display(shown)}</>;
}
type Metric={label:string;value?:number|null;unit?:string;note:string;icon:LucideIcon;color:string};
function Metrics({metrics,open}:{metrics:Metric[];open:(s:Sheet)=>void}) {
  const ref=useRef<HTMLDivElement>(null);
  const [selected,setSelected]=useState(0);
  return <><div className="metric-scroll" ref={ref} onScroll={e=>{
    const el=e.currentTarget; const first=el.children[0] as HTMLElement; if(first) setSelected(Math.min(metrics.length-1,Math.round(el.scrollLeft/(first.offsetWidth+12))));
  }}>
    {metrics.map(({label,value,unit,note,icon:Icon,color})=><button className={'metric '+color} key={label} onClick={()=>open({title:label,description:note,details:[['Value',display(value)+(value!=null?(unit||''):'')]]})}>
      <span className="metric-label"><Icon size={16}/>{label}<ArrowUpRight className="metric-arrow" size={13}/></span>
      <span className="metric-value"><Counter value={value}/><small>{value!=null?unit:''}</small></span><span className="metric-note">{note}</span>
    </button>)}
  </div><div className="pagination" aria-label="Metric pages">{metrics.map((m,i)=><button key={m.label} type="button" aria-label={m.label} aria-current={selected===i} onClick={()=>ref.current?.children[i]?.scrollIntoView({behavior:'smooth',block:'nearest',inline:'start'})}/>)}</div></>;
}
function runSheet(r:Run):Sheet { return {title:statusLabel(r.status), description:[r.outcome,r.error].filter(Boolean).join(" · "), url:safeUrl(r.url),details:[['Trigger',triggerLabel(r.trigger)],['Started',formatDate(r.started)],['Completed',formatDate(r.finished)],['Duration',r.duration==null?'Unavailable':String(r.duration)+'s'],...Object.entries(r.counts||{}).map(([k,v])=>[k.replaceAll('_',' '),String(v)] as [string,string]),...Object.entries(r.feeds||{}).map(([name,[total,fresh]])=>[name,fresh+" fresh / "+total+" fetched"] as [string,string])]}; }
function postSheet(p:Post):Sheet {return {title:p.headline,image:imageUrl(p),description:p.error,url:xPermalink(p),details:[['Status',deliveryLabel(p)],['Published',formatDate(p.published_at)],['Credit',p.image?.credit||'Unavailable'],['Image source',safeUrl(p.image?.permission_url)||safeUrl(p.image?.url)||'Unavailable'],['Original story',safeUrl(p.verified_source)||safeUrl(p.image?.article_url)||safeUrl(p.article_urls?.[0])||'Unavailable']]};}

function Home({data,open}:{data?:Dashboard;open:(s:Sheet)=>void}) {
  const state=schedulerStatus(data);
  const posts=data?.posts||[];
  const today=posts.filter(p=>isDelivered(p)&&utcDay(p.published_at!)===utcDay()).length;
  const desk=data?.publishing;
  const execution=data?.runs.find(run=>['cloudflare','schedule'].includes(run.trigger)&&run.outcome);
  const latestThreshold=data?.runs.find(run=>['cloudflare','schedule'].includes(run.trigger)&&run.editorialThreshold)?.editorialThreshold;
  const elapsed=desk?.lastPublished ? Math.max(0,Math.floor((Date.now()-Date.parse(desk.lastPublished))/60000)) : undefined;
  const decided=posts.filter(p=>['published','failed','needs_review'].includes(p.status));
  const daily=data?.days?.[utcDay()];
  const quota=data?.editorialQuota;
  const candidateRun=data?.runs.find(r=>r.counts?.unique_candidates!=null);
  const metrics:Metric[]=[
    {label:'Published today',value:data?(desk?.today??today):undefined,icon:Zap,note:desk?'Daily target '+desk.target+' · Delivered to X':'Delivered to X · UTC',color:'violet'},
    {label:'Hours since delivery',value:elapsed==null?undefined:Math.round(elapsed/6)/10,icon:Clock3,note:'Since last confirmed X post',color:'blue'},
    {label:'Editorial threshold',value:latestThreshold,icon:Newspaper,note:'Latest automatic review',color:'mint'},
    {label:'Stories discovered',value:daily?.discovered,icon:Newspaper,note:'Today · cluster observations',color:'mint'},
    {label:'Editorially accepted',value:daily?.selected,icon:Newspaper,note:'Today · passing decisions',color:'mint'},
    {label:'Editorially rejected',value:daily?.rejected,icon:Newspaper,note:'Today · candidate decisions',color:'blue'},
    {label:'Average editorial score',value:daily?.score_count?Math.round(daily.score_sum/daily.score_count):undefined,icon:Gauge,note:'Today · newly scored candidates',color:'blue'},
    {label:'Image failures',value:daily?.image_unavailable,icon:Newspaper,note:'Today · no authorized match',color:'blue'},
    {label:'Delivery success',value:decided.length?Math.round(100*decided.filter(isDelivered).length/decided.length):undefined,unit:'%',icon:ShieldCheck,note:'Of recorded delivery outcomes',color:'blue'},
    {label:'Buffer remaining',value:data?.bufferRemaining,icon:Layers3,note:'Latest reported 30-day quota',color:'mint'},
    {label:'Gemini batches used',value:quota?.used??data?.geminiBatchesPacific,icon:Sparkles,note:'Of '+display(quota?.limit??data?.settings.aiLimit)+' · Pacific day',color:'violet'},
    {label:'Editorial batches remaining',value:quota?.remaining,icon:Sparkles,note:quota?'Resets '+formatDate(quota.nextReset):'Pacific midnight',color:'violet'},
    {label:'Unique candidates',value:candidateRun?.counts?.unique_candidates,icon:Newspaper,note:'Latest shortlist',color:'mint'},
    {label:'Cached decisions',value:daily?.cached_decisions,icon:Newspaper,note:'Today · reused verdicts',color:'mint'},
    {label:'Newly evaluated',value:daily?.newly_evaluated,icon:Newspaper,note:'Today · sent to Gemini',color:'blue'},
    {label:'Editorial acceptance',value:daily?.newly_evaluated?Math.round(100*(daily.newly_eligible??0)/daily.newly_evaluated):undefined,unit:'%',icon:Gauge,note:'Today · new evaluations',color:'blue'},
    {label:'Publishing capacity',value:data?.estimatedCapacity,icon:Gauge,note:'Estimate based on quotas and ceiling',color:'blue'}
  ];
  const activity=[
    ...posts.map(p=>({at:p.published_at||p.scheduled_at||'',label:p.headline,sub:deliveryLabel(p),show:()=>open(postSheet(p)),icon:Zap})),
    ...(data?.runs||[]).map(r=>({at:r.started,label:triggerLabel(r.trigger)+' execution',sub:statusLabel(r.status),show:()=>open(runSheet(r)),icon:Activity})),
    ...(data?.stories||[]).filter(s=>['image_unavailable','failed','duplicate','rejected','deferred'].includes(s.status)).map(s=>({at:s.firstSeen,label:s.title,sub:statusLabel(s.status),show:()=>open(storySheet(s)),icon:Newspaper}))
  ].sort((a,b)=>b.at.localeCompare(a.at)).slice(0,5);
  return <div className="home">
    <section className="system glass"><div className="system-top"><span><Radio size={14}/> {data?.settings.scheduler==='cloudflare'?'Cloudflare automation':'Automation'}</span><Flag tone={state.tone}>{state.label}</Flag></div>
      <div className="signal"><Ring tone={state.tone}/><div className="signal-text"><span>System health</span><strong>{state.label}</strong><small>{state.detail}</small>{execution?.outcome&&<small>{execution.outcome}</small>}</div></div>
      <div className="system-times"><div><Clock3 size={15}/><span>Last scheduled success<strong>{formatDate(state.lastSuccess)}</strong></span></div><div><ArrowRight size={15}/><span>Next cron window<strong>{formatDate(state.next)}</strong></span></div></div>
    </section>
    <section><div className="section-title"><h2>At a glance</h2><span>Swipe metrics</span></div><Metrics metrics={metrics} open={open}/></section>
    <section><div className="section-title"><h2>Recent activity</h2></div>
      {activity.length?<div className="activity glass">{activity.map((item,i)=><button key={i} className="list-row" onClick={item.show}><span className="row-icon"><item.icon size={17}/></span><span className="row-copy"><strong>{item.label}</strong><small>{item.sub} · {formatDate(item.at)}</small></span><ArrowUpRight size={15}/></button>)}</div>:<Blank icon={Activity} title="No activity yet" description="Run and delivery events will appear here when available."/>}
    </section>
  </div>;
}
function storySheet(s:Story):Sheet {return {title:s.title,description:s.reason,image:s.image,url:s.url,details:[['Source',s.source],['Discovered',formatDate(s.firstSeen)],['Editorial status',statusLabel(s.status)],['Importance',display(s.score)],['Company',s.company||'Unavailable'],['Category',s.category||'Unavailable'],['Image',s.image?'Selected':s.status==='image_unavailable'?'Unavailable':'Not recorded']]};}
function Filters({values,current,onChange,label}:{values:string[];current:string;onChange:(v:string)=>void;label:string}) {
  return <div className="segments" aria-label={label}>{values.map(v=><button className={current===v?'on':''} key={v} aria-pressed={current===v} onClick={()=>onChange(v)}>{v}</button>)}</div>;
}
const inRange=(at:string|undefined,range:string)=>Boolean(at)&&(range==='All time'||(range==='Today'?utcDay(at!)===utcDay():Date.parse(at!)>=Date.now()-(range==='7 days'?7:30)*86400000));
function News({data,open}:{data?:Dashboard;open:(s:Sheet)=>void}) {
  const [query,setQuery]=useState(''),[status,setStatus]=useState('All'),[category,setCategory]=useState('All categories'),[range,setRange]=useState('All time'),[order,setOrder]=useState('Recent');
  const rows=data?.stories||[];
  const categories=Array.from(new Set(rows.flatMap(s=>s.category?[s.category]:[])));
  const statuses=Array.from(new Set(rows.map(s=>statusLabel(s.status))));
  const filtered=rows.filter(s=>(status==='All'||statusLabel(s.status)===status)&&(category==='All categories'||s.category===category)&&inRange(s.firstSeen,range)&&[s.title,s.source,s.company].join(' ').toLowerCase().includes(query.toLowerCase()))
    .sort((a,b)=>order==='Importance'?(b.score??-1)-(a.score??-1):b.firstSeen.localeCompare(a.firstSeen));
  return <section><div className="page-title"><h1>News intelligence</h1><p>Follow stories from discovery to editorial decision.</p></div>
    <label className="search glass"><Search size={17}/><input placeholder="Search headlines or sources" value={query} onChange={e=>setQuery(e.target.value)}/></label>
    <Filters values={['All',...statuses]} current={status} onChange={setStatus} label="Story status"/>
    <div className="filter-bar"><label><span>Category</span><select value={category} onChange={e=>setCategory(e.target.value)}>{['All categories',...categories].map(v=><option key={v}>{v}</option>)}</select></label><label><span>Date</span><select value={range} onChange={e=>setRange(e.target.value)}>{rangeLabels.map(v=><option key={v}>{v}</option>)}</select></label><label><span>Sort</span><select value={order} onChange={e=>setOrder(e.target.value)}><option>Recent</option><option>Importance</option></select></label></div>
    {filtered.length?<div className="news-list">{filtered.map(s=><button key={s.id} className="news-story glass" onClick={()=>open(storySheet(s))}><span className="news-thumb"><ImageView url={s.image} alt="Story thumbnail"/></span><span><small>{s.source} · {formatDate(s.firstSeen)}</small><strong>{s.title}</strong><small>{statusLabel(s.status)}{s.score!=null?' · '+s.score+'/100':''}</small></span><ArrowUpRight size={15}/></button>)}</div>:<Blank icon={Newspaper} title={rows.length?'No matching stories':'No story telemetry'} description={rows.length?'Try a wider date range or remove a filter.':'Private discovery and editorial history appears after authenticated telemetry is connected.'}/>}
  </section>;
}
function Posts({data,open}:{data?:Dashboard;open:(s:Sheet)=>void}) {
  const [status,setStatus]=useState('All'),[range,setRange]=useState('All time');
  const posts=data?.posts||[];
  const statuses=Array.from(new Set(posts.map(p=>statusLabel(p.status))));
  const results=posts.filter(p=>(status==='All'||statusLabel(p.status)===status)&&inRange(p.published_at||p.scheduled_at,range)).sort((a,b)=>(b.published_at||b.scheduled_at||'').localeCompare(a.published_at||a.scheduled_at||''));
  return <section><div className="page-title"><h1>Publishing history</h1><p>Delivery records, original sources, and attached images.</p></div>
    <Filters values={['All',...statuses]} current={status} onChange={setStatus} label="Publishing status"/>
    <Filters values={rangeLabels} current={range} onChange={setRange} label="Publishing date"/>
    <div className="post-grid">{results.map((p,i)=><article className="post glass" key={p.external_link||i}>
      <div className="post-image"><ImageView url={imageUrl(p)} alt="Attached post image" onClick={()=>open({title:'Attached post image',image:imageUrl(p),imageOnly:true})}/><div className="post-flag"><Flag tone={isDelivered(p)?'good':'warning'}>{deliveryLabel(p)}</Flag></div></div>
      <div className="post-body"><small>{formatDate(p.published_at||p.scheduled_at)}</small><h2>{p.headline}</h2>
      <div className="button-row">{xPermalink(p)&&<a className="button" href={xPermalink(p)} target="_blank" rel="noreferrer">Open on X <ExternalLink size={13}/></a>}
      {safeUrl(p.verified_source||p.image?.article_url||p.article_urls?.[0])&&<a className="button quiet" href={safeUrl(p.verified_source||p.image?.article_url||p.article_urls?.[0])} target="_blank" rel="noreferrer">Original source <ArrowUpRight size={13}/></a>}
      <button className="button quiet" onClick={()=>open(postSheet(p))}>Details</button></div></div>
    </article>)}</div>
    {!results.length&&<Blank title="No posts in this view" description="Published and pending posts appear here as their records become available."/>}
  </section>;
}
function Trend({rows}:{rows:{day:string;count:number}[]}) {
  const [active,setActive]=useState<number>();
  const max=Math.max(1,...rows.map(r=>r.count));
  const coords=rows.map((r,i)=>[20+(rows.length===1?158:i*316/(rows.length-1)),145-r.count/max*113]);
  const path=coords.map(([x,y],i)=>(i?'L':'M')+x+','+y).join(' ');
  return <div className="chart">
    <svg viewBox="0 0 356 177" role="img" aria-label="Delivered posts per UTC day">
      <defs><linearGradient id="chart-fill" x1="0" x2="0" y1="0" y2="1" gradientUnits="objectBoundingBox"><stop stopColor="#91a4ff" stopOpacity=".3"/><stop offset="1" stopColor="#91a4ff" stopOpacity="0"/></linearGradient></defs>
      {[32,70,108,146].map(y=><line key={y} x1="20" x2="336" y1={y} y2={y} className="chart-guide"/>)}
      {coords.length>1&&<path d={path+' L336,146 L20,146 Z'} fill="url(#chart-fill)"/>}<path className="chart-line" d={path}/>
      {coords.map(([x,y],i)=><g key={i}><circle cx={x} cy={y} r={i===active?5:2.5} className="chart-dot"/>
        <circle cx={x} cy={y} r="11" fill="transparent" tabIndex={0} role="button" aria-label={rows[i].day+': '+rows[i].count+' posts'} onFocus={()=>setActive(i)} onPointerEnter={()=>setActive(i)} onClick={()=>setActive(i)}/></g>)}
      {active!=null&&coords[active]&&<text x={Math.max(66,Math.min(290,coords[active][0]))} y="18" className="chart-label" textAnchor="middle">{rows[active].day.slice(5)} · {rows[active].count} delivered</text>}
      <text x="20" y="172" className="chart-label">{rows[0]?.day.slice(5)}</text><text x="336" y="172" textAnchor="end" className="chart-label">{rows.at(-1)?.day.slice(5)}</text>
    </svg>
  </div>;
}
function Analytics({data}:{data?:Dashboard}) {
  const [range,setRange]=useState('7 days');
  const runs=(data?.runs||[]).filter(r=>inRange(r.started,range));
  const posts=(data?.posts||[]).filter(p=>inRange(p.published_at||p.scheduled_at,range));
  const delivered=posts.filter(isDelivered);
  const verifiedDays=Object.entries(data?.days||{}).filter(([day])=>inRange(day+'T23:59:59Z',range));
  const counts=(key:string)=>verifiedDays.some(([,m])=>key in m)?verifiedDays.reduce((sum,[,m])=>sum+(m[key]||0),0):undefined;
  const daily=new Map(verifiedDays.map(([day])=>[day,0]));
  for(const record of delivered) {const day=utcDay(record.published_at!);daily.set(day,(daily.get(day)||0)+1);}
  const rows=[...daily].sort().map(([day,count])=>({day,count}));
  const durations=runs.filter(r=>r.duration!=null);
  const distribution:Record<string,number>={};
  const companies:Record<string,number>={};
  for (const s of data?.stories||[]) if(inRange(s.firstSeen,range)) {
    if(s.category)distribution[s.category]=(distribution[s.category]||0)+1;
    if(s.company)companies[s.company]=(companies[s.company]||0)+1;
  }
  const deliveredResolved=posts.filter(p=>['published','failed','needs_review'].includes(p.status));
  const mean=rows.length&&data?.private?(delivered.length/rows.length).toFixed(1):'—';
  return <section><div className="page-title"><h1>Analytics</h1><p>Measured activity across discovery, delivery, and automation.</p></div>
    <Filters values={rangeLabels} current={range} onChange={setRange} label="Analytics date range"/>
    <div className="analytics-grid"><section className="glass analytics-card lead-chart"><div className="card-top"><span><Activity size={16}/> Delivered posts</span><span>UTC</span></div>
    <div className="chart-value">{data?<Counter value={delivered.length}/>: '—'}<small> posts</small></div>
    {rows.length?<Trend rows={rows}/>:<Blank icon={Activity} title="No delivery data in this range" description="Only observed dates are charted."/>}
    <div className="stat-lines"><Stat label="Delivered per observed day" value={mean}/><Stat label="Delivery success" value={deliveredResolved.length?Math.round(delivered.length/deliveredResolved.length*100)+'%':'—'}/><Stat label="Failed or needs review" value={data?.private?deliveredResolved.length-delivered.length:'—'}/></div></section>
    <section className="glass analytics-card"><div className="card-top"><span><Radio size={16}/> Recorded workflow runs</span></div><div className="stat-lines">
      <Stat label="GitHub cron / Cloudflare cron / manual" value={data?['schedule','cloudflare','workflow_dispatch'].map(kind=>runs.filter(r=>r.trigger===kind).length).join(' / '):'—'}/>
      <Stat label="Successful / failed" value={data?runs.filter(r=>r.status==='success').length+' / '+runs.filter(r=>['failure','timed_out'].includes(r.status)).length:'—'}/>
      <Stat label="Average duration" value={durations.length?Math.round(durations.reduce((x,r)=>x+r.duration!,0)/durations.length)+' s':'—'}/>
      <Stat label="Last scheduled success" value={formatDate(schedulerStatus(data).lastSuccess)}/>
    </div></section>
    <section className="glass analytics-card"><div className="card-top"><span><Newspaper size={16}/> Editorial decisions</span></div><div className="stat-lines">
      {Object.entries({discovered:'Discovered',selected:'Selected',rejected:'Rejected or omitted',duplicates:'Duplicates prevented',image_unavailable:'No suitable image',outside_freshness:'Outside freshness window',source_or_caption_filtered:'Source or caption filtered',feed_failures:'Feed failures'}).map(([key,label])=><Stat key={key} label={label} value={display(counts(key))}/>)}
      <Bars values={distribution}/><Bars values={companies}/></div></section>
    <section className="glass analytics-card"><div className="card-top"><span><Gauge size={16}/> API ledger</span></div><div className="stat-lines">
      <Stat label="Buffer GraphQL requests" value={display(counts('buffer_calls'))}/><Stat label="Buffer 30-day remaining · reported" value={display(data?.bufferRemaining)}/>
      <Stat label="Buffer image uploads" value={display(counts('image_uploads'))}/><Stat label="Gemini editorial batches" value={display(counts('gemini_batches'))}/>
      <Stat label="Gemini daily batch safety cap" value={display(data?.settings.aiLimit)}/><Stat label="Gemini actual HTTP requests" value={display(counts('gemini_requests'))}/>
      <Stat label="Engagement metrics" value="Unavailable"/>
    </div></section></div>
  </section>;
}
function Stat({label,value}:{label:string;value:string|number}) {return <div className="stat"><span>{label}</span><strong>{value}</strong></div>;}
function Bars({values}:{values:Record<string,number>}) {
  const items=Object.entries(values).sort((a,b)=>b[1]-a[1]).slice(0,4); if(!items.length)return null;
  const max=items[0][1];
  return <div className="bars">{items.map(([label,value])=><div className="bar" key={label} title={label+': '+value}><span>{label}</span><i><b style={{width:value/max*100+'%'}}/></i><strong>{value}</strong></div>)}</div>;
}
function SettingsPanel({data,hasBackend,open,signedOut,signIn,install}:{data?:Dashboard;hasBackend:boolean;open:(s:Sheet)=>void;signedOut:()=>void;signIn:(secret:string)=>Promise<void>;install?:()=>void}) {
  const [code,setCode]=useState(''),[loginState,setLoginState]=useState(''),[busy,setBusy]=useState(false);
  const privateData=Boolean(data?.private);
  return <section><div className="page-title"><h1>Control centre</h1><p>Manage publishing and monitor connected services.</p></div>
    {!privateData&&<div className="glass settings-card auth-card"><span className="row-icon"><LockKeyhole size={18}/></span><div><h2>Owner access</h2><p>{hasBackend?'Sign in with your NewsPilot access key.':'Connect the authenticated NewsPilot deployment to unlock private data and controls.'}</p></div>
      {hasBackend&&<form onSubmit={async e=>{e.preventDefault();setBusy(true);try{await signIn(code);setCode('');setLoginState('');}catch(error){setLoginState((error as Error).message);}finally{setBusy(false);}}}><label className="sr-only" htmlFor="access">Access key</label><input id="access" type="password" autoComplete="current-password" value={code} onChange={e=>setCode(e.target.value)} required/><button className="button primary" disabled={busy}>{busy?'Signing in…':'Unlock'}</button>{loginState&&<p role="alert">{loginState}</p>}</form>}
    </div>}
    <div className="settings-grid">
    <section className="glass settings-card"><h2>Automation</h2><p>Pausing turns off publishing. Scheduled RSS monitoring continues when the workflow is active. Emergency stop halts new scheduled and manual publishing jobs.</p>
      <Control icon={data?.settings.enabled?Pause:Play} label={data?.settings.enabled?'Pause publishing':'Resume publishing'} disabled={!privateData} onClick={()=>open({title:data?.settings.enabled?'Pause publishing?':'Resume publishing?',action:data?.settings.enabled?'pause':'resume',description:'The change will be verified with GitHub. Posts already accepted by Buffer can still be delivered.'})}/>
      <Control icon={Zap} label="Run automation now" disabled={!privateData||!data?.settings.enabled||!!data.settings.emergency} onClick={()=>open({title:'Run automation now?',action:'run',description:'This queues one real publishing run using the normal quota, eligibility, and duplicate checks.'})}/>
      <Control icon={CircleAlert} label="Emergency stop" dangerous disabled={!privateData||!!data?.settings.emergency} onClick={()=>open({title:'Stop automation?',action:'emergency',description:'New automation runs will stop. Already-running jobs and posts accepted by Buffer may still complete.'})}/>
      <Control icon={Clock3} label="View scheduler" onClick={()=>open({title:'Scheduler',description:data?.scheduler?.detail,
        url:data?.scheduler?.lastDispatch?.runUrl||data?.scheduler?.probe?.runUrl||'https://github.com/'+BRAND.repository+'/actions/workflows/news_bot.yml',
        details:[['Authority',schedulerStatus(data).authority||'Unavailable'],['GitHub status',data?.workflow||'Unknown'],['Cadence','Every 12 minutes'],
        ['Cloudflare tick',formatDate(data?.scheduler?.slotAt)],['Tick outcome',statusLabel(data?.scheduler?.outcome||'Unavailable')],
        ['Last dispatch',formatDate(data?.scheduler?.lastDispatch?.at)],['Dispatch result',statusLabel(data?.scheduler?.lastDispatch?.outcome||'Unavailable')],
        ['Probe',data?.scheduler?.probe?.verified?'Verified · '+formatDate(data.scheduler.probe.at):data?.scheduler?.probe?'Failed':'Unverified']]})}/>
    </section>
    <section className="glass settings-card"><h2>Publishing preferences</h2><p>Only settings enforced by the workflow can be changed.</p>
      <Control icon={Gauge} label={'Daily ceiling · '+display(data?.settings.dailyLimit)} disabled={!privateData} onClick={()=>open({title:'Daily publishing ceiling',action:'limit',value:data?.settings.dailyLimit??5,description:'Choose between one and five posts per day.'})}/>
      <Control icon={Sparkles} label={'Editorial score floor · '+display(data?.settings.importance)} disabled={!privateData} onClick={()=>open({title:'Editorial score floor',action:'importance',value:data?.settings.importance??60,description:'Choose a threshold from 75 to 100.'})}/>
      <Stat label="News categories" value="Set by the RSS registry"/><Stat label="Headline style" value="Editorial workflow"/>
    </section>
    <section className="glass settings-card"><h2>Connected services</h2><Stat label="GitHub Actions" value={data?.workflow||'Unavailable'}/><Stat label="X profile" value={'@'+BRAND.account}/><Stat label="Editorial provider" value="Gemini"/><Stat label="Publishing provider" value="Buffer"/><Stat label="Discovery" value="RSS · Openverse · Commons"/><Stat label="Private telemetry" value={privateData?'Connected':'Locked'}/>
      {install&&<Control icon={ArrowDownToLine} label="Install App" onClick={install}/>}
    </section>
    <section className="glass settings-card"><h2>Execution log</h2><p>Run outcomes and sanitized categories. Open GitHub for the underlying workflow.</p>
      {(data?.runs||[]).slice(0,5).map(r=><Control key={r.id} icon={Activity} label={statusLabel(r.status)+' · '+formatDate(r.started)} onClick={()=>open(runSheet(r))}/>)}
      {data?.audit?.slice(0,4).map((a,i)=><Stat key={i} label={a.action+' · '+formatDate(a.at)} value={a.outcome}/>)}
      {privateData&&<button className="button quiet" onClick={signedOut}>Sign out</button>}
    </section></div>
  </section>;
}
function Control({icon:Icon,label,onClick,disabled,dangerous}:{icon:LucideIcon;label:string;onClick:()=>void;disabled?:boolean;dangerous?:boolean}) {
  return <button className={'control '+(dangerous?'danger':'')} onClick={onClick} disabled={disabled}><Icon size={16}/>{label}<ArrowUpRight size={14}/></button>;
}
function BottomSheet({sheet,close,action}:{sheet:Sheet;close:()=>void;action:(name:string,value?:number)=>Promise<string>}) {
  const dialog=useRef<HTMLDialogElement>(null), start=useRef<number|null>(null);
  const [value,setValue]=useState(sheet.value),[status,setStatus]=useState(''),[busy,setBusy]=useState(false),[failed,setFailed]=useState(false);
  useEffect(()=>{const d=dialog.current;d?.showModal();return()=>d?.close();},[]);
  return <dialog className={'bottom-sheet'+(sheet.imageOnly?' media-sheet':'')} ref={dialog} aria-labelledby="sheet-title" onCancel={e=>{e.preventDefault();if(!busy)close();}} onClick={e=>{if(e.target===e.currentTarget&&!busy)close();}}>
    <div className="sheet-inner">
      <div className="sheet-grab" onPointerDown={e=>{start.current=e.clientY;e.currentTarget.setPointerCapture(e.pointerId);}} onPointerUp={e=>{if(!busy&&start.current!=null&&e.clientY-start.current>38)close();start.current=null;}}><span/></div>
      <button className="sheet-x icon-button" aria-label="Close details" onClick={close} disabled={busy}><X size={18}/></button>
      <h2 id="sheet-title">{sheet.title}</h2>{sheet.description&&<p>{sheet.description}</p>}
      {safeUrl(sheet.image)&&<img className="sheet-image" src={safeUrl(sheet.image)} alt="Selected image" referrerPolicy="no-referrer"/>}
      {sheet.details?.map(([k,v])=><div className="stat" key={k}><span>{k}</span>{safeUrl(v)?<a href={safeUrl(v)} target="_blank" rel="noreferrer">Open <ArrowUpRight size={13}/></a>:<strong>{v}</strong>}</div>)}
      {safeUrl(sheet.url)&&<a className="button" href={safeUrl(sheet.url)} target="_blank" rel="noreferrer">Open source <ExternalLink size={14}/></a>}
      {sheet.value!=null&&<label className="number-field">New value<input type="number" min={sheet.action==='limit'?1:60} max={sheet.action==='limit'?5:100} value={value??''} onChange={e=>setValue(e.target.value===''?undefined:Number(e.target.value))}/></label>}
      {status&&<p role={failed?'alert':'status'} className={failed?'sheet-error':'sheet-success'}>{status}</p>}
      {sheet.action&&<div className="button-row"><button className="button quiet" onClick={close} disabled={busy}>{status&&!failed?'Done':'Cancel'}</button>
      {(!status||failed)&&<button className={'button primary '+(sheet.action==='emergency'?'destructive':'')} disabled={busy||(sheet.value!=null&&value==null)} onClick={async()=>{
        setBusy(true);setStatus('');setFailed(false);try{setStatus(await action(sheet.action!,value));}catch(error){setFailed(true);setStatus((error as Error).message);}finally{setBusy(false);}
      }}>{busy?'Confirming…':'Confirm'}</button>}</div>}
    </div>
  </dialog>;
}

function pageFromHash():Tab {return tabs.find(([name])=>location.hash.slice(1)===name.toLowerCase())?.[0]||'Home';}
type InstallPrompt = Event & {prompt:()=>Promise<unknown>};
export default function App() {
  const [tab,setTab]=useState<Tab>(pageFromHash),[data,setData]=useState<Dashboard|undefined>(readPublicCache),[sheet,setSheet]=useState<Sheet>();
  const [loading,setLoading]=useState(false),[error,setError]=useState(''),[offline,setOffline]=useState(!navigator.onLine),[backend,setBackend]=useState(false),[update,setUpdate]=useState<ServiceWorker>();
  const busy=useRef(false), pull=useRef<number|null>(null);
  const installPrompt=useRef<InstallPrompt|null>(null);
  const [installed,setInstalled]=useState(()=>window.matchMedia('(display-mode: standalone)').matches
    || (navigator as Navigator & {standalone?:boolean}).standalone === true);
  async function refresh(checkPrivate=true) {
    if(busy.current)return;busy.current=true;setLoading(true);setError('');
    try {
      const config=checkPrivate?await privateRequest('status').catch(()=>null):null;
      if(config)setBackend(config.configured===true);
      const value:Dashboard|null=config?.authenticated?await privateRequest('dashboard'):null;
      setData(value||await publicDashboard());
    } catch {
      setOffline(!navigator.onLine);
      setError(readPublicCache()?'Current data is unavailable. Showing last known data.':'Current data is unavailable.');
    }
    finally{busy.current=false;setLoading(false);}
  }
  useEffect(()=>{
    void refresh();
    const refreshTimer=setInterval(()=>{if(document.visibilityState==='visible')void refresh();},300000);
    const on=()=>{setOffline(false);void refresh();}; const off=()=>setOffline(true);
    const hash=()=>{setTab(pageFromHash());window.scrollTo(0,0);};
    window.addEventListener('online',on);window.addEventListener('offline',off);window.addEventListener('hashchange',hash);
    const captureInstall=(event:Event)=>{event.preventDefault();installPrompt.current=event as InstallPrompt;};
    const finishInstall=()=>{installPrompt.current=null;setInstalled(true);};
    window.addEventListener('beforeinstallprompt',captureInstall);
    window.addEventListener('appinstalled',finishInstall);
    if('serviceWorker' in navigator && import.meta.env.PROD) {
      navigator.serviceWorker.register('./sw.js',{updateViaCache:'none'}).then(reg=>{
        if(reg.waiting)setUpdate(reg.waiting);
        reg.addEventListener('updatefound',()=>{ const worker=reg.installing;worker?.addEventListener('statechange',()=>{if(worker.state==='installed'&&navigator.serviceWorker.controller)setUpdate(worker);});});
      }).catch(()=>{});
    }
    return()=>{clearInterval(refreshTimer);window.removeEventListener('online',on);window.removeEventListener('offline',off);window.removeEventListener('hashchange',hash);
      window.removeEventListener('beforeinstallprompt',captureInstall);window.removeEventListener('appinstalled',finishInstall);};
  },[]);
  const navigationIndex=tabs.findIndex(([name])=>name===tab);
  const stale=Boolean(data&&Date.now()-Date.parse(data.updated)>16*60_000);
  const state=schedulerStatus(data);
  async function install() {
    const prompt=installPrompt.current;
    installPrompt.current=null;
    if(prompt) {
      try { await prompt.prompt(); return; } catch { /* Show browser steps if the prompt is unavailable. */ }
    }
    setSheet({title:'Install NewsPilot',details:[
      ['Android','In Chrome, open ⋮ → Add to home screen → Install.'],
      ['iPhone or iPad','In Safari, tap Share → Add to Home Screen, then turn on Open as Web App if offered.'],
      ['Desktop','Use your browser’s install option in the address bar or menu.']
    ]});
  }
  async function act(name:string,value?:number) {
    if(!data?.private)throw new Error('Owner sign-in is required.');
    const response=await privateRequest('control',{action:name,value});
    if(!response?.message)throw new Error('The control service is unavailable.');
    await refresh();
    return response.message;
  }
  return <div className="shell">
    <header className="topbar"><a className="identity" href="#home" aria-label="NewsPilot home"><span className="brand-mark"><Compass size={22}/></span><span><strong>{BRAND.name}</strong><small>@{BRAND.account}</small></span></a><div className="header-actions"><Flag tone={state.tone}>{state.label}</Flag><button className={'icon-button '+(loading?'spinning':'')} disabled={loading} onClick={()=>void refresh()} aria-label="Refresh dashboard"><RefreshCw size={18}/></button></div></header>
    <main onTouchStart={e=>{pull.current=window.scrollY===0?e.touches[0].clientY:null;}} onTouchEnd={e=>{if(pull.current!=null&&e.changedTouches[0].clientY-pull.current>90)void refresh();pull.current=null;}}>
      <div className="datebar"><span>{new Date().toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric'})}</span><span>{data?'Updated '+new Date(data.updated).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'}):loading?'Connecting…':'Waiting for data'}</span></div>
      {(offline||stale||error||data?.partial)&&<div className="notice" role="status"><CloudOff size={17}/>{offline?'Offline · Showing last known data':error||(data?.partial?'Some GitHub sources are unavailable.':'Cached data · Refresh to check for updates')}</div>}
      {update&&<div className="notice"><RefreshCw size={15}/>Update ready<button onClick={()=>{navigator.serviceWorker.addEventListener('controllerchange',()=>location.reload(),{once:true});update.postMessage('activate');}}>Update</button></div>}
      {loading&&!data&&<div className="skeleton" aria-label="Loading dashboard"/>}
      <div key={tab} className="page">
        {tab==='Home'&&<Home data={data} open={setSheet}/>}
        {tab==='News'&&<News data={data} open={setSheet}/>}
        {tab==='Posts'&&<Posts data={data} open={setSheet}/>}
        {tab==='Analytics'&&<Analytics data={data}/>}
        {tab==='Settings'&&<SettingsPanel data={data} hasBackend={backend} open={setSheet} install={installed?undefined:()=>void install()} signIn={async secret=>{
          if(!await privateRequest('login',{secret})) throw new Error('Sign-in service unavailable.');
          await refresh();
        }} signedOut={()=>{void privateRequest('logout',{}).then(()=>{setData(readPublicCache());void refresh(false);}).catch(()=>setError('Could not end the owner session.'));}}/>}
      </div>
    </main>
    <nav className="dock" aria-label="Main navigation"><div className="dock-indicator" style={{transform:'translateX('+navigationIndex*100+'%)'}}/>{tabs.map(([name,Icon])=><a href={'#'+name.toLowerCase()} className={tab===name?'active':''} key={name} aria-current={tab===name?'page':undefined}><Icon size={19}/><span>{name}</span></a>)}</nav>
    {sheet&&<BottomSheet key={sheet.title} sheet={sheet} close={()=>setSheet(undefined)} action={act}/>}
  </div>;
}
