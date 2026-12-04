# ZOGO Home public datasets: licence and source check

Status: **NOT VERIFIED.** Every field below is a placeholder to be filled from the dataset's official source page. Nothing here may be cited as a verified licence, size or sampling rate until the "Verified on" row has a date and the reviewer's initials.

This file supports home-safety task 43.1 (owner confirmation) and Requirements 32 to 42 in `.kiro/specs/home-safety/`.

## Licence gate

The importer accepts only these licences (Requirement 32):

| Licence | Allowed |
|---|---|
| CC0 1.0 | Yes |
| CC BY 4.0 (or 3.0) | Yes, with attribution |
| ODC-By 1.0 | Yes, with attribution |
| Any NC (non-commercial) licence | No |
| Any ND (no-derivatives) licence | No |
| Share-alike (CC BY-SA, ODbL) | No, until the owner decides |
| Unknown or custom terms | No |

A dataset that fails the gate stays disabled in its manifest.

## How to fill in a dataset table

1. Open the official source page listed under "Where to check". Do not rely on mirrors, blog posts or summaries.
2. Copy facts in your own words. Quote at most a short phrase, and record the exact URL you read.
3. Fill every row. Write "not stated" when the page does not say, rather than guessing.
4. Set "Verified on" to the date and your initials, then set the summary row for that dataset.

## Datasets

### 1. uci-household-power

Where to check: UCI Machine Learning Repository, "Individual household electric power consumption" (dataset 235), https://archive.ics.uci.edu/dataset/235

| Field | Value |
|---|---|
| Source URL read | NOT VERIFIED |
| Licence and version | NOT VERIFIED |
| Required attribution text | NOT VERIFIED |
| May an excerpt be committed? | NOT VERIFIED |
| Login or API key needed to download? | NOT VERIFIED |
| Direct download URL and format | NOT VERIFIED |
| Compressed / uncompressed size | NOT VERIFIED |
| Row count | NOT VERIFIED |
| Sampling interval | NOT VERIFIED |
| Columns / signals | NOT VERIFIED |
| Time zone and date format | NOT VERIFIED |
| Personal-data or ethics notes | NOT VERIFIED |
| Passes licence gate? | NOT VERIFIED |
| Verified on | — |

### 2. uci-occupancy-room

Where to check: UCI Machine Learning Repository, "Occupancy Detection" (dataset 357), https://archive.ics.uci.edu/dataset/357

| Field | Value |
|---|---|
| Source URL read | NOT VERIFIED |
| Licence and version | NOT VERIFIED |
| Required attribution text | NOT VERIFIED |
| May an excerpt be committed? | NOT VERIFIED |
| Login or API key needed to download? | NOT VERIFIED |
| Direct download URL and format | NOT VERIFIED |
| Compressed / uncompressed size | NOT VERIFIED |
| Row count | NOT VERIFIED |
| Sampling interval | NOT VERIFIED |
| Columns / signals | NOT VERIFIED |
| Time zone and date format | NOT VERIFIED |
| Personal-data or ethics notes | NOT VERIFIED (the occupancy label is behavioural; Requirement 38 excludes it) |
| Passes licence gate? | NOT VERIFIED |
| Verified on | — |

### 3. smoke-iot-lab

Where to check: the Kaggle "Smoke Detection Dataset" page, and the original upstream source and terms it cites. If the Kaggle licence and the upstream terms differ, the stricter one applies.

| Field | Value |
|---|---|
| Source URL read (Kaggle) | NOT VERIFIED |
| Source URL read (upstream) | NOT VERIFIED |
| Licence and version | NOT VERIFIED |
| Required attribution text | NOT VERIFIED |
| May an excerpt be committed? | NOT VERIFIED |
| Login or API key needed to download? | NOT VERIFIED (Kaggle usually requires an account) |
| Direct download URL and format | NOT VERIFIED |
| Compressed / uncompressed size | NOT VERIFIED |
| Row count | NOT VERIFIED |
| Sampling interval | NOT VERIFIED |
| Columns / signals | NOT VERIFIED |
| Time zone and date format | NOT VERIFIED |
| Personal-data or ethics notes | NOT VERIFIED |
| Passes licence gate? | NOT VERIFIED |
| Verified on | — |

### 4. refit-load (optional)

Where to check: Loughborough University repository, REFIT electrical load measurements, https://doi.org/10.17028/rd.lboro.2070091

| Field | Value |
|---|---|
| Source URL read | NOT VERIFIED |
| Licence and version | NOT VERIFIED |
| Required attribution text | NOT VERIFIED |
| May an excerpt be committed? | NOT VERIFIED |
| Login or API key needed to download? | NOT VERIFIED |
| Direct download URL and format | NOT VERIFIED |
| Compressed / uncompressed size | NOT VERIFIED |
| Row count | NOT VERIFIED |
| Sampling interval | NOT VERIFIED |
| Columns / signals | NOT VERIFIED |
| Time zone and date format | NOT VERIFIED |
| Personal-data or ethics notes | NOT VERIFIED |
| Passes licence gate? | NOT VERIFIED |
| Verified on | — |

### 5. battledim-leakage (optional)

Where to check: the BattLeDIM dataset record on Zenodo. Note: this is a simulated water-distribution network, not household data.

| Field | Value |
|---|---|
| Source URL read | NOT VERIFIED |
| Licence and version | NOT VERIFIED |
| Required attribution text | NOT VERIFIED |
| May an excerpt be committed? | NOT VERIFIED |
| Login or API key needed to download? | NOT VERIFIED |
| Direct download URL and format | NOT VERIFIED |
| Compressed / uncompressed size | NOT VERIFIED |
| Row count | NOT VERIFIED |
| Sampling interval | NOT VERIFIED |
| Columns / signals | NOT VERIFIED |
| Time zone and date format | NOT VERIFIED |
| Personal-data or ethics notes | NOT VERIFIED |
| Passes licence gate? | NOT VERIFIED |
| Verified on | — |

## Open gap: household water and gas

No openly licensed household water-meter or gas-consumption dataset has been identified yet. Until one passes the licence gate, water and gas leaks are represented only by synthetic overlays on real background data, labelled as synthetic (Requirement 37).

| Candidate | Source URL | Licence | Passes gate? | Notes |
|---|---|---|---|---|
| (none found yet) | | | | |

## Summary

| Dataset | Licence | Passes gate | Manual download | Recommended |
|---|---|---|---|---|
| uci-household-power | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | Proposed |
| uci-occupancy-room | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | Proposed |
| smoke-iot-lab | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | Proposed |
| refit-load | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | Optional |
| battledim-leakage | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | Optional |

Every manifest stays disabled and unpinned until its row above is verified.