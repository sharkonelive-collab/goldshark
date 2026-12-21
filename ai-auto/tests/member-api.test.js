const assert=require('node:assert/strict');
const test=require('node:test');
const handler=require('../../api/ai-member');
const env=process.env;
Object.assign(env,{VERCEL_ENV:'preview',VERCEL_GIT_COMMIT_REF:'feature/ai-auto',
 GOLDSHARK_AI_OWNER_CODE:'OWNER-PORT',GOLDSHARK_AI_REDIS_URL:'https://redis.test',
 GOLDSHARK_AI_REDIS_TOKEN:'mock-redis',GOLDSHARK_AGENT_TOKEN:'a'.repeat(40),GAS_URL:'https://gas.test'});
const values=new Map();
let gasCalls=0;
global.fetch=async (url,opts)=>{
  if(url.startsWith('https://gas.test')){
    gasCalls++;
    const b=JSON.parse(opts.body);
    return {text:async()=>JSON.stringify(b.token==='member-good'&&b.code==='OWNER-PORT'?{ok:true,user:{name:'owner'},license:{code:'OWNER-PORT'}}:{ok:false,auth:true})};
  }
  assert.equal(url,'https://redis.test');assert.equal(opts.headers.Authorization,'Bearer mock-redis');
  const [op,k,v]=JSON.parse(opts.body);
  if(op==='SET')values.set(k,v);
  return {ok:true,json:async()=>({result:op==='GET'?(values.get(k)||null):'OK'})};
};
async function send(b,auth,method='POST'){
  let status,body;
  const res={setHeader(){},status(n){status=n;return this;},json(v){body=v;return this;}};
  await handler({method,headers:{authorization:auth},body:b},res);
  return {status,body};
}
test('Preview only, checks member ownership, no secret returned, separate commands and stale report protection',async()=>{
  env.VERCEL_ENV='production';assert.equal((await send({action:'status'})).status,403);env.VERCEL_ENV='preview';
  env.VERCEL_GIT_COMMIT_REF='other';assert.equal((await send({action:'status'})).status,403);env.VERCEL_GIT_COMMIT_REF='feature/ai-auto';
  assert.equal((await send({action:'status',token:'wrong'})).status,403);
  assert.equal((await send({action:'agent_pull'},'Bearer wrong')).status,401);
  const auth='Bearer '+env.GOLDSHARK_AGENT_TOKEN;
  const connect={action:'connect',token:'member-good',login:'123456',server:'Broker-Demo',symbol:'XAUUSD',demoConsent:true};
  assert.equal((await send({...connect,demoConsent:false})).status,400);
  let r=await send(connect);assert.equal(r.status,200);assert.equal(r.body.command.desired,'run');assert.equal(r.body.online,false);assert.equal(r.body.executionAllowed,false);
  const revision=r.body.command.revision;
  const before=gasCalls;r=await send({action:'agent_pull'},auth);assert.equal(r.body.command.revision,revision);assert.equal(gasCalls,before);
  assert.equal((await send({action:'agent_report',report:{revision,state:'blocked',error:'not_demo',demoVerified:true}},auth)).status,200);
  r=await send({action:'status',token:'member-good'});assert.equal(r.body.report.demoVerified,false);assert.equal(r.body.online,true);
  assert.equal((await send({action:'agent_report',report:{revision,state:'ready',error:'none',total:5,evaluated:3,correct:2,signal:'BUY',reason:'mock'}},auth)).status,200);
  r=await send({action:'status',token:'member-good'});assert.equal(r.body.report.evaluated,3);assert.equal(r.body.report.executionAllowed,false);
  r=await send({action:'stop',token:'member-good'});assert.equal(r.body.command.desired,'stop');assert.notEqual(r.body.command.revision,revision);assert.equal(r.body.report,null);
  assert.equal((await send({action:'agent_report',report:{revision,state:'ready',error:'none'}},auth)).status,409);
  assert.equal(JSON.stringify(r.body).includes(env.GOLDSHARK_AGENT_TOKEN),false);
  assert.equal((await send({action:'user_ea',token:'member-good'})).status,400);
});
