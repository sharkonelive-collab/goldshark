#property strict
#property version "1.01"
input string PreviewEndpoint="";
input string AgentToken="";
input int PollSeconds=15;
datetime lastBar=0;
bool Demo(){return AccountInfoInteger(ACCOUNT_TRADE_MODE)==ACCOUNT_TRADE_MODE_DEMO;}
int OnInit(){
 if(!Demo() || _Symbol!="XAUUSD") return INIT_FAILED;
 if(StringFind(PreviewEndpoint,"https://")!=0 || StringLen(AgentToken)<32 || PollSeconds<5) return INIT_PARAMETERS_INCORRECT;
 if(!EventSetTimer(PollSeconds)) return INIT_FAILED;
 Print("GoldShark shadow mode: no orders"); return INIT_SUCCEEDED;
}
void OnDeinit(const int reason){EventKillTimer();}
void OnTimer(){
 if(!Demo()){ExpertRemove();return;}
 MqlRates bars[];
 if(CopyRates(_Symbol,PERIOD_M15,1,50,bars)!=50) return;
 datetime stamp=bars[49].time;
 if(stamp<=lastBar) return;
 lastBar=stamp;
 string body="{\"demo\":true,\"symbol\":\"XAUUSD\",\"bars\":[";
 for(int i=0;i<50;i++){
  if(i>0) body+=",";
  body+=StringFormat("{\"open\":%.8f,\"high\":%.8f,\"low\":%.8f,\"close\":%.8f}",bars[i].open,bars[i].high,bars[i].low,bars[i].close);
 }
 body+="]}";
 char payload[],result[];
 string responseHeaders;
 int n=StringToCharArray(body,payload,0,WHOLE_ARRAY,CP_UTF8);
 if(n<=1) return;
 ArrayResize(payload,n-1);
 string headers="Content-Type: application/json\r\nAuthorization: Bearer "+AgentToken+"\r\n";
 ResetLastError();
 int status=WebRequest("POST",PreviewEndpoint,headers,25000,payload,result,responseHeaders);
 if(status!=200){PrintFormat("GS_AI WAIT: HTTP %d error %d",status,GetLastError());return;}
 string reply=CharArrayToString(result,0,WHOLE_ARRAY,CP_UTF8);
 Print("GS_AI shadow response: ",reply);
 // Intentionally no trade execution until transport and risk tests pass.
}
