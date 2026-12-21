// Pure policy prototype; not connected to MT5 execution.
function assess(s){
 const deny=reason=>({allowed:false,reason});
 if(!s || s.demo!==true || s.enabled!==true) return deny('disabled_or_not_demo');
 if(!['BUY','SELL'].includes(s.signal)) return deny('no_signal');
 for(const k of ['equity','dayStartEquity','entry','stop','take','spread','maxSpread','tickSize','tickValue','minLot','maxLot','lotStep','openPositions','signalAgeSeconds'])
 if(typeof s[k]!=='number'||!Number.isFinite(s[k])) return deny('invalid_'+k);
 if(s.equity<=0||s.dayStartEquity<=0||s.entry<=0||s.stop<=0||s.take<=0||s.tickSize<=0||s.tickValue<=0||s.minLot<=0||s.lotStep<=0||s.maxLot<s.minLot||s.maxSpread<=0||s.spread<0) return deny('invalid_limits');
 if(s.equity<=s.dayStartEquity*0.98||s.openPositions!==0||s.spread>s.maxSpread||s.signalAgeSeconds<0||s.signalAgeSeconds>60) return deny('risk_limit');
 const sign=s.signal==='BUY'?1:-1;
 const distance=sign*(s.entry-s.stop), reward=sign*(s.take-s.entry);
 if(distance<=0||reward<2*distance) return deny('invalid_stop_or_reward');
 const lossPerLot=distance/s.tickSize*s.tickValue;
 const budget=s.equity*0.0025;
 const raw=Math.min(s.maxLot,budget/lossPerLot);
 const lots=Math.floor(raw/s.lotStep)*s.lotStep;
 if(lots<s.minLot||lots*lossPerLot>budget) return deny('lot_below_minimum_or_over_budget');
 return {allowed:true,lots,estimatedStopLoss:lots*lossPerLot};
}
module.exports={assess};
