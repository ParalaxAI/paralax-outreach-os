# Market Mapper (Agent 1): sources

Every rule in `PLAYBOOK.md` cites one or more of these by id (`[S4]`, `[S13 §3.1]`).
All web sources were accessed on **8 Nov 2026**. Quotes are kept under 15 words; everything else is paraphrased.

**What the verification status means**
- **Verified (primary, read):** we read the primary page or paper itself and checked the numbers used here.
- **Verified (primary, partial):** we read part of the primary source (an abstract, a summary or one section). Only what was read is used.
- **Secondary:** the claim comes from a credible secondary source and has not been checked against the primary one. It is used only as context, never for a locked number.
- **Unverified:** we could not confirm it. It is used only as a default, and the default is labelled as such.

---

## Internal (source of truth for what the agent does)

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026).** `docs/SOP-V3-snapshot.txt`. Sections used: Direction brief (acceptance rule for Agent 1), 1 Market Mapper (job, hands over, acceptance rule for Agent 2, KPI 90% coverage, standards, tools, the used-car dealer example), 3 Buyer Mapper ("generic company names need a second signal"; "research is read-only and at human pace"), 7 Contact Finder ("test two tools on the same 20 names before buying credits"), and the worked example (115 dealers from Dubizzle, DubiCars and Google Maps; adjacent industries car rental and real estate). *Status: verified (primary, read).*

**[S2] Project context.** `docs/PROJECT_CONTEXT.md`. Used: §2 decisions #9 (defaults, not scripts), #12 (timing triggered by results, not a calendar), #13 and #14 (paid capacity goes through a proposal); §3 guardrail 8 (research is read-only and human-paced, public information only); §3a (non-default decisions become decision proposals, Gate 4); §4 (brief fields); §9 (training method); §10 (DubiCars lesson: never delete history). *Status: verified (primary, read).*

**[S3] Week-1 design spec.** `docs/specs/2026-11-08-week1-design.md`. Used: §5 (WhatsApp first touch only to publicly listed business numbers), §6 (agent contract; `defaults.yaml`; departures become a Decision and a Gate 4 approval; Market Mapper uses Google Places on day 2). Also the existing code `src/paralax/agents/market_mapper/brief_validation.py` (minimum of 6 words, a pain-word check, a numeric goal, a metric and a future ISO date) and `src/paralax/domain/normalize.py` (E.164 phones, domain normalisation). *Status: verified (primary, read).*

## Google Maps Platform (official documentation)

**[S4] Google. "Text Search (New)", Places API documentation.** https://developers.google.com/maps/documentation/places/web-service/text-search
What we used:
- `pageSize` is 1–20, with a default of 20.
- At most **60 results across all pages**. The page says this limit is "subject to change".
- `nextPageToken` goes back as `pageToken`, and every other parameter must match the first request.
- `locationBias` takes a circle (radius 0–50,000 m) or a rectangle. `locationRestriction` takes **a rectangle only**, for categorical queries only.
- Only one of bias or restriction is allowed. Without either, results are biased by IP.
- `includedType` takes one Table A type. `strictTypeFiltering` defaults to false.
- `languageCode` defaults to `en`. `regionCode` is a two-letter CLDR code with no default.
- The field mask is required, and `*` is discouraged in production.
- `rankPreference` is RELEVANCE or DISTANCE, for categorical queries.

*Status: verified (primary, read).*

**[S5] Google. "Nearby Search (New)".** https://developers.google.com/maps/documentation/places/web-service/nearby-search
What we used:
- `maxResultCount` is 1–20, with a default of 20.
- **No pagination** is documented.
- Only a circle restriction is allowed, with a radius of 0–50,000 m.
- Up to 50 types per include or exclude list.
- `rankPreference` is POPULARITY (the default) or DISTANCE.
- The field mask is required.

*Status: verified (primary, read).*

**[S6] Google. "Place Data Fields (New)".** https://developers.google.com/maps/documentation/places/web-service/data-fields
SKU per field, for Text Search and Nearby Search:

| SKU | Fields |
|---|---|
| IDs Only | `id`, `nextPageToken` (Text Search) |
| Pro | `displayName`, `formattedAddress`, `location`, `types`, `primaryType`, `businessStatus`, `googleMapsUri` |
| Enterprise | `nationalPhoneNumber`, `internationalPhoneNumber`, `websiteUri`, `rating`, `userRatingCount`, `regularOpeningHours` |
| Enterprise + Atmosphere | `reviews` |

*Status: verified (primary, read).*

**[S7] Google. "Google Maps Platform pricing" (core services pricing list).** https://developers.google.com/maps/billing-and-pricing/pricing
Free monthly cap, then the price per 1,000 calls in the first paid tier (up to 100,000):

| SKU | Free per month | Price per 1,000 |
|---|---|---|
| Text Search Essentials (IDs Only) | unlimited | none listed |
| Text Search Pro | 5,000 | US$32.00 |
| Text Search Enterprise | 1,000 | US$35.00 |
| Text Search Enterprise + Atmosphere | 1,000 | US$40.00 |
| Nearby Search Pro | 5,000 | US$32.00 |
| Nearby Search Enterprise | 1,000 | US$35.00 |
| Place Details Essentials | 10,000 | US$5.00 |
| Place Details Pro | 5,000 | US$17.00 |
| Place Details Enterprise | 1,000 | US$20.00 |

The page does not state an effective date. *Status: verified (primary, read). Prices change, so re-check before each paid run (MM-018).*

**[S8] Google. "Places API policies".** https://developers.google.com/maps/documentation/places/web-service/policies
What we used:
- Cache or store content only as the Service Specific Terms permit. Do not copy and save business names, addresses or user reviews.
- **Place IDs are exempt and may be stored indefinitely.**
- Latitude and longitude may be cached for up to 30 consecutive calendar days.
- Do not export, extract or scrape Google Maps Content for use outside the Services.
- Attribution rules apply when content is shown.

*Status: verified (primary, read). The Service Specific Terms page itself came back truncated when fetched, so its exact clause numbers are unverified.*

**[S9] Google. "Place IDs".** https://developers.google.com/maps/documentation/places/web-service/place-id
What we used:
- Place IDs may change. A business that closes or moves can make its ID obsolete.
- Refresh IDs older than **12 months**.
- NOT_FOUND means the ID is obsolete: re-run the original search.
- An IDs-only Place Details call refreshes an ID. The page calls it "at no charge" but also names an IDs-only SKU. Treat the cost as unconfirmed.

*Status: verified (primary, read).*

**[S10] Google. "Place Types (New)", Table A.** https://developers.google.com/maps/documentation/places/web-service/place-types
These are Table A types: `car_dealer`, `car_rental`, `real_estate_agency`, `dental_clinic`, `doctor`, `medical_clinic`, `medical_center`, `hospital`, `skin_care_clinic`, `accounting`, `jewelry_store`, `beauty_salon`. There is **no `used_car_dealer` type**. Table B types are for responses only, except in Autocomplete. *Status: verified (primary, read).*

**[S11] Google. "Place Details (New)".** https://developers.google.com/maps/documentation/places/web-service/place-details
What we used:
- `reviews` returns **up to five** reviews and is billed at Enterprise + Atmosphere.
- `languageCode` defaults to `en`. When the preferred language is unavailable, the API falls back to the closest match.

*Status: verified (primary, read).*

**[S12] Google. "Places API usage and billing".** https://developers.google.com/maps/documentation/places/web-service/usage-and-billing
What we used: SKUs per endpoint (Nearby Search has no IDs-only SKU), and a request is billed at the **highest SKU its field mask triggers**. *Status: verified (primary, read).*

## Market sizing and defining the market

**[S13] Brittain, S. & Böhning, D. (2009). "Estimators in capture–recapture studies with two sources." *AStA Advances in Statistical Analysis* 93: 23–47. DOI 10.1007/s10182-008-0085-y.** PDF: http://www.personal.soton.ac.uk/dab1f10/Brittain_Boehning.pdf
What we used:
- §2: the assumptions. Sources are independent, the population is closed, individuals are independent of each other, and matching is perfect.
- §3.1: Lincoln–Petersen, N̂ = n1·n2/m. It cannot be computed when m = 0. Chapman, N̂ = (n1+1)(n2+1)/(m+1) − 1.
- §3.2: the Chao lower bound, N̂ = n + f1²/(4·f2), which relaxes independence.
- §5.2: Seber's variance for Chapman, (n1+1)(n2+1)(n1−m)(n2−m)/((m+1)²(m+2)).
- §6: under **positive dependence, Lincoln–Petersen and Chapman underestimate N**.
- Results: Chao's estimator is less biased unless the sources are independent.

*Status: verified (primary, read; text extracted from the PDF).*

**[S14] Ardilly, P. & Koumarianos, H. (2025). "Les estimations par capture-recapture ou par système multiple : quelques éléments théoriques." Insee, Documents de travail M2025/01, 13 Jan 2025.** https://www.insee.fr/fr/statistiques/8328888
What we used: the binding assumptions. The overlap between sources must be known (matching), there is no over-coverage, sources are independent, individuals are independent, and capture probability depends on the source, not the individual. *Status: verified (primary, partial: the landing page and its summary).*

**[S15] Sun et al. (arXiv 2008.00127), "Dependence-robust confidence intervals for capture–recapture surveys", and an *American Journal of Epidemiology* (2024, 193(4):673) paper on a TMLE estimator for HIV surveillance (DOI 10.1093/aje/kwad231).** What we used: positive dependence between lists leads to underestimating N, and negative dependence to overestimating it. *Status: secondary (seen in search-result abstracts only). This corroborates [S13]; nothing rests on it alone.*

**[S16] Brown, L. D., Cai, T. T. & DasGupta, A. (2001). "Interval Estimation for a Binomial Proportion." *Statistical Science* 16(2): 101–133. DOI 10.1214/ss/1009213286.** What we used: the Wald interval behaves erratically, so use the **Wilson** or Jeffreys interval for small n (Agresti–Coull for larger n). *Status: verified (primary, partial: abstract and recommendation via the publisher record and an indexed summary). The Wilson numbers in this playbook were computed by us (see `defaults.yaml`).*

**[S17] Stripe. "TAM, SAM, and SOM: How to size your market" (last updated 28 Oct 2026).** https://stripe.com/resources/more/tam-sam-and-som
What we used: TAM, SAM and SOM definitions. **Bottom-up sizing** multiplies the number of target customers by the revenue per customer (price or ACV), and every input can be checked. Top-down starts from a published market figure, whose category is often broader than the product. *Status: verified (primary, read). This is an industry source, not academic.*

**[S18] Levitt, T. (1960). "Marketing Myopia." *Harvard Business Review* 38(4).** What we used: define the business by the customer need, not the product. The railroads thought they were in the railroad business, not transportation. *Status: secondary (summaries via search). It is used only for the "start from the problem" principle, which is also an SOP standard [S1].*

**[S19] Bonoma, T. V. & Shapiro, B. P. (1983/1984). "Industrial market segmentation: a nested approach" (MSI working paper 1983; *HBR* 1984 "How to segment industrial markets").** https://www.msi.org/working-papers/industrial-market-segmentation-a-nested-approach/
What we used: segment from the outer layer inward, starting with demographics (industry, size, location), then operating variables, purchasing approach, situational factors and buyer traits. The model is not meant to be applied mechanically. *Status: secondary (working-paper listing and summaries).*

## Entity resolution and deduplication

**[S20] Elmagarmid, A. K., Ipeirotis, P. G. & Verykios, V. S. (2007). "Duplicate Record Detection: A Survey." *IEEE Transactions on Knowledge and Data Engineering* 19(1): 1–16.** Author PDF (draft, Aug 2006): http://www.cs.purdue.edu/homes/ake/pub/survey2.pdf
What we used:
- **Standardise before matching** (addresses, names, formats).
- Jaro and Jaro–Winkler suit short name strings. Winkler's change gives more weight to a shared prefix.
- Token tf-idf cosine (WHIRL) handles reordered words and gives low weight to frequent tokens. Its example: "Inc." matters less than a rare token.
- Token metrics miss spelling errors.
- **No single metric is best for all data sets.**
- **Blocking** compares only records within the same block.

*Status: verified (primary, read: the author's draft text).*

**[S21] UK Ministry of Justice, Splink documentation. "The Fellegi–Sunter model" and "What are blocking rules?"**
- https://moj-analytical-services.github.io/splink/topic_guides/theory/fellegi_sunter.html
- https://moj-analytical-services.github.io/splink/topic_guides/blocking/blocking_rules.html

What we used:
- The m probability is the chance of agreement among true matches; the u probability is the chance of agreement by coincidence.
- **Common values have high u**, so they carry little weight.
- Match weight = log2(m/u), and the weights add up across fields.
- Probability = 2^M/(1+2^M).
- Pairwise comparisons grow as n(n−1)/2.
- Prefer **several strict blocking rules** over a few loose ones.

*Status: verified (primary, read).* The original paper is Fellegi, I. P. & Sunter, A. B. (1969), "A Theory for Record Linkage", *JASA* 64(328): 1183–1210 (cited via [S20] and [S21]; not read).

## UAE

**[S22] UAE Ministry of Foreign Affairs. "The Emirates".** https://www.mofa.gov.ae/en/The-UAE/The-Emirates
What we used: there are seven emirates: Abu Dhabi, Dubai, Sharjah, Ajman, Umm Al Quwain, Ras Al Khaimah and Fujairah. *Status: verified (primary, read).*

**[S23] UAE Government portal (u.ae). "National Economic Register" (page last updated 27 Oct 2026).** https://u.ae/en/information-and-services/business/important-digital-services/national-economic-register (service: https://www.growth.gov.ae/G2C/)
What we used: a federal platform to look up economic licences, economic activities and trade-name availability. The page does **not** say whether search is free or public, whether it needs UAE PASS, or whether it covers free zones. *Status: verified (primary, read). Coverage and access are unverified.* Secondary press (Khaleej Times and Arabian Business, Oct 2024) describe it as holding active, expired and cancelled licences, with about 1.5M licences at launch. That figure is unverified.

**[S24] Khaleej Times (Anwer, L., 30 Sep 2024, updated 12 Nov 2024). "UAE: How to register trade name for businesses; fees, guidelines explained."** https://khaleejtimes.com/life-and-living/uae-how-to-register-trade-name-for-businesses-fees-guidelines-explained
What we used:
- Abu Dhabi: the trade name must be written in Arabic and English and may not be translated.
- Dubai: names should be written literally, not translated.
- Sharjah charges separately for translated and foreign trade names.

The practical effect for matching is that the **English name is usually a transliteration of the Arabic one**, so spellings vary (Al Saqr / Al Saqer). *Status: verified (press source, read). Regulators' own pages were not read.*

**[S25] Free zones and entity suffixes.** Wikipedia, "List of free-trade zones in the United Arab Emirates" (46 to 47 zones); Gulf News (c. 2021; "over 44"); consultant guides on FZE, FZCO and FZ-LLC (for example https://www.uniwide.com/fze-fz-llc-or-fzco-in-the-uae/). What we used: there are **more than 40 free zones**, each with its own registry. Free-zone entities carry suffixes such as FZE, FZCO, FZC and FZ-LLC, and mainland entities carry LLC / L.L.C. *Status: secondary. The exact count is unverified (no official count found), so it is used only to justify "free-zone companies may be missing from emirate registers".*

## Pacing and data access

**[S26] Google Maps Platform policies on scraping ([S8]) and the SOP's read-only research standard ([S1] §3, [S2] guardrail 8).** These are restated together because they combine into MM-039 and MM-040.

## Listing platforms (added 21 Nov 2026, v1.1)

**[S27] TinyFish Agent API reference, "Run browser automation synchronously".** https://docs.tinyfish.ai/api-reference/automation/run-browser-automation-synchronously (and https://docs.tinyfish.ai/agent-api/reference). What we used: `POST https://agent.tinyfish.ai/v1/automation/run`, `X-API-Key` header, body `url` + `goal` (+ `browser_profile`, `agent_config.max_steps`, `proxy_config`), response `status` COMPLETED/FAILED, `result`, `error.category`; the sync call stops after 10 minutes. Pricing page (https://tinyfish.ai/pricing, as captured 12 Nov 2026): pay as you go, about US$0.016 per agent step. *Status: verified (primary docs, read 21 Nov 2026); the price is plan-dependent.*

**[S28] DubiCars dealer directory and robots.txt.** https://www.dubicars.com/dealers/{emirate}?page=N and https://www.dubicars.com/robots.txt (read 21 Nov 2026). What we used: robots.txt disallows /search, /api, /ajax and some query strings, not /dealers or `?page=`; each card shows the dealer's name, emirate, cars listed and map position; the dealer page has a schema.org `AutoDealer` JSON-LD block with telephone, `sameAs` (own website), address and price range. *Status: verified (primary, read). The site's terms of use were not reviewed; see MM-042.*

**[S29] Apify actors for hotel platforms.** booking.com: `voyager/booking-scraper` (https://apify.com/voyager/booking-scraper; input `search`, `maxItems`; output `name`, `url`, `stars`, `rating`, `reviews`, `address`, `location`; "from US$2.00 / 1,000 results", some pages show US$5.00). Agoda: `memo23/agoda-scraper` (https://apify.com/memo23/agoda-scraper; input `location`, `maxItems`; output `star-rating`, `review-score`, `review-count`, `city`, `latitude`/`longitude`, `url`; "from US$1.00 / 1,000 results"). Run-sync endpoint as [reviews_apify]. Neither shows a hotel's phone or own website. *Status: verified (actor pages, read 21 Nov 2026); third-party actors can change, so re-check before a large run.*

**[S30] Platform terms of use.** booking.com and Agoda terms prohibit automated access and data extraction from their sites without permission; most directories have similar clauses. *Status: secondary (general knowledge of these terms; the current texts were not re-read on 21 Nov 2026). This is why reading platforms is an owner-accepted risk behind a per-campaign switch (MM-042), off by default.*

---

### Not found or not verified (do not cite as fact)
- **Google does not document a tiling method.** The tiling rules (MM-014) are our own inference from the documented 60-result cap and the rectangle-only `locationRestriction` [S4]. Third-party write-ups (an Apify actor schema, the mapsleads blog) describe the same workaround, but they are not used as evidence.
- **How `languageCode=ar` affects `displayName`** is not documented beyond "preferred language, closest-match fallback" [S11]. The bilingual query rule (MM-016) is a default to be measured (ab_test).
- **The Arabic legal suffixes ذ.م.م, ش.ذ.م.م, م.م.ح and ش.م.ح** come from common usage, not an official list. They live in `defaults.yaml` as normalisation stop-tokens only.
- **The exact number of UAE free zones** (40+, with sources saying 44 to 47).
- **Whether NER search is public and free.**
