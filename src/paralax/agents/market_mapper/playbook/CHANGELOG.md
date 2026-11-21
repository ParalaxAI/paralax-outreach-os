# Market Mapper playbook: changelog

Every change gets a version, a date, what changed, and why (with the evidence or result that triggered it). The Analyst ties outcomes to the playbook version ([S2 §9]), so a released version is never edited in place: add a new version instead.

## v1.1 · 21 Nov 2026 · listing platforms first (owner instruction)

**Added**
- Rules MM-041 to MM-046 (section H): read the industry's listing platforms before the map sweep, behind the owner's `listing_scraping` switch (off by default); merge platform rows with map rows by phone, domain or name and place; keep platform pages as `listing` sources and their facts as size signals; read listing pages for contacts when the card shows none; new platforms only through Gate 4. Sources S27 to S30.
- `defaults.yaml`: `listings` limits, `listing_platforms` for used-car dealers (DubiCars, dubizzle), hotels (booking.com, Agoda) and interior designers (Houzz, Yellow Pages UAE); `hotels` and `interior_designers` in `places.type_map` and `dedupe.generic_tokens`; listing platforms added to `dedupe.platform_domains`.
- The industries prompt asks the model for each industry's listing platforms (used only as a Gate 4 proposal, MM-046).

**Why:** the owner's next campaigns are hotels (a guest chatbot) and interior designers, and platforms list many companies in one place, which is cheaper than finding them one by one.

**Open points for a human decision**
1. **Terms of use.** booking.com and Agoda (and most directories) forbid automated collection ([S30]). The switch makes this an explicit owner choice per campaign; it is not a legal opinion.
2. **Hotels seen only on booking.com or Agoda have no phone or website there**, so they are rejected as `platform_only` unless the map sweep finds the same hotel (MM-043, MM-045). A web search for the hotel's own site would close this gap.

## v1.0 · 8 Nov 2026 · first cited version (research sprint)

**Added**
- Rules MM-001 to MM-040 (40 rules), sources S1 to S26, `defaults.yaml`, 10 good and 10 bad examples, and 20 test cases with a rubric (20 hard checks, 6 judge criteria) and a pass rule.
- The coverage method is a two-source capture–recapture estimate (MM-033 to MM-036), with Wilson intervals and Chapman/Chao size estimates.
- A Places API plan that works around the 60-result cap (tiling, MM-013 and MM-014) and the field-mask/SKU billing (MM-017 and MM-018).

**Conflicts and open points for a human decision** (flagged per PROJECT_CONTEXT: "if the two ever disagree … follow the SOP and flag the conflict")
1. **Scraping Google Maps (SOP tool "Google Maps exported with Scrap.io") vs Google's Places policies.** The policies forbid scraping or exporting Google Maps content, and copying business names, addresses or reviews. Only place IDs may be stored indefinitely ([S8]). MM-019 therefore uses the official API only, and confirms each row's contacts from the company's own website. Scrap.io stays a candidate *only* through a Gate 4 proposal with a ToS check (MM-038). **Needs a legal/ToS decision** before long-term storage of Places-derived fields is allowed.
2. **The SOP's example goal "10 meetings in 30 days" is a duration, not a date.** The existing validator (`brief_validation.py`) requires an ISO date. MM-003 keeps the validator strict and asks the brief form to convert durations at submission. This is not a code change here; it is flagged to whoever owns the brief form.
3. **"Duplicates merged by phone and website" (SOP) needs a second signal for shared phones.** Shared switchboards and business-centre numbers would otherwise merge distinct companies. MM-023 merges on a shared own-domain directly, but on a shared phone only with a second signal, and sends the rest to review. This keeps the SOP's intent (no duplicates) and uses the SOP's own Buyer Mapper rule ("generic names need a second signal").
4. **Coverage is optimistic when the second source depends on the first** ([S13 §6]). The SOP KPI does not say how the second source is chosen. MM-034 locks "independently built second source".
5. **A 90% coverage target versus small samples.** With 40 sampled companies, a measured 90% has a 95% Wilson interval of about 77% to 96%. Pass/fail is reported on the point estimate *and* the interval, with `recommended_sample: 139` for ±5%.

**Not verified (kept as labelled defaults):** the tiling method (no Google doc), Arabic `languageCode` behaviour, Arabic legal-suffix list, the number of free zones, NER public access. See SOURCES "Not found or not verified".

**Next review trigger** (results, not a calendar, [S2 #12]): the first coverage measurement on a real campaign, or the first wrong-merge or missed-duplicate report from Agent 2's handover check.
