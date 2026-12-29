# The reference library and the analytical basis

The Economist Hub does not improvise its economics. Every dimension it scores,
and every pillar of the USD regime, is judged against a framework distilled from
two reference textbooks that live in the repository. This document describes
what those textbooks are, how they are indexed, how the frameworks were derived
from them, and how the terminal applies them.

> **Copyright discipline.** The library holds the books as the cited source, the
> index holds *structure only* — part, chapter and section titles with page
> numbers — and the catalogue paraphrases the methods rather than reproducing
> passages. No passage of either textbook is quoted anywhere in this repository.

---

## 1. The textbooks

| | |
|---|---|
| **Title** | *Introduction to Modern Economic Growth* |
| **Author** | Daron Acemoglu |
| **Edition** | First edition |
| **Publisher** | Princeton University Press, 2009 |
| **ISBN** | 978-0-691-13292-1 |
| **File** | `reference/textbooks/Acemoglu - Introduction to Modern Economic Growth (2009).pdf` |

| | |
|---|---|
| **Title** | *Economics: Principles, Problems, and Policies* |
| **Authors** | Campbell R. McConnell, Stanley L. Brue, Sean M. Flynn |
| **Edition** | Twenty-First Edition |
| **Publisher** | McGraw-Hill Education, 2018 |
| **ISBN** | 978-1-259-72322-3 |
| **File** | `reference/textbooks/McConnell Brue Flynn - Economics 21st Edition.pdf` |

The two books do different jobs. **McConnell** is the operative textbook for the
short and medium run — the AD-AS model, the monetary transmission mechanism,
fiscal policy, the financial system — and therefore governs most of the
day-to-day readings. **Acemoglu** governs the long run: growth accounting, the
Solow model, institutions and the mechanics of sustained growth, which is what
the terminal needs when it reasons about the past two centuries and about what
constrains future living standards.

---

## 2. The reference index

`reference/index/*.json` is a machine-readable table of contents for each book:
parts, chapters, sections and McConnell's boxed features (*Consider This*,
*Last Word*), each with the page it opens on.

| Book | Parts | Chapters | Sections | Features | Offset |
|---|---:|---:|---:|---:|---:|
| `acemoglu-imeg-2009` | 9 | 23 | 221 | 0 | +18 |
| `mcconnell-econ-21e` | 11 | 42 | 244 | 114 | +36 |

**The offset** is the difference between the book's printed page and the page
number of the PDF. It is measured, not assumed: the builder reads the folio of
every page and takes the modal difference, so a citation can be resolved to
either system — `p. 647 (PDF 683)` opens the book at the right place in either
the printed edition or the file on disk.

The index is built from the PDFs' **own text coordinates**, not from the
flattened text layer. Both books set their contents in columns with an indent
hierarchy, and the indent is what distinguishes a sub-heading from a heading
whose title wrapped onto the next line — a distinction the flattened text
cannot make. McConnell's contents run in two columns per page and interleave
when flattened; the builder assigns each chunk to a column from its position
before cutting the lines out. McConnell's part grouping is taken from the
authoritative **BRIEF CONTENTS** page rather than inferred.

### Rebuilding and checking the index

```powershell
& 'D:\Economists Hub\.venv\Scripts\python.exe' 'D:\Economists Hub\scripts\build_reference_index.py'
& 'D:\Economists Hub\.venv\Scripts\python.exe' 'D:\Economists Hub\scripts\verify_index_pages.py'
```

`build_reference_index.py` needs `pypdf` (a build-time dependency only — the
terminal never parses a PDF at run time). `verify_index_pages.py` opens the
PDFs at the anchor chapters' computed pages and confirms that the chapter
opening is really there:

```
OK   acemoglu-imeg-2009 ch  3 -> pdf  95 (printed 77): 'Solow Model and the Data' found
OK   mcconnell-econ-21e ch 36 -> pdf 753 (printed 717): 'Interest Rates and Monetary Policy' found
...
PASS
```

The extracted full text of both books is cached to
`data/cache/textbook_text/` (git-ignored) so that searching them is cheap.

---

## 3. The framework catalogue

`reference/frameworks/frameworks.json` is the distilled tool set: **29
frameworks**, each with the question it asks, the mechanism behind it, the rules
it applies, the series it needs, its reading across the three horizons, and the
pages it comes from.

```json
{
  "id": "ad_as",
  "name": "Aggregate demand and aggregate supply",
  "dimension": "growth",
  "scope": ["dimension", "composite", "cycle", "outlook"],
  "question": "Where is the economy relative to potential output, and is aggregate demand or aggregate supply the binding constraint?",
  "mechanism": "Aggregate demand is set by the spending decisions of households, firms, government and foreign buyers ...",
  "rules": [{ "id": "ad_as.demand_side", "statement": "A reading of output that is above trend with prices firm is demand-led ..." }],
  "indicators": ["GDPC1", "PCEC96", "GCEC1", "NETEXC", "INDPRO", "CPIAUCSL", "PCEPILFE", "UNRATE"],
  "horizons": { "past": "...", "present": "...", "future": "..." },
  "citations": [{ "book": "mcconnell-econ-21e", "chapter": 32, "section": "Equilibrium in the AD-AS Model", "printed_page": 647 }]
}
```

Every dimension of the condition engine has three or four frameworks, and each
dimension *leads* with the framework that fits the series it actually stores:

| Dimension | Primary framework | Also available |
|---|---|---|
| Growth | `ad_as` — Aggregate demand and aggregate supply | `aggregate_expenditures`, `growth_accounting`, `potential_output` |
| Labor | `labor_market_equilibrium` — Labour market equilibrium and the natural rate of unemployment | `phillips_curve`, `demographic_supply` |
| Inflation | `demand_pull_supply_push` — Demand-pull and cost-push inflation | `money_and_prices`, `inflation_measurement` |
| Consumer | `consumption_function` — The income-consumption and income-saving relationships | `marginal_utility`, `behavioral_bias` |
| Business | `production_costs` — Production, costs and capacity | `investment_demand`, `supply_determinants` |
| Monetary | `money_market` — The demand for money and the equilibrium interest rate | `monetary_transmission`, `financial_pricing` |
| Fiscal & trade | `fiscal_policy` — Fiscal policy, deficits and public debt | `open_economy`, `public_finance` |
| Stability | `financial_instability` — Banking, leverage and financial instability | `business_cycle`, `externalities_institutions` |

Four further frameworks cut across the dimensions: **classifying the cycle**,
**shocks, expectations and the surprise engine**, **the dollar: fundamentals
and the external balance**, and **structural change and the mechanics of
long-run growth**.

---

## 4. The discipline: observe, compare, conclude

The discipline is recorded in the catalogue itself and enforced mechanically in
`analytics/frameworks.py`, not merely described in prose.

| Step | What it requires | How it is enforced |
|---|---|---|
| **Observe** | The series, the value, the observation date and the vintage are stated before any assessment. | `ground()` returns `assessable=False` and a "cannot be assessed" verdict when there are no observations. `_refine_conditions()` skips any dimension with no signals, so an unobserved dimension is never given a condition label. |
| **Compare** | Each observation is placed against the reference point the framework names — the policy target, a reference rate of expansion, a previous turning point, or the series' own trailing history — and the reference used is stated. | Each observation carries the `detail` that records the comparison, and the executive text reproduces it. |
| **Conclude** | Only then is the reading classified, and the classification is labelled as this platform's own analytical framework. | Every classification is preceded by an explicit "Observed first: …" line and followed by "Judged against *<framework>* (<citation>), which asks: <question>". |

The assessment page therefore never shows a number without the data behind it.
A dimension with no stored observations is reported as *could not be assessed*,
and the missing series are named.

Where a framework asks for series that *this dimension* does not observe, the
reading says so: *"Series this framework asks for that this reading does not
observe: … The judgement therefore rests on the evidence observed for this
dimension."* A framework such as AD-AS spans output, prices and employment, so
a growth reading judged through it observes only the output side.

The **Data Health** view compares each framework's required series with the
series the terminal holds. A framework marked *partial* names the series that
are not stored. Non-farm payrolls (`PAYEMS`) were one such gap — the labour
frameworks asked for them and the terminal did not hold them — and they are now
tracked, read in both labour dimensions and stored, so every framework in the
catalogue reads as *complete*.

---

## 5. Where the frameworks appear in the terminal

| Page | What the framework note shows |
|---|---|
| Economic Condition | `composite` and `cycle` frameworks — the frameworks that govern the score, the condition labels and the cycle classification. |
| USD Regime & Cross-Asset | The `usd` frameworks — the dollar's fundamentals, its external balance and the interest-parity link. |
| Release Calendar | The `surprise` framework — how a release is judged against expectations. |
| Historical Research | The `composite` and `cycle` frameworks, because the historical charts are read against the same reference points. |
| Data Health | **Framework coverage** — for each framework, the series it requires against the series the terminal holds. A framework marked *partial* or *uncovered* names the readings it cannot support. |
| Reference Library | The whole catalogue: the discipline, the two textbooks, and every framework with its rules, citations and horizons. |

The condition engine attaches the framework and the observed evidence to every
dimension (`DimensionScore.framework`, `DimensionScore.evidence`), and the USD
regime does the same for each of its four pillars (`Pillar.framework`,
`Pillar.evidence`). The **ANALYTICAL BASIS** section of the executive
assessment collects the whole theoretical basis in one place.

---

## 6. Testing

`tests/test_frameworks.py` is the guard on the tool set. It fails if:

- a textbook is missing from `reference/textbooks/`;
- a chapter is missing from the index, or has no page that can be opened;
- the PDF page is not the printed page plus the book's own offset;
- a dimension has no framework, or a framework has no rules, indicators,
  horizons or citations;
- a citation names a chapter, section or feature that is not in the index;
- a citation's page disagrees with the page the index puts it on;
- a citation renders without an openable PDF page;
- a grounding without evidence reaches a conclusion;
- the assessment classifies a dimension it has not observed;
- the executive assessment omits its analytical basis, or stops stating the
  observed data before the judgement.

Run it with:

```powershell
& 'D:\Economists Hub\.venv\Scripts\python.exe' -m pytest 'D:\Economists Hub\tests' -q
```
