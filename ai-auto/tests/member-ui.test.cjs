const {chromium}=require('playwright');
const fs=require('node:fs');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||chromium.executablePath(),args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}});
  const html=fs.readFileSync(path.resolve(__dirname,'../../index.html'),'utf8');
  const base='https://goldshark-test.invalid';
  let command=null;
  await page.route('**/*',async route=>{
   const url=route.request().url();
   if(url===base+'/')return route.fulfill({contentType:'text/html; charset=utf-8',body:html});
   if(url===base+'/api/ai-member'){
     const b=route.request().postDataJSON();
     if(b.action==='connect')command={revision:'mock',account:{login:b.login,server:b.server,symbol:b.symbol},desired:'run'};
     if(b.action==='stop')command.desired='stop';
     return route.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,command,report:command?{state:command.desired==='run'?'ready':'stopped',error:'none',demoVerified:command.desired==='run',executionAllowed:false,signal:'WAIT',total:3,evaluated:2,correct:1,bar:Math.floor(Date.now()/1000)-900,reason:'Mock signal'}:null,online:!!command,executionAllowed:false})});
   }
   if(url===base+'/api')return route.fulfill({contentType:'application/json',body:'{"ok":false}'});
   return route.abort();
  });
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(base+'/',{waitUntil:'domcontentloaded'});
  await page.evaluate(()=>{session={mode:'user',token:'mock'};show('dashView');setPage('ai');});
  await page.locator('#aiMemberForm').waitFor({state:'visible'});
  assert.equal(await page.locator('#pgTitle').textContent(),'AI เทรด');
  assert.equal(await page.locator('#secRank').isVisible(),false);
  assert.equal(await page.locator('.rail [data-pg="ai"]').isVisible(),true);
  await page.locator('#aiMemberLogin').fill('123456');
  await page.locator('#aiMemberServer').fill('Broker-Demo');
  await page.locator('#aiMemberConsent').check();
  await page.locator('#aiMemberConnect').click();
  await page.waitForFunction(()=>document.querySelector('#aiMemberSignal').textContent==='WAIT');
  assert.equal(await page.locator('#aiMemberAccuracy').textContent(),'50.0%');
  await page.locator('#aiMemberStop').click();
  await page.waitForFunction(()=>document.querySelector('#aiMemberState').textContent.includes('หยุด AI แล้ว'));
  await page.locator('.rail [data-pg="setup"]').click();
  assert.equal(await page.locator('#secMemberAI').isVisible(),false);
  assert.equal(await page.locator('#eaPick button[data-ea="gm"]').count(),1);
  assert.equal(await page.locator('#eaPick button[data-ea="km"]').count(),1);
  await page.locator('#aiTradeEntry').click();
  await page.locator('#secMemberAI').waitFor({state:'visible'});
  assert.equal(await page.locator('#pgTitle').textContent(),'AI เทรด');
  console.log('Mock member AI navigation, connection, metrics, stop, and SG GM/KM controls passed.');
  if(errors.length)console.log('Page errors (external dependencies mocked):',errors);
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
