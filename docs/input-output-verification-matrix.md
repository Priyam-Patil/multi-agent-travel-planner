# TripMind AI input-to-output verification matrix

This matrix traces the inputs and controls currently rendered by the planner and trip results. “Code path traced” is not a claim that a live provider or browser scenario passed. Automated and browser evidence is recorded separately.

| Input or control | Frontend field/action | API/backend path | Expected result effect | Current evidence and gap |
| --- | --- | --- | --- | --- |
| Leaving from | `origin`; `LocationInput` | `TripRequest.origin` → location resolution → coordinates/distance → Gemini context and map | Validated origin, route distance/context, trip prompt, overview map | Case/whitespace normalization and provider suggestion unit coverage; live Photon/browser check pending |
| Going to | `destination`; `LocationInput` | `TripRequest.destination` → location resolution → attractions, stays, forecast, prompt, map | Destination-specific sourced places, destination/date forecast when available, itinerary context | Provider and location regression tests; live Photon/browser check pending |
| Departure date | `start` | `start_date` → request schema → forecast range, dated itinerary scaffold, Gemini dates and day validation | First day/date and forecast window | Date validation and itinerary date tests pass |
| Return date | `end` | `end_date` → schema duration validation → nights, forecast range, day count, itinerary dates | Last day, trip length, night count and forecast window | Date and day-count tests pass |
| Traveller count | Controlled integer stepper, min 1/max 20 | Strict integer `travelers` → trip context, room quantity, prompt and packing | Group-aware prompt/context and room quantity `ceil(travellers / 2)` | Schema and context tests pass; browser control visible, full workflow browser check pending |
| Total budget | `budget` | Positive bounded `TripRequest.budget` → prompt and budget known subtotal, remaining and shortfall | Budget framing and transparent budget status | Budget regression/API tests pass; quote editor browser flow pending |
| Currency | `currency` select | Currency literal → FX reference and currency-labelled costs/results | Output currency and displayed estimates | API/workflow currency tests pass; current user-entered quotes are treated as totals already in selected currency |
| Getting around | `transportation` select | Literal → prompt, transport context/description and packing guidance | Preferred transport mode in itinerary and transport section | Request/prompt path traced; no live Gemini controlled comparison run |
| Stay style | `accommodation` select | Literal → prompt, accommodation context/description and packing guidance | Stay preference in itinerary and accommodation section | Request/prompt path traced; no live Gemini controlled comparison run |
| Travel pace | `pace` select | Literal → request JSON in Gemini prompt | Activity density and schedule style | Prompt path traced; controlled live output comparison pending |
| Trip style | `style` select / apply style | Literal → prompt and style-specific contingency; apply style replans | Itinerary tone and reserve percentage | Budget style arithmetic tests pass; browser apply-style flow pending |
| Selected interests | `interests` checkboxes | `interests` list → Gemini prompt and packing advice | Activity selection and relevant packing tips | Packing and request tests pass; controlled live output comparison pending |
| Expense quotes | Five category inputs | `expense_quotes` → quote schema → deterministic budget calculation | Known subtotal, partial reserve, complete estimate, remaining or shortfall | Backend regression tests pass; browser add/edit/blank/remove/clear workflow pending |
| Inapplicable expense category | API request field `inapplicable_expenses` (not currently a visible form control) | Strict category validation → explicit `inapplicable` cost provenance | Does not block completeness and remains distinct from a quoted zero | Backend regression test passes; no UI control currently exposes this field |
| Recalculate budget | Results form | `/api/trips/recalculate-budget` → locations, FX, transport/stay context and budget; no Gemini call | Recomputed budget summary while preserving itinerary/map | API test verifies no itinerary generation; browser workflow pending |
| Compare styles | Results button | `/api/trips/compare-styles` → deterministic style-specific budget calculations | Three transparent budget options | API test passes; browser comparison pending |
| Apply style | Option button | `/api/trips/plan` with preserved request and changed `style` | Replanned itinerary and budget | Code path traced; live Gemini output/browser verification pending |
| Regenerate day | Day instruction field and button | `/api/trips/replan-day` with current request, itinerary, attractions and target day | Replaces the requested day and refreshes dependent advice/weather | Endpoint tests exist; live Gemini/browser verification pending |
| Map day filter | Trip overview / day buttons | Local selection → itinerary attraction links → `/api/providers/route` | Map markers and route legs for selected day | Map ordering tests pass; browser map controls pending |
| Navigation and logo | Header anchors and brand link | Local page/section navigation | Homepage or section navigation | Frontend render test verifies home link and footer; responsive browser checks pending |

## Known limits

- The browser session used for the last live check could not reach the API process launched from this workspace. It showed responses from a separate stale API instance, so those results cannot verify the current Photon integration or quote recalculation.
- Public-provider integrations and Gemini personalization need a small controlled integration run after browser/API connectivity is restored. No such Gemini run was made during this milestone.
- User quote amounts are trip totals in the selected currency; the app does not multiply them by traveller, room, or night counts. Calculated room and night quantities are context only because verified market prices are unavailable.
- Dietary and accessibility fields are intentionally not visible in the current form. The backend schema and prompt retain compatible optional fields for API clients, but the web form sends empty values.
- “Apply style” currently replans through Gemini; budget recalculation and comparison are deterministic and do not.
