import branding from '../branding.json' with {type:'json'};
export const BRAND = branding;
export type Run = { id: string; trigger: string; status: string; started: string; finished?: string; duration?: number; url?: string; error?: string; outcome?: string; editorialThreshold?: number; feeds?: Record<string,[number,number]>; counts?: Record<string, number>; bufferRemaining?: number };
export type Story = { id: string; title: string; source: string; url?: string; firstSeen: string; status: string; score?: number; image?: string; reason?: string; company?: string; category?: string };
export type Post = { headline: string; status: string; scheduled_at?: string; published_at?: string; external_link?: string; article_urls?: string[]; verified_source?: string; image?: { url?: string; article_url?: string; permission_url?: string; credit?: string }; error?: string };
export type Settings = { enabled: boolean | null; emergency?: boolean; dailyLimit?: number; aiLimit?: number; importance?: number; monitoring?: boolean; scheduler?: 'github'|'cloudflare'|'invalid' };
type Scheduler = { slotAt: string; attemptedAt: string; outcome: string; detail?: string; runUrl?: string;
  probe?: {verified: boolean; at: string; runUrl?: string};
  lastDispatch?: {at: string; kind: string; outcome: string; runUrl?: string} };
export type Dashboard = { updated: string; workflow: string; runs: Run[]; stories: Story[]; posts: Post[]; settings: Settings; private?: boolean; partial?: boolean; days?: Record<string, Record<string, number>>; audit?: {action:string; at:string; outcome:string}[]; bufferRemaining?: number; geminiBatchesPacific?:number; editorialQuota?:{used:number;limit:number;remaining:number;nextReset:string;providerLimited:boolean}; estimatedCapacity?:number; publishing?:{target:number;today:number;lastPublished?:string}; scheduler?: Scheduler };
const apiPath = () => new URL('./api/', location.href).pathname;
const STORAGE_KEY = 'newspilot-public-cache-2';

export const formatDate = (value?: string) => value && Number.isFinite(Date.parse(value))
  ? new Date(value).toLocaleString(undefined, {month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}) : 'Unavailable';
export const utcDay = (date: string | Date = new Date()) => new Date(date).toISOString().slice(0,10);
export const display = (value?: number | null) => value == null ? '—' : value.toLocaleString();
export const isDelivered = (p: Post) => p.status === 'published' && Boolean(p.published_at);
export const xPermalink = (p: Post) => {
  const link = safeUrl(p.external_link);
  if (!link) return undefined;
  const url = new URL(link);
  return ['x.com','twitter.com','www.x.com','www.twitter.com'].includes(url.hostname)
    && /\/status\/\d+\/?$/.test(url.pathname) ? link : undefined;
};
export const safeUrl = (url?: string) => {
  try { const target = new URL(url || ''); return target.protocol === 'https:' && !target.username && !target.password ? target.href : undefined; }
  catch { return undefined; }
};
export const imageUrl = (p: Post) => safeUrl(p.image?.url);
export const triggerLabel = (trigger: string) => ({schedule:'GitHub schedule',cloudflare:'Cloudflare cron',cloudflare_probe:'Cloudflare probe',workflow_dispatch:'Manual'}[trigger] || trigger);
const runTime = (run: Run) => Date.parse(run.started);
export function schedulerStatus(data?: Dashboard, now = Date.now()) {
  const automatic = (data?.runs || []).filter(r => ['schedule','cloudflare'].includes(r.trigger)
    && !['skipped','cancelled'].includes(r.status) && Number.isFinite(runTime(r)))
    .sort((a,b) => runTime(b) - runTime(a));
  // GitHub Pages can observe automatic runs but cannot read private repository variables.
  const authority = data?.settings.scheduler ?? (automatic[0]?.trigger === 'cloudflare' ? 'cloudflare'
    : automatic.length ? 'github' : undefined);
  const runs = authority === 'invalid' ? [] : automatic.filter(r => r.trigger === (authority === 'cloudflare' ? 'cloudflare' : 'schedule'));
  const last = runs.find(r => r.status === 'success');
  const latest = runs[0];
  const next = data?.workflow === 'active' && !data.settings.emergency && authority && authority !== 'invalid'
    ? nextSchedule(new Date(now)) : undefined;
  return {authority, lastSuccess:last?.finished || last?.started, next,
    ...health(data, latest, now)};
}

function health(data: Dashboard | undefined, latest: Run | undefined, now: number) {
  if (!data) return { label:'Awaiting data', tone:'neutral', detail:'No recent system snapshot' };
  if (data.workflow === 'unknown' && !latest) return { label:'Unverified', tone:'neutral', detail:'Scheduler status is unavailable' };
  if (data.settings.emergency || data.workflow.startsWith('disabled')) return { label:'Stopped', tone:'neutral', detail:'Scheduled jobs are disabled' };
  if (data.settings.enabled === false) return { label:'Paused', tone:'neutral', detail:'Publishing is off' };
  if (data.settings.scheduler === 'invalid') return {label:'Attention',tone:'error',detail:'Scheduler setting is invalid'};
  if (data.settings.scheduler === 'cloudflare') {
    const cron = data.scheduler;
    if (cron && ['error','dispatch_unconfirmed','verification_required','invalid_authority'].includes(cron.outcome)) return {label:'Attention',tone:'error',detail:'Cloudflare dispatch needs attention'};
    if (cron && now - Date.parse(cron.slotAt) > 26 * 60_000) return {label:'Delayed',tone:'warning',detail:'Cloudflare heartbeat is overdue'};
    if (!latest && !cron?.probe?.verified) return {label:'Unverified',tone:'warning',detail:'Cloudflare probe not verified'};
  }
  if (!latest) return { label:'Unverified', tone:'warning', detail:'No scheduled execution observed' };
  if (['failure','timed_out','action_required','startup_failure','stale'].includes(latest.status)) return { label:'Attention', tone:'error', detail:'Latest scheduled run failed' };
  if (now - Date.parse(latest.started) > 26 * 60_000) return { label:'Delayed', tone:'warning', detail:'Scheduled execution is overdue' };
  if (latest.status !== 'success') return { label:'Running', tone:'warning', detail:'Scheduled execution in progress' };
  return { label:'Healthy', tone:'good', detail:'Latest scheduled execution succeeded' };
}
export function nextSchedule(now = new Date()) {
  const result = new Date(now);
  result.setUTCSeconds(0,0);
  do { result.setUTCMinutes(result.getUTCMinutes() + 1); } while (result.getUTCMinutes() % 12 !== 3);
  return result.toISOString();
}

async function getJson(url: string) {
  const response = await fetch(url, {signal:AbortSignal.timeout(10000),cache:'no-store'});
  if (!response.ok) throw new Error('Source unavailable');
  return response.json();
}
export function readPublicCache(): Dashboard | undefined {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null') || undefined; } catch { return undefined; }
}
export async function publicDashboard(): Promise<Dashboard> {
  const base = 'https://api.github.com/repos/' + BRAND.repository;
  const results = await Promise.allSettled([
    getJson(base + '/actions/workflows/news_bot.yml'),
    getJson(base + '/actions/workflows/news_bot.yml/runs?per_page=30'),
    getJson('https://raw.githubusercontent.com/' + BRAND.repository + '/main/data/state.json')
  ]);
  if (results.every(r=>r.status === 'rejected')) throw new Error('GitHub sources unavailable');
  const old = readPublicCache();
  const [workflow, runs, state] = results.map(r=>r.status === 'fulfilled' ? r.value : undefined);
  const publicPosts: Post[] | undefined = state?.tech_news?.posts?.filter((p:Post)=>p.status === 'published').map((p:Post)=>({
    headline:p.headline, status:p.status, published_at:p.published_at, external_link:safeUrl(p.external_link),
    verified_source:safeUrl(p.verified_source), article_urls:p.article_urls?.map(safeUrl).filter(Boolean),
    image:{url:safeUrl(p.image?.url),permission_url:safeUrl(p.image?.permission_url),credit:p.image?.credit}
  }));
  const dashboard: Dashboard = {
    partial:results.some(r=>r.status==='rejected'),
    updated:new Date().toISOString(), workflow:workflow?.state || old?.workflow || 'unknown', settings:{enabled:null},
    runs:runs?.workflow_runs?.map((r:Record<string,string>)=>({
      id:String(r.id),
      trigger:r.event==='workflow_dispatch' && /^Cloudflare cron \d{13}$/.test(r.display_title) ? 'cloudflare'
        : r.event==='workflow_dispatch' && /^Cloudflare probe \d{13}$/.test(r.display_title) ? 'cloudflare_probe' : r.event,
      status:r.conclusion || r.status, started:r.run_started_at || r.created_at,
      url:r.html_url, finished:r.status === 'completed' ? r.updated_at : undefined,
      duration:r.status === 'completed' ? (Date.parse(r.updated_at)-Date.parse(r.run_started_at))/1000 : undefined
    })) || old?.runs || [],
    stories:[], posts:publicPosts || old?.posts || []
  };
  try { localStorage.setItem(STORAGE_KEY,JSON.stringify(dashboard)); } catch { /* Storage may be disabled. */ }
  return dashboard;
}
export async function privateRequest(path: string, body?: unknown) {
  const response = await fetch(apiPath() + path, { credentials:'same-origin', cache:'no-store', signal:AbortSignal.timeout(12000),
    ...(body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}) });
  if (response.status === 401 && body === undefined) return null;
  if (!response.headers.get('content-type')?.includes('application/json')) return null;
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || 'Request failed. Try again.');
  return payload;
}
