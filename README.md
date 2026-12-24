<div align="center">

# SwasthyaGrid

*Finds the health centre that is about to run out of a medicine, and gets stock moving before it does.*

[![Live app](https://img.shields.io/badge/Live_app-swasthyagrid.vercel.app-2dd4a7?style=for-the-badge&logo=vercel&logoColor=white)](https://swasthyagrid.vercel.app)
[![License](https://img.shields.io/badge/license-Apache_2.0-93691f?style=for-the-badge)](LICENSE)

![Sarvam Saaras v4](https://img.shields.io/badge/Sarvam_Saaras_v4-listens-5b8def)
![Sarvam Bulbul v4 Flash](https://img.shields.io/badge/Sarvam_Bulbul_v4_Flash-speaks-5b8def)
![Sarvam 105B](https://img.shields.io/badge/Sarvam_105B-answers-5b8def)
![Sarvam Document AI](https://img.shields.io/badge/Sarvam_Document_AI-reads_the_register-5b8def)
![Sarvam Prism](https://img.shields.io/badge/Sarvam_Prism-suggests_the_order-5b8def)

[What Sarvam does here](#what-sarvam-does-here) &middot;
[Run it](#run-it-in-one-command) &middot;
[The problem](#the-problem) &middot;
[How it works](#how-it-works) &middot;
[Tests](#testing-and-evaluation) &middot;
[Limitations](#known-limitations)

</div>

---

A health centre has 3 vials of anti-snake venom left, and it uses 2 a day. The district warehouse 20 km away
has 120. Nobody there knows, because the count is written in a paper register that reaches the district days
later.

SwasthyaGrid closes that gap in four steps:

1. **Record.** Staff photograph the register page, or say the entry in Hindi, Hinglish or English. The app reads it back, and nothing is saved until a person confirms.
2. **Warn.** The district sees which centre will run out, and when.
3. **Propose.** The app works out which warehouse can cover it, and suggests which delivery should go first. An officer approves.
4. **Deliver.** The truck is tracked until the health centre confirms receipt.

This is a working prototype for five districts and 40 health centres in Rajasthan. **All facility, stock and
delivery data is simulated.**

| Photograph the register | See which delivery goes first |
|---|---|
| <img src="docs/v2-shots/readme/scan.png" alt="Voice register page with four rows read from a photo, waiting for confirmation"> | <img src="docs/v2-shots/readme/prism.png" alt="Recommendations board with the Prism suggestion on the first card"> |

## What Sarvam does here

Every AI call in this repository goes to Sarvam, with one API key.

| Product | What it does for the user | Why this one | Code |
|---|---|---|---|
| **Saaras v4** (realtime) | Turns the spoken register entry or question into text | Follows Hindi and English mixed in one sentence, and writes quantities as digits | [`sarvam_stt.py`](backend/app/voice/sarvam_stt.py) |
| **Bulbul v4 Flash** (streaming) | Reads the entry back and speaks answers | Starts speaking while the answer is still being written | [`sarvam_tts.py`](backend/app/voice/sarvam_tts.py) |
| **Sarvam 105B**, conversations model | Voice answers, reading a spoken entry into rows, the morning briefing | No reasoning step, so the first word comes sooner | [`router.py`](backend/app/llm/router.py), [`session.py`](backend/app/voice/session.py) |
| **Sarvam 105B**, reasoning model | Typed questions | Plans which data to look up before it answers | [`tool_loop.py`](backend/app/agents/tool_loop.py) |
| **Document AI** | Reads a photo of the paper register into rows | Handles Hindi and English on one page and returns a confidence for each cell | [`scan.py`](backend/app/register/scan.py) |
| **Prism** | Suggests which pending delivery should go first | Returns probabilities, which can be ranked | [`triage_service.py`](backend/app/services/triage_service.py) |

**The rule behind all of it: models read, explain and suggest. They never decide.** Days of cover, quantities
and priorities come from ordinary arithmetic. Stock changes only when a person confirms, and a truck leaves
only when an officer approves.

### What we measured

On 25 December 2026, calling Sarvam from a laptop:

| Measure | Result |
|---|---|
| Voice agent evaluation, 40 questions in English, Hindi and Hinglish | 37 passed. The other 3 were correct answers found with a different tool from the one the test expects |
| Release the microphone to a filled-in draft | about 1.3 s |
| Typed question to first spoken word, server side, median of 5 | 1.0 s |
| Register photo to a filled-in draft | 4 to 7 s |
| Prism's ranking of the pending deliveries | under 1 s |

The page reader got every cell right on four test pages, but those were rendered on a computer, two of them in
handwriting-style fonts. **Real handwriting has not been measured yet.** Details of every probe are in
[`docs/probes/2026-12-sarvam.md`](docs/probes/2026-12-sarvam.md).

### Three things that took work

- **The model once described a health centre without looking it up.** The prompt already forbade it. Now, when a question names a district or a numbered health centre, the code requires a data lookup before any answer ([`names_a_place`](backend/app/tools/resolve.py)).
- **Asking Prism "is this urgent?" was no help.** All 16 pending deliveries scored between 94 and 97 percent. We ask which one should go first instead, in both list orders because order sways the answer, and average the two.
- **Voice stopped after a quiet minute.** Sarvam ends an idle speech connection with an error marked fatal. In a hold-to-talk app a quiet minute is normal, so the app now reconnects when the officer next speaks.

### If something fails

| Part | Fallback |
|---|---|
| Speech | Saaras v4 and Bulbul v4 Flash, then Saaras v3 and Bulbul v3. The page names the pair in use |
| Language | Sarvam 105B, then Gemma 4 hosted by Sarvam |
| Reading a spoken entry | Sarvam 105B, then built-in rules. A medicine or quantity that was not said is rejected |
| Prism | The suggestion disappears and the board works as before |
| No key at all | Dashboards, forecasts, recommendations, deliveries and typed register entries all still work |

## Sarvam Year-End Hackathon

SwasthyaGrid existed before the event. This is what is new.

| Before | Built during the hackathon |
|---|---|
| Dashboards, forecasts, the recommendation engine, the delivery simulation | Scanning a paper register page with Document AI |
| A voice agent and voice register running on Gnani for speech and Gemini for language, with Sarvam only as a fallback | Speech, chat, briefing and typed questions all moved to Sarvam, and the other providers removed |
| | Prism's suggestion of which delivery goes first |
| | The required data lookup, the idle reconnect and the new evaluation run |

The commits on this repository from 25 December 2026 onwards show the work.

## Run it in one command

```bash
git clone https://github.com/harshkawatra11/SwasthyaGrid-HealthTech.git
cd SwasthyaGrid-HealthTech
docker compose up --build
```

Open <http://localhost:3000>. No key is needed to start.

To turn on speech, scanning, answers and the Prism suggestion, get a key from the
[Sarvam dashboard](https://indus.sarvam.ai), then:

```bash
cp .env.example .env        # set SARVAM_API_KEY=your key in this file
docker compose up --build
```

**Try this first**

1. Open **Voice register**, choose a centre, hold the microphone and say "Paracetamol ke 120 strip aaye, 30 diye". Then say "haan, confirm".
2. On the same page, choose **Scan the paper register** and use a photo with the columns medicine, received, issued and wasted. Photograph only the stock page, with no patient names.
3. Open **Recommendations**, look for the "Prism: send first" label, and approve a delivery.
4. Open **Voice Control Room** and ask "Kota mein kitne PHC critical hain?"

## The problem

Across India's public healthcare system, 38,241 Primary Health Centres and Community Health Centres (31,882 PHCs and 6,359 CHCs, MoHFW *Health Dynamics of India* 2022-23) provide frontline care. Operational data from these facilities often lives in paper registers, spreadsheets and monthly summaries. When a rural PHC runs out of Anti-Snake Venom, Anti-Rabies Vaccine, Oxytocin or Adrenaline, the district office can learn about it days after the stock reached zero, while a sibling facility a short drive away holds a surplus of the same item.

Health management information systems mostly record what went wrong last month. They do not forecast tomorrow's depletion or work out where stock should move. SwasthyaGrid computes stock burn rates and bed saturation ahead of time, proposes inter-facility and warehouse-to-facility movements with a confidence score and stated reasons, and requires a human approval before anything is dispatched.

### In numbers

**Scale.** Key-medicine availability in public facilities ranges from 45% to 80% across state studies: 45.2% in Punjab (80 facilities), 51.1% in Haryana, 72.2% in Puducherry's state PHCs, 74.2% in Gadag, Karnataka, and 77% in Puducherry's central PHCs (PMC8654139, PMC10292169, Kotwani 2015). 60% of Haryana's medicine gaps last 3 to 6 months, not days.

**Severity: who is hurt when the shelf is empty.**

| Condition | Medicine a PHC must hold | Burden in India |
|---|---|---|
| Snakebite | Anti-snake venom | 58,000 deaths a year (eLife 2020) |
| Rabies | Anti-rabies vaccine | 5,726 deaths a year (WHO) |
| Childbirth | Oxytocin | MMR 93 per 1,00,000 births (SRS 2019-21) |
| Dengue | IV fluids | outbreak signal 4 to 6 weeks before the peak (IDSP study) |

**Economic loss, on both sides of the same shelf.** Families pay: 43.4% of India's health spending is out of pocket (NHA 2022-23, down from 64.2% in 2013-14), and in Odisha over 70% of people buy medicines privately when the public facility has none. The state loses stock it already paid for: CAG audits found ₹390.26 Cr of medicine expired in Telangana's stores and ₹168 Cr in Odisha's, about ₹1.97 Cr and ₹0.96 Cr per district per year; Telangana also issued ₹17.13 Cr of drugs with 1 to 89 days of shelf life left. More staff cannot close the gap either: 79.9% of CHC specialist posts are unfilled (MoHFW HDI 2022-23).

The medicine is often already inside the district. Nobody adds up facility stock district-wide each morning, because it is nobody's job. SwasthyaGrid makes it one officer's five-minute job; see [Impact model](#impact-model) for what that is worth at national scale.

## How it works

```mermaid
flowchart LR
  subgraph Browser
    UI[Dashboard, Next.js 16]
    REG[Voice register<br/>speak, scan or type]
    VP[Voice Control Room]
  end
  subgraph Backend[FastAPI on Cloud Run]
    API[REST and live updates]
    WS[Voice WebSocket]
    DRAFT[Register draft<br/>saved only on confirm]
    ENGINE[Forecast and<br/>recommendation engine<br/>no AI model]
    SIM[Delivery planner<br/>and simulator]
  end
  subgraph Sarvam
    STT[Saaras v4]
    TTS[Bulbul v4 Flash]
    LLM[105B]
    DOC[Document AI]
    PRISM[Prism]
  end
  UI --> API
  REG --> DRAFT
  VP --> WS
  WS --> STT & TTS & LLM
  DRAFT --> DOC & LLM
  DRAFT -- confirmed entry --> ENGINE
  LLM -- read-only lookups --> ENGINE
  ENGINE -- pending deliveries --> PRISM
  ENGINE -- officer approves --> SIM
  API --> ENGINE & SIM
```

### One voice question

```mermaid
sequenceDiagram
  participant O as Officer
  participant B as Backend
  participant S as Saaras v4
  participant L as Sarvam 105B
  participant T as 13 read-only lookups
  participant V as Bulbul v4 Flash

  O->>B: microphone audio, 100 ms at a time
  B->>S: stream audio
  S-->>B: transcript
  B->>L: question and lookup list
  L-->>B: which lookups to run
  B->>T: run them together
  T-->>B: live numbers
  B->>L: numbers, ask for the answer
  L-->>B: answer, streamed
  B->>V: one sentence at a time
  V-->>O: speech
  Note over O,B: speaking again interrupts the answer
```

- **Grounded.** Facts about facilities, stock and deliveries come from a lookup in the same conversation. The page shows which lookups ran.
- **Interruptible.** The answer stops when the officer speaks at least two words, or presses Stop.
- **Read-only.** The voice agent cannot approve, reject, send or cancel anything.
- **Names as people say them.** "Kota ka PHC chaar", "rural fourteen" and Devanagari names are matched to the right facility.

### What the system decides and what it proposes

| Concern | Deterministic engine | Language model |
|---|---|---|
| Days of cover, stock-out risk | Decides | Never |
| Bed occupancy risk | Decides | Never |
| Transfer and replenishment candidates, quantities, priority | Decides | Never |
| Recommendation confidence score | Decides | Never |
| Shipment status, position and ETA | Derived from the simulated trip | Never |
| Which delivery to look at first | Sets the priority | Prism suggests an order beside it |
| Register entry | Applies it after a person confirms | Reads the speech or the photo |
| Approve, modify, reject | Requires a human | Never |
| Briefings, Ask answers, spoken answers | Supplies numbers through tools | Phrases the answer |

A model never changes stock, a priority or a delivery.

## The recommendation engine

There is no language model anywhere in this engine. Every recommendation is generated by arithmetic over the forecast tables, which is exactly what makes it auditable: a reviewer can trace any recommendation back to the stock row and the rule that fired, rather than trusting an opaque model's judgement.

| Rule | Value |
|---|---|
| Stock trigger | `days_remaining < reorder_threshold_days` (default 5) |
| Critical priority | under 3 days, or an emergency medicine under 5 days |
| High priority | under 4 days |
| Replenishment target | 21 days of cover from the district warehouse |
| Lateral transfer target | 7 days of cover from a same-district facility with surplus, chosen only when it is at least 30 minutes faster than the district warehouse |
| Confidence | a blend of forecast confidence, distance, emergency flag and demand factors, clamped between 40 and 98 |
| Stable id | `sha1` of type, source, target and subject, so re-running the engine never renumbers an existing recommendation |

Bed redirects target the nearest same-district CHC under 85% predicted occupancy; staff transfers source from a same-district facility with a low-risk doctor available. Both fall back to "no recommendation" rather than proposing something that does not make sense, which is why the demo data does not always show every type in every district (see [Known limitations](#known-limitations)).

## The supply chain simulation

The supply chain is a deterministic simulation on top of real road geometry. It exists so that a recommendation has somewhere to go.

- **Master data.** 6 warehouses (one state central warehouse in Jaipur and one district drug warehouse per district), 31 vehicles in 5 classes (two of them refrigerated), 40 drivers, a catalogue of 12 medicines: 7 acute tracer medicines and 5 chronic-disease medicines (amlodipine, telmisartan, metformin, glimepiride, atorvastatin), with pack sizes, weights and cold-chain flags, 365 precomputed road routes, and 90 days of shipment history for charts.
- **Simulator.** An accelerated clock (default 60 simulated seconds per real second) drives a tick loop once per real second. A trip is a list of segments (load, drive, dwell, incident). Position, status and events are derived from the trip and the current sim time, so a restart reproduces the same history. Incidents (traffic, checkpost, tyre puncture and similar) and refrigerated-cargo temperature excursions are drawn from a seeded random source keyed on the shipment id.
- **Planner.** Picks the smallest adequate vehicle class, then a driver on shift with driving hours to spare, and reserves warehouse stock. Shipments that cannot be assigned stay queued with a readable reason (for example "No refrigerated vehicle free at DDW Kota until 15:40").
- **Statuses.** `recommended`, `approved`, `loading`, `in_transit`, `delayed`, `arrived`, `delivered`, `cancelled`. All but the last two stored ones are derived from the trip timeline.
- **Routes.** Road paths come from OSRM, precomputed into `backend/data/routes.json` by `backend/scripts/build_routes.py`. The app never calls OSRM at runtime.
- **Live updates.** `GET /api/v1/logistics/stream` is a Server-Sent Events stream with `tick` (vehicle positions, every second), `shipment`, `risk`, `recommendations` and `kpis` events. The dashboard opens it with `EventSource`.
- **Proof-of-delivery loop with the CRM.** When a truck reaches a facility the shipment becomes `arrived`. Facility staff open the CRM, see the incoming delivery, and confirm the received quantities. The CRM calls the backend (`POST /shipments/{id}/pod` with a service token), then increments stock in Firestore in a transaction, then tells the backend the stock was applied. The backend marks the shipment `delivered`, refreshes recommendations, and the dashboard shows the facility's risk dropping without a reload. The sequence is idempotent: a repeated confirmation changes nothing.

## Command Centre and insights

The `risk_index` (0 to 100, shown per district on the league table and the choropleth) is a weighted blend: critical-facility share, stress-facility share, count of stock-out items, bed pressure next week over a 70% baseline, and a flat addition when any doctor is at high absence risk. The facility risk matrix and the medicine-by-district heatmap both use the same five-bin `heatColor` scale (best, good, watch, poor, worst), so a colour means the same thing everywhere in the product.

<p align="center"><img src="docs/v2-shots/readme/command-heatmap.png" alt="Facility risk matrix heatmap" width="80%"></p>

The AI briefing on the Command Centre is written by Sarvam 105B from the compact `state-summary` JSON and cached for 10 minutes. Its prompt forbids inventing numbers. Without a key, or on an API error, a fixed template built from the same numbers takes over, and the card says "Automatic summary" instead of "AI briefing".

The Inventory page's stock-cover heatmap is the same idea applied to medicines instead of dimensions: rows are facilities, columns are the catalogue's 12 medicines: 7 acute tracer medicines and 5 chronic-disease medicines (amlodipine, telmisartan, metformin, glimepiride, atorvastatin), colour is days of cover.

<p align="center"><img src="docs/v2-shots/readme/inventory-heatmap.png" alt="Inventory cover heatmap" width="90%"></p>

## Every page

The sidebar groups pages as follows. All pages are scope-aware: a global district scope (`all` or one of the five districts) is kept in the URL search parameter `d` (for example `/inventory?d=district_kota`) and restored from `localStorage`.

| Group | Page | Route | Notes |
|---|---|---|---|
| Command | Command Centre | `/command` | State KPIs, Rajasthan choropleth, district league table, facility-by-dimension heatmap, live trucks, AI briefing. `/` and `/overview` redirect here. |
| Command | Voice Control Room | `/voice` | Glass orb, live transcript, tool trace, fact cards, typed fallback |
| Command | Voice register | `/register` | Speak, photograph or type the day's stock register, hear it read back, confirm, and stock and risk update |
| Command | Recommendations | `/recommendations` | Approve, modify, reject; shows which delivery Prism would send first and the shipment an approval created |
| Districts | District Comparison | `/districts` | **One screen, no page scroll.** KPI band, five district small-multiples, and the comparison matrix, medicine-cover heatmap and footfall forecast all visible at once in one dense row. |
| Districts | District Detail | `/districts/[districtId]` | Reached by drill-down, not in the sidebar |
| Districts | Facility Profile | `/facilities/[facilityId]` | Reached by drill-down only (no directory tab): stock, beds, staff, inbound shipments, causal chain |
| Supply Chain | Dispatch | `/supply` | **One screen, no page scroll.** Live map fills the available height, with the volume/status/fleet cards and an Orders+Exceptions rail (paginated, not scrolled) alongside it. |
| Supply Chain | Shipment Tracking | `/supply/shipments/[shipmentId]` | ETA countdown, status stepper, driver card, cold-chain temperature, route on map |
| Supply Chain | Fleet | `/supply/fleet` | Vehicles with live status and cargo pallet view. May scroll, but only down to the end of the Driver cam. |
| Supply Chain | Drivers | `/supply/drivers` | Roster, live status, driver panel |
| Operations | Inventory | `/inventory` | Stock and days of cover by facility and medicine, with a facility-by-medicine heatmap |
| Operations | Footfall | `/footfall` | **One screen, no page scroll.** Seven-day fan chart, tomorrow's breakdown, district calendar, five district multiples |
| Operations | Bed Occupancy | `/beds` | **One screen, no page scroll.** Occupancy strip (paged, worst first), capacity waterfall, district bars, pressure list, redirect recommendations |
| Operations | Doctors | `/doctors` | **One screen, no page scroll.** Attendance heat calendar (paged), absence ranking, patient delay |
| Operations | Diagnostics | `/diagnostics` | **One screen, no page scroll.** Availability matrix for all five districts, nearest-alternative list |
| Insights | Analyst Workbench | `/analytics` | Cross-cutting charts and scenario views |

Facilities, Geo Intelligence, Warehouses and Load Planning are no longer sidebar tabs; their routes (`/facilities`, `/map`, `/supply/warehouses`, `/supply/planning`) redirect to the page that now carries the same information. The Facility Profile drill-down stays, since about 25 links across the app (and the voice agent's fact cards) point at it.

`/supply/shipments` (the old list page) redirects to `/supply`, which folds the shipment list into the Dispatch page's Orders panel. There is a design-system reference page at `/ds` (theme tokens and components, not in the sidebar), a light theme by default with a dark theme toggle, a command palette (`Ctrl K`), and a topbar sim clock chip (1x, 10x, 60x, 120x and reset).

A gallery captured live off the production app:

<table>
<tr>
<td width="50%"><img src="docs/v2-shots/readme/command.png" alt="Command Centre"><br/><sub>Command Centre: KPI band, district risk map, league table, facility risk matrix.</sub></td>
<td width="50%"><img src="docs/v2-shots/readme/voice.png" alt="Voice Control Room"><br/><sub>Voice Control Room: the glass orb, suggested prompts in English and Hindi.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/v2-shots/readme/supply.png" alt="Dispatch"><br/><sub>Dispatch: live truck positions, orders list, volume and status charts.</sub></td>
<td width="50%"><img src="docs/v2-shots/readme/recommendations.png" alt="Recommendations"><br/><sub>Recommendations: the decision board, funnel and district approval mix.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/v2-shots/readme/districts.png" alt="District Comparison"><br/><sub>District Comparison: one screen, five districts, comparison matrix and medicine-cover heatmap at once.</sub></td>
<td width="50%"><img src="docs/v2-shots/readme/inventory.png" alt="Inventory"><br/><sub>Inventory: stock and days of cover by facility and medicine.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/v2-shots/readme/footfall.png" alt="Footfall"><br/><sub>Footfall: one screen, fan chart, tomorrow's breakdown and district calendar.</sub></td>
<td width="50%"><img src="docs/v2-shots/readme/beds.png" alt="Bed Occupancy"><br/><sub>Bed Occupancy: one screen, occupancy strip, capacity waterfall, district bars.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/v2-shots/readme/doctors.png" alt="Doctors"><br/><sub>Doctors: one screen, attendance heat calendar, absence ranking, patient delay.</sub></td>
<td width="50%"><img src="docs/v2-shots/readme/diagnostics.png" alt="Diagnostics"><br/><sub>Diagnostics: one screen, availability matrix for all five districts.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/v2-shots/readme/fleet.png" alt="Fleet"><br/><sub>Fleet: vehicles with live status and cargo pallet view.</sub></td>
<td width="50%"><img src="docs/v2-shots/readme/analytics.png" alt="Analyst Workbench"><br/><sub>Analyst Workbench: cross-cutting charts and scenario views.</sub></td>
</tr>
</table>


## Impact model

The prototype's own numbers describe 40 facilities on simulated data. To estimate what the same approach would be worth nationally, a separate, deterministic impact model (no inputs, no network, independently rerunnable; [`backend/app/impact/model.py`](backend/app/impact/model.py), served live at `GET /api/v1/impact` and shown on the [Analyst Workbench](#every-page)) projects it across every PHC and CHC in India:

```
baseline stock-out days / year = facilities × tracer medicines × 365 × (1 − availability)
```

with 38,241 facilities (31,882 PHCs + 6,359 CHCs, MoHFW HDI 2022-23), 7 tracer medicines (the 7 acute medicines in the prototype's catalogue), and a baseline availability of 72.2% (PMC8654139), giving a baseline of **2.72 crore stock-out facility-medicine-days a year**.

| Scenario | Cut in stock-out days | Days avoided a year | Availability after |
|---|---|---|---|
| Bear | 30% | 0.81 crore | 80.5% |
| Base | 50% | **1.36 crore** | **86.1%** |
| Bull (eVIN's reported result) | 80% | 2.17 crore | 94.4% |

The bull case uses eVIN's own reported 80% reduction in vaccine stock-outs (UNDP) as a ceiling, not a prediction. Every cell of the model's availability-by-cut sensitivity grid clears 58.6 lakh days avoided a year. This is an estimate from a stated model, not a measured outcome; the derivation and sources are in [this write-up](https://github.com/harshkawatra11/ppts-case-study/blob/main/swasthyagrid-gcp/nexora/research/swasthyagrid-nexora-research.pdf).

## Data provenance and attributions

All logistics, fleet, driver and shipment history data is simulated. The dashboard labels every supply page "Simulated operational data". No number about vehicles, drivers, warehouses, shipment volumes, on-time rates or delivery history is a real statistic about Rajasthan or any real agency. Warehouse names are generic. Registration plates use real Rajasthan RTO prefixes only to look plausible. Driver names are drawn from fixed lists. Facility, stock, bed, doctor and diagnostic rows are also generated (deterministic seeds, `backend/scripts/generate_districts.py` and `generate_logistics.py`) and describe 40 illustrative facilities.

What is real:

- **Routes.** Road geometry and durations: OpenStreetMap contributors, via the public OSRM demo server, fetched once and committed.
- **Boundaries.** District boundaries: geoBoundaries (ODbL 1.0), simplified ADM2 release for India. The Jaipur Rural district is drawn with the Jaipur district boundary and the map tooltip says so.
- **Map tiles.** Esri Canvas gray tiles by default (attribution "Tiles (c) Esri"). CARTO tiles are optional via `NEXT_PUBLIC_MAP_TILES=carto`. Both include OpenStreetMap contributors' data.

## Built with

Next.js 16, React 19, TypeScript, Tailwind CSS 4, SWR, Leaflet and Three.js in the frontend. FastAPI, Pydantic, httpx, websockets and rapidfuzz in the backend. The app calls Sarvam's HTTP and WebSocket APIs directly so that audio streams both ways. The official `sarvamai` SDK is used in `scripts/hello_sarvam.py`.

| Folder | Contents |
|---|---|
| `backend/` | API, forecasts, recommendation engine, delivery simulation, register, voice agent |
| `frontend/` | The dashboard |
| `docs/` | Design notes, API contract, probe results |

Health centres can confirm deliveries in a separate app, [SwasthyaGrid-CRM](https://github.com/harshkawatra11/SwasthyaGrid-CRM). This repository works without it.

## Running it without Docker

These notes are for Git Bash or PowerShell on Windows 11. Requirements: Python 3.12 or newer, Node.js 20.9 or newer, and (for the CRM) a Firestore service account.

Two rules matter on this platform:

1. **Use `127.0.0.1`, not `localhost`.** On many Windows machines `localhost` resolves to `::1` first, and a browser WebSocket or EventSource does not fall back to IPv4. Every URL the browser dials must use `127.0.0.1`. The backend binds `0.0.0.0`.
2. **Use a production build for the dashboard.** `next dev` blocks HMR requests from the `127.0.0.1` origin, so run `npm run build` and then `next start`. `NEXT_PUBLIC_*` variables are inlined at build time: change one and you must rebuild.

### 1. Free the ports (optional)

```powershell
foreach ($p in 8080,3000,3001) { Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue |
  ForEach-Object { $id=$_.OwningProcess; Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -eq $id -or $_.ParentProcessId -eq $id } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } }
```

Bash `kill` does not reliably stop Windows processes, and a `uvicorn --reload` child can keep its socket after the parent exits, so use this snippet.

### 2. Backend (port 8080)

```bash
cd backend
python -m venv .venv
source .venv/Scripts/activate        # PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                 # then set SARVAM_API_KEY; it is optional
python -m uvicorn app.main:app --host 0.0.0.0 --port 8080
```

With no keys the backend runs entirely on the bundled seed data. OpenAPI docs are at `http://127.0.0.1:8080/docs`. Logistics state is written to `backend/.runtime/` (ignored by git); delete that folder, or call `POST /api/v1/logistics/admin/reset`, to start the scenario again.

### 3. Dashboard (port 3000)

Create `frontend/.env.local` (see the variable table below), then:

```bash
cd frontend
npm install
npm run build
npx next start -p 3000
```

Open `http://127.0.0.1:3000`. Stop any running `next dev` before `next build`, and do not delete `.next` while a dev server is running.

### 4. CRM (port 3001, separate repository)

```bash
cd ai-healthcare-crm
npm install
npm run dev            # dev script is `next dev -p 3001`
```

The CRM needs `FIREBASE_SERVICE_ACCOUNT`, `SESSION_SECRET`, `SWASTHYAGRID_API_BASE` and `SWASTHYAGRID_SERVICE_TOKEN` in its `.env.local`. The service token must equal the backend's `LOGISTICS_SERVICE_TOKEN`. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Do not paste it into chat, logs or commits.

### 5. Health checks

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080/health
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3000/command
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3001/
curl -N --max-time 3 http://127.0.0.1:8080/api/v1/logistics/stream      # should print "event: tick"
```

Start each server in its own command; chaining `sleep` and `curl` in the same command that launches a background server can hang the shell.

## Environment variables

None of the values below are real. Never commit `.env*` files. `backend/.env`, `frontend/.env.local` and the CRM's `.env.local` are gitignored.

### `backend/.env`

`backend/.env.example` lists every key with an empty value.

| Key | Default | Purpose |
|---|---|---|
| `SARVAM_API_KEY` | none | One key for speech, chat, Document AI and Prism |
| `SARVAM_CHAT_MODEL` | `sarvam-105b-conversations` | Voice answers, register parsing, briefing |
| `SARVAM_AGENT_MODEL`, `SARVAM_AGENT_REASONING_EFFORT` | `sarvam-105b`, `low` | Typed questions |
| `SARVAM_FALLBACK_MODEL` | `gemma4` | Used when a Sarvam 105B call fails |
| `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_SPEAKER` | `saaras:v4`, `bulbul:v4-flash`, `simran_enhi_customer` | Speech |
| `SARVAM_LEGACY_STT_MODEL`, `SARVAM_LEGACY_TTS_MODEL`, `SARVAM_LEGACY_SPEAKER` | `saaras:v3-realtime`, `bulbul:v3`, `simran` | Speech pair used when the first pair fails |
| `SARVAM_TTS_MODE`, `VOICE_LANGUAGE` | `ws`, `auto` | Speech transport and listening language |
| `LLM_STREAM_WITH_TOOLS` | `true` | Stream the first model call of a voice turn |
| `PRISM_ENABLED`, `PRISM_MAX_PER_CALL`, `PRISM_TIMEOUT_S` | `true`, `24`, `8` | The delivery order suggestion |
| `REGISTER_SCAN_ENABLED`, `REGISTER_SCAN_DAILY_CAP`, `REGISTER_SCAN_MAX_BYTES` | `true`, `60`, `10485760` | Register page scanning |
| `FRONTEND_ORIGINS` | `[]` | JSON list of deployed frontend origins, for CORS and the voice WebSocket origin check |
| `DATA_SOURCE` | `auto` | `auto`, `seed` or `firestore` |
| `FIREBASE_SERVICE_ACCOUNT` | none | Base64 or raw service-account JSON for Firestore |
| `FIREBASE_SERVICE_ACCOUNT_FILE` | none | Alternative: path to a service-account JSON file |
| `LOGISTICS_TIME_SCALE` | `60` | Simulated seconds per real second (`1` is real time) |
| `LOGISTICS_SCENARIO_START` | none | Fixed scenario start; otherwise today 08:30 IST at first boot |
| `LOGISTICS_AUTO_POD_MINUTES` | `240` | Auto-confirm routine and restock shipments after arrival; `0` disables |
| `LOGISTICS_BACKGROUND_TRAFFIC` | `true` | Generate routine and restock shipments |
| `LOGISTICS_TICK` | `true` | Tick loop and SSE (tests set `false`) |
| `LOGISTICS_ADMIN_ENABLED` | `true` locally | Time scale and reset endpoints |
| `LOGISTICS_SERVICE_TOKEN` | none | Shared secret for CRM proof-of-delivery calls; POD returns 503 when empty |
| `LOGISTICS_STATE_PATH` | `.runtime/logistics_state.json` | JSON state store |
| `CORS_ORIGINS` | localhost and 127.0.0.1 on ports 3000 and 3001 | Allowed origins |
| `CORS_ORIGIN_REGEX` | `http://(localhost\|127\.0\.0\.1):30\d\d` (unset in production) | Dev origins, used by CORS and the voice origin check |
| `ENVIRONMENT` | `local` | `production` disables admin endpoints and the dev origin regex |

### `frontend/.env.local`

| Key | Example | Purpose |
|---|---|---|
| `NEXT_PUBLIC_API_BASE` | `http://127.0.0.1:8080` | REST and SSE base (IPv4 on purpose). Inlined at build time. |
| `NEXT_PUBLIC_VOICE_WS_URL` | `ws://127.0.0.1:8080/ws/voice` | Voice socket. Inlined at build time. |
| `NEXT_PUBLIC_MAP_TILES` | `esri` | `esri` (default) or `carto`. Inlined at build time. |

### `ai-healthcare-crm/.env.local`

| Key | Example | Purpose |
|---|---|---|
| `FIREBASE_SERVICE_ACCOUNT` | none | Admin SDK credentials |
| `SESSION_SECRET` | none | Session JWT signing |
| `SWASTHYAGRID_API_BASE` | `http://127.0.0.1:8080` | Backend base for server-to-server calls |
| `SWASTHYAGRID_SERVICE_TOKEN` | same as backend `LOGISTICS_SERVICE_TOKEN` | Proof-of-delivery authentication |

## Deployment

- **Frontend:** [swasthyagrid.vercel.app](https://swasthyagrid.vercel.app). Vercel builds every push to `master`.
- **Backend:** Google Cloud Run, service `swasthyagrid-api` in `us-central1`, deployed by hand:

```bash
cd backend
cp deploy.env.yaml.example deploy.env.yaml   # set FRONTEND_ORIGINS
GCP_PROJECT_ID=<your project> bash scripts/deploy.sh
```

The script needs two Secret Manager secrets, `sarvam-api-key` and `logistics-service-token`. `backend/scripts/setup_secrets.sh` creates the first.

The backend scales to zero to stay in the free tier. A cold start therefore resets the simulation to 08:30 with fresh deliveries, and clears drafts and scans in progress. Page scans are capped at 60 a day (`REGISTER_SCAN_DAILY_CAP`) to protect the API credits.

[GitHub Actions](.github/workflows/ci-cd.yml) runs lint, type checks, tests and the build on every push to `master` and every pull request. It does not deploy the backend.

## Testing and evaluation

508 backend tests and 284 frontend tests pass, as of 25 December 2026. None of them calls a live API.

```bash
# from backend/
python -m ruff check .
DATA_SOURCE=seed python -m pytest -q

# from frontend/
npm run lint && npm run typecheck && npm run test && npm run build
```

These call Sarvam and use credits:

```bash
# from backend/, with SARVAM_API_KEY set
python scripts/hello_sarvam.py               # smallest possible call
python scripts/probe_sarvam.py               # one check per product
python scripts/probe_sarvam.py P8 page.jpg   # read a register photo
python -m evals.voice_eval                   # the 40 questions
python -m evals.voice_latency_probe          # needs the backend running
```

Playwright specs are in `frontend/e2e` (`npm run e2e` against a running backend and a production build).

## Known limitations

- **Reading real handwriting is unproven.** Four computer-rendered pages were read correctly. That is a small and easy sample. Every row is shown for checking before it is saved, and low-confidence rows are flagged.
- **Prism's suggestion is not clinical advice.** It has not been checked by a clinician or against real outcomes.
- **Voice was tested mostly with synthetic speech.** Accents, background noise and a phone speaker in a busy health centre still need testing.
- **English and Hindi only.** Other languages are not tested.
- **All logistics data is simulated.** Fleet, drivers, warehouses, shipment history, on-time rates and incidents are generated. Facility stock, beds, doctors and diagnostics are also generated seed data. None of it is a real statistic.
- **Firestore is not seeded with the 40 facilities.** The upsert of the 40-facility dataset into Firestore and the creation of 40 facility logins in the CRM were not applied, because both write to a live database and need explicit approval. The backend therefore runs with `DATA_SOURCE=seed`. In that mode the backend applies delivered stock itself (a stock overlay) and returns `stock_applied_by: "backend_overlay"`. The CRM only has its earlier logins (for example `phc-rural-14`, `phc-sector-12`, `chc-east` and the district admin), so a facility-specific CRM demo works today only for those facilities.
- **The CRM loop was verified against mocks and fakes.** The CRM's own tests use a fake Firestore and a mock backend. The end-to-end loop with a real Firestore, a real service token and a browser depends on the state of your Firestore data. The CRM itself is not deployed anywhere public; it only runs locally.
- **Performance under sustained load.** The tick loop's per-tick work (deriving status, position and events for every active shipment) can climb from single-digit milliseconds to several seconds as live and archived shipment counts grow over hours of continuous uptime; a value of `tick_ms p95 = 4.6s` was observed locally after a long session with 135 live and 2,786 archived shipments. The existing remediation (an active set, a throttled planner pass, bounded queues, an automatic scenario reset above 1,500 shipments) caps runaway growth but does not eliminate the slowdown entirely at high shipment counts. `GET /metrics` exposes `tick_ms` (last and p95) and the live/archived counts; `POST /api/v1/logistics/admin/reset` clears the backlog immediately. A page that fires many concurrent requests while this is happening, notably the Voice Control Room on first load, can hit its 6-second client timeout and show the offline banner even though the backend is reachable.
- **No lateral transfers on the seed data.** A district warehouse van must drive to the source facility first, so a lateral transfer never beats a direct warehouse replenishment by the required 30 minutes. The lateral path exists and is tested but does not appear in the demo data.
- **State is in one process.** Logistics state lives in memory with a JSON file behind it. Running several backend instances would give each its own world; the Cloud Run deploy is pinned to `--max-instances 1` for exactly this reason.
- **CARTO tiles** showed a watermark without a key during testing, so Esri is the default.
- **OSRM routes** are from the public demo server. All 365 routes fetched successfully, none are synthetic.

## Further reading

- [`docs/probes/2026-12-sarvam.md`](docs/probes/2026-12-sarvam.md): what each Sarvam API did, with timings and surprises.
- [`docs/v2-architecture.md`](docs/v2-architecture.md): the delivery model and the voice pipeline in detail.
- [`docs/03-api-contract.md`](docs/03-api-contract.md): the REST endpoints.
- [`docs/10-demo-script.md`](docs/10-demo-script.md): a four-minute walkthrough.
- [`docs/federation.md`](docs/federation.md): how several states could share a model without sharing facility data.

## License

Apache License, Version 2.0. See [`LICENSE`](LICENSE).
