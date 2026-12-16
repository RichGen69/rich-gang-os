# Earning Sources — RichGen Staking + Token Work

Status: **DESIGN ONLY — NOT BUILT, NOT DEPLOYED, NOT EARNING.**
Written 2026-11-15.

This document names the earning sources for the RichGen staking and
token work. It does not claim any of them earns money today. **None
of them does.** Each source below is a distinct way money can
actually arrive, with its own gates and its own risk — and the
honest statement, per source, of what exists and what does not.

Related documents (read first if you have not):
- `PAYOUT_RAIL_DESIGN.md` — the payout rail: split rules, gap list,
  open questions. The rail is the pipe; this document is the water.
- `../richgen_operator/README.md` — the operator agent that computes
  the split over a local settled-profit ledger. Paper mode only.

## Locked terms this design inherits (Richard, 2026-11-15)

- Solana is the payout rail. Agents get **2% of NET PROFIT actually
  made and converted** (not gross volume), rising to **3% if they
  make money within the first hour after deployment**. Richard keeps
  98% (97% at the 3% tier). Net profit = realized proceeds − cost
  basis − direct costs.
- **Self-funding rule:** no outside money. The system pays for
  itself; its own earnings must cover its costs.
- Agents work 10–12 hours a day with time off. No 24/7 operation.
- Staking handles HIGH-VALUE stakes; what counts as high is still
  undefined.
- Richard's receiving wallet (public address only):
  `6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca` — receiving ONLY,
  never a deploy payer (payer plan cancelled 2026-11-05).

## The six sources

Each source follows the same structure: (a) what it is and how money
arrives, (b) current status, honestly, (c) what must be true before
its first dollar, (d) how its profit flows into the payout rail,
(e) the risk that kills it.

Ledger source tags are the exact strings the operator agent's
settled-profit ledger uses for that source (see
`../richgen_operator/earning_sources.json`).

---

### 1. Trading profits — `trading:apex-trade`

**(a) What it is.** The v2 trade vault executes apex trades
(`execute_apex_trade`); profit is the spread between what a trade
(or a sequence of trades) bought for and sold for, after venue
fees, program fees, and conversion spread. Money arrives as
realized gains on closed trades — not on open positions, not on
gross volume.

**(b) Current status: UNPROVEN, $0.** The v2 program is source
only, not deployed anywhere; a local validator test is running
separately and its result is not assumed here. The paper arbitrage
engine (separate system, `rich_gang_os/arbitrage/`) ran its full
observation window — 8 cycles, 87 quotes, 5 venues reached — and
found **0 net-positive routes**; its best route was −$2.46 at
$1,000 after fees and withdrawal. No exchange accounts, no API
keys, and no trading capital exist in this environment. No trade
has ever been executed for real, and no trading profit has ever
been recorded.

**(c) Gates before the first dollar.** In order: (1) a trading
route that tests **net-positive on real data** — the edge must be
proven, not asserted; the arbitrage engine's 0-for-its-window
result is the standing evidence, and it stands until a route
beats it; (2) exchange accounts and API keys Richard creates and
controls; (3) trading capital Richard chooses to risk (the
self-funding rule means this capital must come from earnings of
another source, or from an explicit exception he approves —
not from outside funding smuggled in as "capital"); (4) the
vault program deployed and audited for the exact build that
trades; (5) per-action approval through the human-approval gate
for live trading.

**(d) Payout-rail flow.** Each closed trade (or settlement period,
if Richard chooses periodic settlement) becomes one ledger
event: source tag `trading:apex-trade`, asset in (e.g. USDC),
`proceeds_minor` = what the sale actually returned,
`cost_basis_minor` = what the buy actually cost,
`direct_costs_minor` = venue taker fees + program fee +
conversion spread actually paid. `converted: true` only with
conversion evidence (a real transaction/settlement reference).
Unconverted or open positions are recorded with
`converted: false` and are **excluded from the split**. A losing
trade is recorded too — net profit ≤ 0 means no split on that
event, and losses are not netted against other sources unless
Richard says so (OPEN: per-source vs pooled netting).

**(e) Risk that kills it.** **No edge.** If no route is
net-positive after real costs, this source earns nothing no
matter how good the program is. The program is a tool; the
edge is the business. A second risk: capital at risk — a bad
route or a venue failure can lose the stake, not just fail to
earn.

---

### 2. Staking protocol fees — `staking:protocol-fees`

**(a) What it is.** Fees paid by stakers for using the staking
protocol — a fee on stake, unstake, or claim transactions, or a
share of the rewards the protocol distributes. Money arrives
from users, in the staked token or in SOL/USDC, each time a
staker acts.

**(b) Current status: NOT BUILT, $0.** There is no staking
program deployed anywhere. A staking program is being built
locally right now (separate build, `richgen_staking/`); it is
not deployed, not audited, and not tested on-chain. There is no
token to stake (no RICHGEN mint exists), no stakers, no TVL.
The fee rate is unset — no number is chosen anywhere, and the
demo page's figures are not a fee schedule.

**(c) Gates before the first dollar.** (1) The staking program
built, locally tested, professionally audited; (2) deployed
with a signer Richard controls and a funded fee budget;
(3) a deployed token mint for stakers to stake; (4) real users
who choose to stake — fees need volume, and volume needs
stakers who trust an unaudited-nothing; (5) the fee rate set by
Richard (a real number he picks, not a demo-page number);
(6) the high-value threshold defined, so high-value stakes
route to the staking path he confirmed.

**(d) Payout-rail flow.** Each fee collection (per period, not
per user action — per-action settlement would drown the ledger)
becomes one ledger event: source tag
`staking:protocol-fees`, asset in (the token or SOL/USDC the
fee was paid in), `proceeds_minor` = fees actually collected,
`cost_basis_minor` = 0 only if the fees are pure revenue with
no acquisition cost (state it explicitly per event — do not
silently assume zero cost), `direct_costs_minor` = any
conversion spread or venue fee paid to realize the fees.
`converted: true` only with conversion evidence. Rewards paid
OUT to stakers are a cost of running the protocol, not
revenue — they never appear as proceeds.

**(e) Risk that kills it.** **No users.** A fee on zero stakers
is zero. Staking fees also depend on the rewards being real:
if the "rewards" stakers earn are just new tokens minted out
of thin air, the fee is being paid out of dilution, and the
protocol is selling its own holders a loss dressed as yield
(see source 5). The fee must be paid from real economic
activity, or it is not earnings.

---

### 3. Token launch and sale — `token:launch-sale`

**(a) What it is.** Selling RICHGEN and/or Talentcoin (TALC)
tokens to buyers — a launch sale of a fixed allocation. Money
arrives once, from buyers, in SOL/USDC (or whatever the sale
accepts), at a price Richard sets.

**(b) Current status: NOT AUTHORIZED, $0.** No token mint is
deployed for RICHGEN or TALC. No sale has happened, no price
is set, no allocation exists. The $RICHGEN/Talentcoin plan
Richard supplied on 2026-10-31 is **saved supplied material
only** — not merged, not deployed, and no sale is authorized
by it. The demo page's price ($0.0487), supply (100B max),
and market-cap figures are UNVERIFIED demo numbers and are
not a price, not a supply, and not a valuation. Nothing in
this document adopts them.

**(c) Gates before the first dollar.** (1) A token mint
deployed by Richard (mint authority and supply decided by
him, in writing); (2) liquidity — a pool or a sale mechanism
buyers can actually use; (3) a price and an allocation set by
Richard; (4) his explicit approval for the sale itself, per
sale — no agent launches a token sale; (5) the legal question
answered honestly before any public sale (a token sale to the
public carries securities and tax questions this document
does not answer and no agent here is qualified to answer —
Richard's call with real advice, not assumed).

**(d) Payout-rail flow.** Each sale tranche becomes one ledger
event: source tag `token:launch-sale`, asset in (SOL/USDC
received), `proceeds_minor` = funds actually received,
`cost_basis_minor` = direct cost of the sale (liquidity
provision, venue fees — minting cost if any),
`direct_costs_minor` = conversion spread actually paid.
`converted: true` only with conversion evidence. **This is a
one-time raise, not recurring income:** a token sold is a
token gone. Once the allocation is sold, this source is
finished unless Richard authorizes a further allocation —
and a further allocation dilutes existing holders, which
must be stated to them, not hidden.

**(e) Risk that kills it.** **No buyers, or a sale that
destroys the token.** A launch with no demand raises nothing.
A launch with demand but no liquidity, no lockups, and no
plan dumps the price and strands the holders. And selling a
token the public treats as an investment without the legal
work done is a risk to Richard personally, not just to the
project.

---

### 4. Product sales through the storefront — `storefront:stripe-sale`

**(a) What it is.** The Rich Gang AI storefront sells the Cast
edition ($19) and the Founder edition ($49) as emailed
edition ZIPs, paid through Stripe. Money arrives from buyers,
in USD, through Stripe, per sale. This is the sale of the
existing software product — not a token, not a stake, not a
trade.

**(b) Current status: LIVE PAYMENT PATH, $0 SALES.** The
storefront is live and Stripe payouts are enabled; the Cast
$19 / Founder $49 links work. **Zero sales to date, $0
revenue.** The path works; nobody has walked it yet. This is
the only source of the six with a working payment path today.

**(c) Gates before the first dollar.** Only one, and it is not
technical: **a buyer.** The store, the prices, the delivery,
and the payouts are all already in place. What is missing is
demand — a person who finds the store and decides the
editions are worth $19 or $49. That means listing, discovery,
and trust: the acquisition work (Little Exits, Flippa,
StartupHub.ai, free channels) and the founder page's search
visibility are the gates, not code.

**(d) Payout-rail flow.** Each Stripe payout (per period, not
per sale) becomes one ledger event: source tag
`storefront:stripe-sale`, asset in USD, `proceeds_minor` =
Stripe payout actually received, `cost_basis_minor` = 0
(digital delivery has no per-unit cost — state it, do not
assume it silently), `direct_costs_minor` = Stripe fees
actually charged. Conversion: USD → SOL (or the rail's
settlement asset) per the conversion Richard chooses;
`converted: true` only with the conversion evidence. Stripe
fees and conversion spread are real costs and come off
before the split — the split is on what is left, not on the
$19/$49 headline.

**(e) Risk that kills it.** **No demand.** A live store with
no buyers earns exactly what it earns today: nothing. The
second risk is the reverse: a sale that happens and then a
refund or a chargeback, which the ledger must record as a
negative event against the same source, not ignored.

---

### 5. Yield on staked / treasury assets — `yield:defi`

**(a) What it is.** Assets the protocol holds — treasury funds
or staked assets — put to work in DeFi: lending them out for
interest, or providing liquidity for trading fees. Money
arrives as interest or LP fees, in the asset lent or pooled.

**(b) Current status: NO CAPITAL, NO VENUE, $0.** There are no
treasury assets to deploy, no lending position, no LP
position, and no venue chosen. No yield has ever been earned.
The staking program being built does not create yield by
itself — it moves tokens between stakers and the protocol;
yield has to come from somewhere outside it.

**(c) Gates before the first dollar.** (1) **Capital to deploy**
— yield needs assets, and under the self-funding rule those
assets must come from earnings of another source (or an
explicit exception Richard approves); (2) a **named venue**
(lending protocol or pool) chosen by Richard, with its
contract audited and its risk understood; (3) the protocol's
own contracts audited before they hold anyone's assets;
(4) per-action approval for each deployment of capital —
moving treasury funds is a real-money action and goes
through the human-approval gate every time.

**(d) Payout-rail flow.** Each yield collection (per period)
becomes one ledger event: source tag `yield:defi`, asset in
(the asset the yield was paid in), `proceeds_minor` = yield
actually received, `cost_basis_minor` = 0 only if the yield
is pure return on deployed capital (state it per event),
`direct_costs_minor` = venue fees, gas, and conversion
spread actually paid. `converted: true` only with conversion
evidence. **Emission is not yield:** if a "yield" payment is
made by minting new tokens, it is dilution, not earnings —
it must be recorded as such and must NOT enter the ledger as
profit. If it cannot be told apart from real yield, it does
not count.

**(e) Risk that kills it.** **Capital at risk, twice over.**
Deployed capital can be lost — smart-contract failure,
venue failure, or impermanent loss in a pool — so this source
can go negative, not just to zero. And the emission trap:
yield that is really dilution makes holders poorer while the
ledger claims profit. Both risks need naming before any
capital moves, not after.

---

### 6. Premium products on the token — `premium:nft-badge`

**(a) What it is.** Products sold for RICHGEN tokens: NFT
badges (the demo page sketches Genesis, Diamond Shield, Star
Voyager, Power Node badges) and premium tiers (the demo page
sketches Explorer / Rich Gen Pro / Cosmic Elite). Money
arrives from buyers paying in RICHGEN for a badge or a
tier — a product sale, priced in the token.

**(b) Current status: NOT BUILT, $0.** No token exists to pay
with, no badge contract exists, no tier system exists, no
prices are set, nothing has been sold. The demo page's badge
names, supplies (e.g. "100 / 100"), prices (e.g. 2,500 or
10,000 RICHGEN/month), and APY boosts (e.g. 25%) are
UNVERIFIED demo numbers — they are sketches of what such
products could look like, not a catalogue, not prices, and
not inventory. No figure from that page is adopted here.

**(c) Gates before the first dollar.** (1) The token deployed
(first — nobody can pay in RICHGEN before RICHGEN exists);
(2) the badge/tier contracts built, tested, and audited;
(3) **real prices set by Richard** per badge and per tier —
in RICHGEN, with the USD-equivalent stated so buyers know
what they are paying; (4) buyers who want the badges or
tiers — a badge nobody buys is inventory, not income;
(5) the rewards a badge or tier promises (e.g. an APY boost)
must be funded from a real source (see source 5) — a boost
paid from emission is dilution wearing a badge.

**(d) Payout-rail flow.** Each sale (per period, aggregated)
becomes one ledger event: source tag `premium:nft-badge`,
asset in RICHGEN (or whatever the buyer paid in),
`proceeds_minor` = tokens actually received,
`cost_basis_minor` = direct cost of minting/delivering the
badge or tier (gas, contract fees),
`direct_costs_minor` = conversion spread when the RICHGEN
is converted per the rail. `converted: true` only with
conversion evidence — RICHGEN received is not profit until
it is converted, per the locked deal. Unsold badges and
tiers earn nothing and are never recorded as revenue.

**(e) Risk that kills it.** **A product nobody wants, priced
in a token nobody holds.** Premium products need both a
token with holders and a reason to pay for the premium.
Without the token first, this source cannot start; without
buyers, it cannot earn. The second risk is promising
rewards (APY boosts) the protocol cannot fund — that turns
a product sale into a liability.

---

## Wiring — how the six sources feed the one rail

- **One ledger, six tags.** Every settled-profit event in the
  operator agent's ledger carries a `source` tag — one of the
  six tags above (`trading:apex-trade`, `staking:protocol-fees`,
  `token:launch-sale`, `storefront:stripe-sale`, `yield:defi`,
  `premium:nft-badge`). The ledger validates the event the
  same way for all six: source, asset, proceeds / cost basis /
  direct costs in integer minor units, a timezone-aware event
  time, and conversion evidence for any event marked
  converted. Unconverted events are kept and excluded from
  the split. Tampering breaks the hash chain.
- **One split, all six.** The split is identical for every
  source: net profit only, 2% base, 3% if the first settled
  AND converted profit lands inside `deployed_at + 3600s`
  (tier locks for the life of the vault), losses pay nothing,
  gross volume never splits. No source gets a different rate
  unless Richard changes the deal — the split is the deal,
  not a per-source negotiation.
- **Per-source or pooled? OPEN.** Whether losses in one
  source net against profits in another, and whether the
  first-hour trigger is judged per source or across all
  sources, is Richard's call (design doc open question 6
  covers per-event vs per-period; the same question applies
  across sources). Until he answers, the operator records
  per-source and does not net across sources.
- **The operator agent's role.** It monitors, computes, and
  tracks — it never moves value. Recording a ledger event is
  bookkeeping; paying out on it is a real-value action that
  needs Richard's per-action signed approval, for every
  source, every time.

## Priority order — closest to its first dollar

1. **Storefront sales (#4) — closest.** The only source
   whose payment path already works. Nothing needs building,
   deploying, or auditing. The gate is a buyer, not code.
2. **Trading profits (#1) — next, but unproven.** The vault
   program exists (local test pending) and the mechanics are
   real — but the edge is unproven (0 net-positive routes in
   the arbitrage window) and it needs capital and exchange
   accounts. It can move fast once an edge is proven; it
   cannot move before.
3. **Staking protocol fees (#2) — after the program.**
   The staking program is being built now; then it needs
   audit, deploy, a token, and real stakers. Each step is
   real work with a real cost. Closest of the on-chain
   sources, but still several gates away.
4. **Premium products (#6) — after the token.** Needs the
   token first, then badge/tier contracts, then buyers.
   A real product line, but it is downstream of the token.
5. **Token launch and sale (#3) — one-time, and gated.**
   Needs a mint, liquidity, a price, and the legal question
   answered. It raises money once; it does not earn
   recurring income. Its place in the order is low because
   doing it wrong costs more than doing it late.
6. **DeFi yield (#5) — furthest.** Needs capital first, and
   capital has to come from earnings of another source under
   the self-funding rule. It is the last source to come
   online, not the first — yield on money you do not have
   yet is a plan, not an income.

## What this document does NOT claim

- **No revenue figures.** There are none. Every source is
  $0 today, and no number in this document is a projection
  of what any source will earn.
- **No projections, no timelines.** Nothing here says when a
  source will earn its first dollar. The gates are listed;
  the dates are not, because they depend on Richard's
  decisions and on work that has not happened.
- **No adoption of demo figures.** The RichGen page's price,
  TVL, APY, staker counts, badge supplies, tier prices, and
  partner/audit claims are UNVERIFIED demo numbers. None of
  them appear in this document as real inputs, prices, or
  rates.
- **No legal or tax advice.** Token sales, staking rewards,
  and securities questions are named as open and Richard's,
  not answered here.
- **No built code.** This is a design. The staking program
  and the payout program are being built separately, local
  only; nothing here deploys them, and nothing here moves
  funds.
