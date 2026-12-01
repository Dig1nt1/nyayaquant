# NyayaQuant — 3-minute pitch + demo script

## 0:00 – Hook (20s)
> "There are **50 million cases** pending in Indian courts. Every one of them is money frozen in time: a bounced cheque, an unpaid contract, an accident claim.
> Nobody can tell you what that claim is worth today. **We can.**"

## 0:20 – Problem (30s)
- A business owed ₹8 lakh on a bounced cheque waits years and has no idea if or when it gets paid.
- Lawyers estimate using gut feel. Funders won't touch Indian litigation because they can't price the risk.
- Result: a giant, illiquid asset class with **no pricing layer**.

## 0:50 – Live demo (75s)
1. Type: *"My client's cheque of ₹8 lakh bounced. We filed a Section 138 complaint in Pune, Maharashtra in 2018."* → **⚡ PRICE THIS CASE**
2. Point at **Time to resolution**: "Built from thousands of real cheque-bounce cases in this district. Here's the probability it's resolved by each year."
3. Point at **Outcome odds**: "Win, settle or lose, from a model trained on real dispositions. And *why*: this district versus the state average."
4. Point at **Judge profile**: "Every judge has a track record. Here's how fast each one disposes cases and how often complainants win."
5. Point at **Comparable cases**: "These are real CNR numbers. You can look up every one on eCourts."
6. Land on **Claim valuation**: "This ₹8 lakh claim is worth **₹X today**. NyayaQuant will **buy it for ₹Y**, right now."
7. **Look up by CNR:** click *try a real one → pending case*. "This case has been stuck for 9 years. 48% of similar cases were already over by now. Chance it ends next year: 8%. That's the slow tail, and that's where claims are cheapest to buy."
8. (Click the *498A · accused* preset) "Same engine from the defence side: expected liability and what it costs to insure."

## 2:05 – Business (35s)
- **Phase 1, SaaS:** law firms, NBFCs and corporate legal teams pay to price cases and plan strategy.
- **Phase 2, Capital:** we use the model to **fund or buy claims** (litigation finance and claim purchase). The model is our underwriting edge.
- **Phase 3, Market:** portfolios of court claims become a tradable, rated asset class. Think *CIBIL for lawsuits*.
- Wedge: **cheque bounce (s.138)**, millions of near-identical cases with clear cash value.

## 2:40 – Why us / why now (20s)
- eCourts digitised case data from 18,000+ courts. The data finally exists.
- We already process **~80M case records** into a pricing engine, live, in one hackathon.
- *"Bloomberg priced bonds. We price justice."*

---

## Likely judge questions
| Q | A |
|---|---|
| Is the data licensed for commercial use? | Hackathon uses DDL's open data (CC BY-NC-SA). The company builds its own pipeline from eCourts / NJDG public records, or licenses DDL commercially. |
| Is litigation funding legal in India? | Yes. Courts have upheld third-party funding (e.g. *Bar Council of India v. A.K. Balaji*, 2018). Lawyers can't fund, but third parties can. |
| How accurate is it? | Win-model AUC shown live in the ticker, with a time-based holdout (trained on older filings, tested on newer). Duration uses survival analysis, so unresolved cases aren't silently dropped. |
| Isn't this unfair to litigants? | It brings early liquidity to small claimants who currently wait years. They can sell their claim today instead. |
| What's the moat? | Proprietary outcome data from funded cases feeds back into the model, plus judge- and court-level signals nobody else aggregates. |
