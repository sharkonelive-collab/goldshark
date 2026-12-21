const crypto = require('node:crypto');
module.exports = async function(req,res){
 res.setHeader('Cache-Control','no-store');
 if(process.env.VERCEL_ENV !== 'preview') return res.status(403).json({error:'preview_only'});
 if(req.method !== 'POST') return res.status(405).json({error:'method'});
 const secret=process.env.GOLDSHARK_AGENT_TOKEN;
 const supplied=req.headers.authorization || '';
 if(!secret || secret.length<32 || typeof supplied!=='string') return res.status(401).json({error:'unauthorized'});
 const hash=x=>crypto.createHash('sha256').update(x).digest();
 if(!crypto.timingSafeEqual(hash(supplied),hash('Bearer '+secret))) return res.status(401).json({error:'unauthorized'});
 let b=req.body;
 try {if(typeof b==='string') b=JSON.parse(b);} catch{return res.status(400).json({error:'json'});}
 if(!b || b.demo!==true || b.symbol!=='XAUUSD' || !Array.isArray(b.bars) || b.bars.length<20 || b.bars.length>100 || !b.bars.every(x=>x && ['open','high','low','close'].every(k=>typeof x[k]==='number' && Number.isFinite(x[k]) && x[k]>0) && x.high>=Math.max(x.open,x.close,x.low) && x.low<=Math.min(x.open,x.close))) return res.status(400).json({error:'invalid_demo_market_data'});
 if(!process.env.OPENAI_API_KEY) return res.status(503).json({error:'missing_configuration'});
 try{
 const response=await fetch('https://api.openai.com/v1/responses',{method:'POST',headers:{Authorization:'Bearer '+process.env.OPENAI_API_KEY,'Content-Type':'application/json'},signal:AbortSignal.timeout(20000),body:JSON.stringify({model:process.env.GOLDSHARK_MODEL || 'gpt-4.1-mini',store:false,max_output_tokens:250,input:[{role:'developer',content:'Analyze XAUUSD M15 closed OHLC bars ordered oldest to newest. Return an experimental directional signal only. WAIT when uncertain. Never authorize an order.'},{role:'user',content:JSON.stringify(b.bars.map(x=>({open:x.open,high:x.high,low:x.low,close:x.close})))}],text:{format:{type:'json_schema',name:'signal',strict:true,schema:{type:'object',properties:{signal:{type:'string',enum:['BUY','SELL','WAIT']},reason:{type:'string'}},required:['signal','reason'],additionalProperties:false}}}})});
 if(!response.ok) return res.status(502).json({signal:'WAIT',error:'upstream'});
 const data=await response.json();
 const raw=data.output?.flatMap(x=>x.content||[]).find(x=>x.type==='output_text')?.text;
 const result=JSON.parse(raw);
 if(!['BUY','SELL','WAIT'].includes(result.signal)||typeof result.reason!=='string') throw Error('invalid');
 return res.status(200).json({signal:result.signal,reason:result.reason,executionAllowed:false});
 }catch{return res.status(502).json({signal:'WAIT',error:'analysis_failed'});}
};
