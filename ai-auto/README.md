# GoldShark AI Auto V1 — experimental demo
No live trading. Do not merge to main. Existing EA files are untouched.
## Setup
Vercel Preview only: OPENAI_API_KEY and GOLDSHARK_AGENT_TOKEN (independent random secret of at least 32 characters). Never commit secrets. Optional GOLDSHARK_MODEL defaults to gpt-4.1-mini. Deploy feature/ai-auto as Preview; retain deployment protection. Endpoint POST /api/ai-auto requires Bearer agent token and JSON {demo:true,symbol:"XAUUSD",bars:[20–100 closed M15 OHLC bars oldest first]}. It returns an advisory signal and executionAllowed:false. The caller's demo flag is not proof of account type; enforce actual account type in MT5.
## Current status
EA logs telemetry only. AI endpoint is not yet wired to EA. risk.js is a pure prototype, not a production execution gate. Proposed limits: 0.25% equity risk per trade, 2% daily equity stop, one position, minimum 2:1 reward/risk. These are experimental defaults; actual costs, slippage, broker lot rules and cent account units must be validated.
## Acceptance gates
Compile EA in MetaEditor; verify non-demo refusal; verify preview authentication, invalid inputs, timeout and API billing; add authenticated MT5 transport and rate limits; implement broker-side SL/TP, duplicate prevention, restart-safe daily loss state and emergency stop; persist anonymized trade outcomes and evaluate out of sample; backtest and forward test on demo; build dashboard. No automatic parameter changes or real-account enablement in V1.
