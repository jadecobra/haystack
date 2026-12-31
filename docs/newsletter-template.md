# LongMuch newsletter template

Issue: #453

Use this template for the weekly breakdown of one stock ticker. Replace every `{{PLACEHOLDER}}` before sending.

---

**Subject:** `{{TICKER}}`: what `{{PRICE}}` buys, and how long it takes to pay back

**Preheader:** "Price is what you pay, value is what you get." Here is what $1 of `{{COMPANY_NAME}}` actually earns.

---

### Price is what I pay

Today, a share of `{{COMPANY_NAME}}` costs **`{{PRICE}}`**. On its own, that number tells me nothing. How do I know if a stock is cheap at $500 or expensive at $10?

Even headline earnings can fool me. Net income can look good while the cash a business actually keeps moves around. The opposite can also be true. Net income can be negative while the cash on the balance sheet looks attractive. Before I decide whether `{{PRICE}}` is the right price, I need to answer a simpler question: for every dollar I hand over today, how much real cash does this business earn each year, and how long will it take to get my money back?

To answer this question, I look at **owner earnings yield**. It turns a stock price back into a cash return I can compare to any other investment option, including a United States Treasury bond.

---

### What am I actually buying?

**`{{COMPANY_NAME}}` (`{{TICKER}}`)**

**Industry:** [`{{SECTOR}}`](https://longmuch.com/sector/`{{SECTOR_SLUG}}`), `{{SUB_INDUSTRY}}` (`{{SCHEME}}`)

Write two or three sentences in plain words. Name what the company sells, who pays for it, and how it turns a sale into cash.

---

### How much is a dollar of `{{TICKER}}` worth?

I use the 30-year U.S. Treasury bond as my "risk-free" baseline. Then I compare `{{COMPANY_NAME}}`'s owner earnings yield against it, using the conservative figure (the lower of the latest fiscal year and the 5-year average).

> **What is owner earnings?** Owner earnings equals operating cash flow minus the smaller of capital spending or depreciation and amortization. It is my conservative estimate of the cash a business can pay out or reinvest each year.

| Measure | Annual yield | Payback (years) | Basis |
| :--- | ---: | ---: | :--- |
| 30-year Treasury yield | `{{DGS30_PCT}}` | `{{TREASURY_YEARS}}` | As of `{{DGS30_AS_OF}}` |
| `{{TICKER}}` owner earnings (latest) | `{{OE_YIELD_LATEST}}` | `{{PAYBACK_LATEST}}` | `{{FY_LATEST}}` 10-K |
| `{{TICKER}}` owner earnings (5-year average) | `{{OE_YIELD_5Y}}` | `{{PAYBACK_5Y}}` | Up to 5 fiscal years |

Does this give me a clear choice of where to invest **$1** between `{{COMPANY_NAME}}` and the Treasury bond?

- **In the 30-year Treasury:** $1 pays **`{{TREASURY_CENTS}}` cents** a year. At that rate, it would take **`{{TREASURY_YEARS}}` years** to get my dollar back, with no growth and "almost no risk" to the principal.
- **In `{{COMPANY_NAME}}` at `{{PRICE}}`:** $1 buys **`{{OE_CENTS_CONSERVATIVE}}` cents** of owner earnings a year on the `{{CONSERVATIVE_BASIS}}` basis (about **`{{OE_PER_SHARE_CONSERVATIVE}}`** per share). At a flat pace, it would take **`{{PAYBACK_CONSERVATIVE}}` years** to get my dollar back.
- **The gap:** At `{{PRICE}}`, I accept **`{{SPREAD_CENTS}}` cents `{{more or less}}`** cash per dollar each year than the Treasury bond pays. `{{One sentence explaining what that gap assumes: either growth is required to close it, or extra cents buffer business risk.}}`

---

### How does `{{TICKER}}` stack up against its top `{{PEER_COUNT}}` peers?

Here is how `{{COMPANY_NAME}}` compares to its peers in `{{SUB_INDUSTRY}}`, using the same conservative basis:

| Ticker | Company | Price | Owner earnings yield | Basis | Payback (years) | Debt to equity |
| :--- | :--- | ---: | ---: | :--- | ---: | ---: |
| **`{{TICKER}}`** | **`{{COMPANY_NAME}}`** | **`{{PRICE}}`** | **`{{OE_YIELD_CONSERVATIVE}}`** | **`{{CONSERVATIVE_BASIS}}`** | **`{{PAYBACK_CONSERVATIVE}}`** | **`{{D_TO_E}}`** |
| `{{PEER_1}}` | ... | ... | ... | ... | ... | ... |
| `{{PEER_2}}` | ... | ... | ... | ... | ... | ... |
| `{{PEER_3}}` | ... | ... | ... | ... | ... | ... |

Add one or two sentences comparing `{{TICKER}}` to the peer group. Tie the observation back to payback years or debt to equity.

---

### Year-end market price vs. Owner Earnings per share valuation

One year can mislead me. Here is `{{COMPANY_NAME}}`'s **Treasury-implied value** (`Owner Earnings / 30 Year Treasury per Share`) from `{{FY_START}}` to `{{FY_END}}` 10-K filings, compared to each fiscal year-end closing price.

> If the market priced `{{COMPANY_NAME}}`'s owner earnings at the 30-year Treasury yield of that year, with zero growth, that column shows what one share would be worth.

| Fiscal year | Owner Earnings per share | 30-year Treasury yield | Treasury-implied value per share | Year-end price | Above or below line |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `{{FY}}` | `{{OE_PS}}` | `{{DGS30_YR}}` | `{{OE_PS / DGS30_YR}}` | `{{YR_END_PRICE}}` | `{{PCT_DIFF}}` |

Close with two short sentences:

1. Explain what the Treasury rate alone did to the yardstick over that window.
2. Name the years the fiscal year-end price sat below or above the Treasury-implied value, and place today's `{{PRICE}}` on that timeline.

---

### Value is what I get

Does `{{PRICE}}` buy enough cash over the long run?

- **What I pay today:** `{{PRICE}}` buys **`{{OE_CENTS_CONSERVATIVE}}` cents** of annual owner earnings per dollar on the `{{CONSERVATIVE_BASIS}}` basis, or a **`{{PAYBACK_CONSERVATIVE}}`-year** wait at a flat pace.
- **What has to be true for the long term:** One sentence on whether owner earnings per share and share count are helping or hurting that wait.
- **What could change the math:** One sentence naming the biggest risk or filing gap (such as debt load, falling margins, higher Treasury yields, or a missing `oe_note` tag).

**One line to carry away:** At `{{PRICE}}`, I am betting that `{{TICKER}}`'s cash earnings per share...

**Check the full numbers:** `https://longmuch.com/{{TICKER}}`

---

### Pre-send checklist

- Match the 30-year Treasury yield date (`{{DGS30_AS_OF}}`) to the price date so both reflect the same market snapshot.
- Confirm every peer row uses the same conservative basis (`latest` or `5y avg`).
- Verify the sector link resolves for S&P 1500 names. Remove the link for non-S&P tickers that use `ICB` or `SEC SIC`.
