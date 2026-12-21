// Preview-only, single-owner demo control channel. Never forwards AI jobs to legacy GAS.
const crypto = require('node:crypto');
const legacyProxy = require('./index.js');
const hash = s => crypto.createHash('sha256').update(s).digest('hex');
const same = (a,b) => typeof a === 'string' && typeof b === 'string' &&
  crypto.timingSafeEqual(Buffer.from(hash(a)), Buffer.from(hash(b)));
const validAccount = a => a && typeof a.login === 'string' && /^[1-9]\d{3,15}$/.test(a.login) &&
  typeof a.server === 'string' && /^[\w .-]{2,100}$/.test(a.server) &&
  typeof a.symbol === 'string' && /^(?:XAUUSD|GOLD)[\w.-]{0,15}$/i.test(a.symbol);
const validId = x => typeof x === 'string' && /^[a-f0-9-]{36}$/.test(x);
const states = new Set(['stopped','waiting','verified','analyzing','ready','blocked','error']);
const allowedErrors = new Set(['none','not_configured','terminal_unavailable','wrong_account','not_demo','symbol_unavailable','no_fresh_bars','ai_http_error','storage_error','analysis_failed']);
function cleanReport(raw, revision) {
  if (!raw || raw.revision !== revision || !states.has(raw.state) || !allowedErrors.has(raw.error)) throw Error('invalid_report');
  const n = x => Number.isSafeInteger(x) && x >= 0 && x <= 10000000 ? x : 0;
  const signal = ['BUY','SELL','WAIT'].includes(raw.signal) ? raw.signal : null;
  if (raw.state !== 'ready' && raw.state !== 'verified') return {revision,state:raw.state,error:raw.error,at:Date.now(),demoVerified:false,executionAllowed:false};
  const total = n(raw.total), evaluated = Math.min(n(raw.evaluated),total);
  return {
    revision,state:raw.state,error:raw.error,at:Date.now(),demoVerified:true,executionAllowed:false,
    signal,reason: typeof raw.reason === 'string' ? raw.reason.slice(0,800) : '',
    bar: Number.isSafeInteger(raw.bar) && raw.bar > 0 && raw.bar <= Math.floor(Date.now()/1000) ? raw.bar : null,
    total,evaluated,correct:Math.min(n(raw.correct),evaluated)
  };
}
function configEnv() {
  const owner = (process.env.GOLDSHARK_AI_OWNER_CODE || '').trim();
  const url = (process.env.GOLDSHARK_AI_REDIS_URL || '').trim();
  const token = (process.env.GOLDSHARK_AI_REDIS_TOKEN || '').trim();
  const agent = process.env.GOLDSHARK_AGENT_TOKEN || '';
  let parsed;
  try { parsed = new URL(url); } catch {}
  if (!owner || !parsed || parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.search || parsed.hash || parsed.pathname !== '/' || !token || agent.length < 32) return null;
  return {owner,agent,url:parsed.origin,token,prefix:'goldshark:ai-preview:v1:'+hash(owner)};
}
async function redis(c,...command) {
  const r = await fetch(c.url,{method:'POST',headers:{Authorization:'Bearer '+c.token,'Content-Type':'application/json'},body:JSON.stringify(command),signal:AbortSignal.timeout(6000),redirect:'error'});
  if (!r.ok) throw Error('storage_error');
  const j = await r.json();
  if (j.error || !Object.hasOwn(j,'result')) throw Error('storage_error');
  return j.result;
}
async function ownerSession(token,code) {
  if (typeof token !== 'string' || !token || token.length > 4096) return false;
  // Reuse existing server-side member authentication, never accept a client-supplied owner claim.
  let result;
  const out = {setHeader(){},status(){return this;},send(t){try{result=typeof t==='string'?JSON.parse(t):t;}catch{};return this;},json(t){result=t;return this;}};
  await legacyProxy({method:'POST',url:'/api',headers:{'content-type':'application/json'},body:{action:'me',token,code}},out);
  if (!result || result.busy) throw Error('member_auth_unavailable');
  return result.ok === true && result.license?.code === code && !!result.user;
}
module.exports = async function(req,res) {
  res.setHeader('Cache-Control','no-store');
  res.setHeader('X-Content-Type-Options','nosniff');
  const send=(status,error)=>res.status(status).json({ok:false,error,executionAllowed:false});
  if(process.env.VERCEL_ENV !== 'preview' || (process.env.VERCEL_GIT_COMMIT_REF && process.env.VERCEL_GIT_COMMIT_REF !== 'feature/ai-auto')) return send(403,'preview_only');
  if (req.method !== 'POST') return send(405,'method');
  const c=configEnv();
  if (!c) return send(503,'not_configured');
  let b=req.body;
  try { if(typeof b==='string') b=JSON.parse(b); } catch {return send(400,'invalid_json');}
  if (!b || typeof b!=='object' || Array.isArray(b)) return send(400,'invalid_json');
  const agentAction = ['agent_pull','agent_report'].includes(b.action);
  try {
    if (agentAction) {
      if (!same(req.headers.authorization,'Bearer '+c.agent)) return send(401,'unauthorized');
    } else if (!['status','connect','start','stop'].includes(b.action)) return send(400,'invalid_action');
    else if (!await ownerSession(b.token,c.owner)) return send(403,'owner_only');
    const key=c.prefix+':control';
    const raw=await redis(c,'GET',key);
    let command=raw ? JSON.parse(raw) : null;
    if(command && (!validId(command.revision) || !validAccount(command.account) || !['run','stop'].includes(command.desired))) throw Error('storage_error');
    if(b.action==='connect') {
      const account={login:String(b.login||'').trim(),server:String(b.server||'').trim(),symbol:String(b.symbol||'').trim()};
      if (!validAccount(account) || b.demoConsent!==true) return send(400,'invalid_demo_account');
      command={revision:crypto.randomUUID(),account,desired:'run',updatedAt:Date.now()};
      await redis(c,'SET',key,JSON.stringify(command));
    } else if(b.action==='start' || b.action==='stop') {
      if(!command) return send(409,'connect_first');
      command={...command,revision:crypto.randomUUID(),desired:b.action==='start'?'run':'stop',updatedAt:Date.now()};
      await redis(c,'SET',key,JSON.stringify(command));
    } else if (b.action==='agent_report') {
      if (!command || b.report?.revision!==command.revision) return send(409,'stale_revision');
      let report;
      try {report=cleanReport(b.report,command.revision);} catch {return send(400,'invalid_report');}
      // Per-revision key prevents stale reports from overwriting a new connection.
      await redis(c,'SET',c.prefix+':report:'+command.revision,JSON.stringify(report),'EX',900);
      return res.status(200).json({ok:true,executionAllowed:false});
    }
    if(b.action==='agent_pull') return res.status(200).json({ok:true,command,executionAllowed:false});
    const r=command ? await redis(c,'GET',c.prefix+':report:'+command.revision) : null;
    const report=r?JSON.parse(r):null;
    return res.status(200).json({ok:true,command,report,online:!!report && Date.now()-report.at<180000,executionAllowed:false});
  } catch(e) {
    return send(503,e?.message==='member_auth_unavailable'?'member_auth_unavailable':'storage_error');
  }
};
