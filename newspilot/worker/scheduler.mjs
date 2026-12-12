const WORKFLOW = '/actions/workflows/news_bot.yml';
const PREFIX = {cron:'Cloudflare cron ',probe:'Cloudflare probe '};
const CHECK_INTERVAL = 12 * 60000;
const HISTORY_TTL = 30 * 86400;

export function schedulerAuthority(value) {
  return value === 'cloudflare' ? 'cloudflare' : value == null || value === '' || value === 'github' ? 'github' : 'invalid';
}

export function runTrigger(run) {
  if (run.event !== 'workflow_dispatch') return run.event;
  if (/^Cloudflare cron \d{13}$/.test(run.display_title)) return 'cloudflare';
  if (/^Cloudflare probe \d{13}$/.test(run.display_title)) return 'cloudflare_probe';
  return run.event;
}

export function cronSlot(value, now) {
  if (!Number.isSafeInteger(value) || value < 1000000000000 || value > now + 5000) return null;
  const slot = Math.floor(value / 60000) * 60000;
  return (slot / 60000) % 12 === 3 && now - slot < 5 * 60000 ? slot : null;
}

async function request(env, path, options = {}) {
  if (!env.CRON_GH_TOKEN) throw new Error('Missing scheduler credential');
  const response = await fetch('https://api.github.com/repos/' + env.REPOSITORY + path, {
    method: options.method || 'GET', redirect:'error', signal:AbortSignal.timeout(8000),
    headers:{Authorization:'Bearer '+env.CRON_GH_TOKEN, 'User-Agent':'NewsPilot-Cron',
      Accept:'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28',
      ...(options.body ? {'Content-Type':'application/json'} : {})},
    body: options.body ? JSON.stringify(options.body) : undefined
  });
  if (!response.ok) {
    const error=new Error('GitHub HTTP '+response.status);
    error.status=response.status;
    throw error;
  }
  return response.status===204?null:response.json();
}

function matchingRun(runs, pending) {
  return runs.find(run=>run.event==='workflow_dispatch' && run.display_title === PREFIX[pending.kind]+pending.slot);
}

function runUrl(env, run) {
  const id=run?.id ?? run?.workflow_run_id;
  return Number.isSafeInteger(id) ? 'https://github.com/'+env.REPOSITORY+'/actions/runs/'+id : undefined;
}

// The Durable Object owns a strongly consistent dispatch reservation.
// Private KV is a read model for the dashboard, never a scheduling lock.
export class CronGate {
  constructor(ctx,env) { this.storage=ctx.storage;this.env=env; }
  async fetch(incoming) {
    const slot=cronSlot((await incoming.json()).scheduledTime,Date.now());
    if (slot===null) return Response.json({outcome:'stale'});
    const state=this.storage.transactionSync(()=>{
      const value=this.storage.kv.get('state')||{};
      if ((value.slot||0)>=slot || (value.leaseUntil||0)>Date.now()) return null;
      const claimed={...value,slot,leaseUntil:Date.now()+120000};
      this.storage.kv.put('state',claimed);
      return claimed;
    });
    if (!state) return Response.json({outcome:'duplicate_or_busy'});
    const report={slotAt:new Date(slot).toISOString(),attemptedAt:new Date().toISOString(),outcome:'checking'};
    try {
      await this.dispatch(state,report);
    } catch(error) {
      report.outcome='error';
      report.detail=Number.isInteger(error.status) ? 'GitHub HTTP '+error.status : 'GitHub scheduler request failed or timed out';
    } finally {
      state.leaseUntil=0;
      this.storage.kv.put('state',state);
      report.probe=state.probe;
      report.lastDispatch=state.lastDispatch;
      const data=JSON.stringify(report);
      await Promise.all([
        this.env.DATA.put('scheduler:latest',data,{expirationTtl:HISTORY_TTL}),
        this.env.DATA.put('scheduler:slot:'+slot,data,{expirationTtl:HISTORY_TTL})
      ]);
    }
    return Response.json(report);
  }
  async dispatch(state, report) {
    const env=this.env;
    const {variables}=await request(env,'/actions/variables?per_page=100');
    const vars=Object.fromEntries(variables.map(variable=>[variable.name,variable.value]));
    const authority=schedulerAuthority(vars.NEWSPILOT_SCHEDULER);
    report.authority=authority;
    if (authority==='invalid') { report.outcome='invalid_authority';return; }
    const probeEnabled=vars.NEWSPILOT_CLOUDFLARE_PROBE==='true';
    if (authority==='github' && !probeEnabled && !state.pending) {
      if (state.probe && !state.probe.verified) state.probe=undefined;
      report.outcome='observing';
      return;
    }
    const {workflow_runs:runs}=await request(env,WORKFLOW+'/runs?per_page=40');
    if (state.pending) {
      const pending=state.pending;
      const run=matchingRun(runs,pending);
      if (!run) {
        if (Date.now()-pending.slot < 2 * CHECK_INTERVAL) {
          report.outcome='awaiting_run';return;
        }
        // Never retry this slot. The GitHub job also rejects expired slots.
        report.outcome='dispatch_unconfirmed';
        state.pending=undefined;
        return;
      }
      report.runUrl=runUrl(env,run);
      if (state.lastDispatch?.slot===pending.slot) state.lastDispatch.runUrl=report.runUrl;
      if (run.status!=='completed') { report.outcome='workflow_busy';return; }
      state.pending=undefined;
      if (pending.kind==='probe') {
        const {jobs}=await request(env,'/actions/runs/'+run.id+'/jobs?per_page=20');
        const verified=run.conclusion==='success' && jobs.some(job=>job.name==='cloudflare-probe'&&job.conclusion==='success');
        state.probe={verified,at:new Date().toISOString(),runUrl:report.runUrl};
        report.outcome=verified?'probe_verified':'probe_failed';
        return;
      }
    }
    if (vars.NEWSPILOT_EMERGENCY_STOP==='true') { report.outcome='emergency_stop';return; }
    if (authority==='github' && (!probeEnabled || state.probe)) {
      report.outcome=state.probe&&!state.probe.verified?'probe_failed':'observing';
      return;
    }
    if (authority==='cloudflare' && !state.probe?.verified) { report.outcome='verification_required';return; }
    if (runs.some(run=>run.status!=='completed')) { report.outcome='workflow_busy';return; }
    const kind=authority==='cloudflare'?'cron':'probe';
    state.pending={kind,slot:state.slot};
    state.lastDispatch={kind,slot:state.slot,at:new Date().toISOString(),outcome:'unconfirmed'};
    // Write before network I/O, so timeouts/restarts cannot dispatch twice.
    this.storage.kv.put('state',state);
    await this.storage.sync();
    try {
      const response=await request(env,WORKFLOW+'/dispatches',{
        method:'POST',body:{ref:env.DEFAULT_BRANCH||'main',
          inputs:{mode:'cloudflare-'+kind,scheduler_slot:String(state.slot)}}
      });
      report.outcome=kind==='probe'?'probe_dispatched':'dispatched';
      report.runUrl=runUrl(env,response);
      state.lastDispatch.outcome=report.outcome;
      if (report.runUrl) state.lastDispatch.runUrl=report.runUrl;
    } catch(error) {
      if (error.status>=400 && error.status<500) {
        state.pending=undefined;
        state.lastDispatch.outcome='rejected';
      }
      throw error;
    }
  }
}
