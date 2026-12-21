#property strict
#property version "1.00"
// Demo-only telemetry scaffold. No order execution in this revision.
input int PollSeconds=15;
datetime lastBar=0;
int OnInit(){
 if(AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO){
  Print("GoldShark AI Auto: demo account required"); return INIT_FAILED;
 }
 if(PollSeconds<1 || !EventSetTimer(PollSeconds)) return INIT_FAILED;
 Print("GoldShark AI Auto V1: telemetry only"); return INIT_SUCCEEDED;
}
void OnDeinit(const int reason){EventKillTimer();}
void OnTimer(){
 if(AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO){ExpertRemove();return;}
 MqlRates bars[]; ArraySetAsSeries(bars,true);
 if(CopyRates(_Symbol,PERIOD_M15,1,2,bars)!=2) return;
 if(bars[0].time==lastBar) return;
 MqlTick tick; if(!SymbolInfoTick(_Symbol,tick)) return;
 lastBar=bars[0].time;
 PrintFormat("GS_AI symbol=%s bar=%s O=%.8f H=%.8f L=%.8f C=%.8f bid=%.8f ask=%.8f equity=%.2f",
 _Symbol,TimeToString(lastBar),bars[0].open,bars[0].high,bars[0].low,bars[0].close,tick.bid,tick.ask,AccountInfoDouble(ACCOUNT_EQUITY));
}
