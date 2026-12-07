# Lab seed review checklist (lab manager)

> **Seed default, requires lab validation.** Every item below loaded as a **draft**. Nothing is approved, and nothing is orderable until you review and approve it. MediFlow is not a clinical authority. The ranges, critical limits, formulas and interpretations are common published defaults or placeholders. Check each against your analyzers, reagents, methods, population and local policy before approving.

How to use this list:

1. Open the test in **Lab → Catalog** and check each line in this list.
2. Edit the draft where your laboratory differs.
3. Use **Preview** to try values.
4. Submit the draft, then approve it.

Department bulk approval is possible, but only after a dialog lists exactly what will be approved.

**Before approving anything, confirm these:**

- **Ranges left empty on purpose:** they show **range required**. Enter your laboratory's validated interval.
- **Critical limits** are set only where listed, as commonly cited values. Set them from your critical-value policy.
- **LOINC codes:** none are seeded. After `flask lab-import-loinc` and `flask lab-map-loinc`, resolve each item marked pending or ambiguous with the picker.
- **Sensitive tests** (results never sent by WhatsApp or email): HIV, HBsAg, Anti-HCV, VDRL, the pregnancy test and the antenatal profile.
- **eGFR (CKD-EPI 2021, race-free):**
  - Its test vectors were computed from the published equation (Inker et al., N Engl J Med 2021;385:1737-49; National Kidney Foundation formula page).
  - Confirm one or two values against the NKF online calculator before approving.
  - Not reported under 18 years.
- **LDL** uses Friedewald and is not calculated when TG is 4.5 mmol/L or above.
- **INR** needs a mean normal PT and ISI per analyzer and reagent lot (Lab settings). Until then it shows "not calculable".

## Malaria rapid diagnostic test (Pf / Pan) (`MAL-RDT`)

- [ ] Department: Parasitology and infectious · Specimen: Capillary whole blood (also EDTA whole blood) · Turnaround: routine 30 min, STAT 15 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| P. falciparum (HRP2) (`pf`) | coded | — | Values: Negative (normal), Positive | — | — |
| Plasmodium Pan (pLDH) (`pan`) | coded | — | Values: Negative (normal), Positive | — | — |
| Control line valid (`control_line`) | text | — | — | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Malaria blood slide (species and density) (`MAL-BS`)

- [ ] Department: Parasitology and infectious · Specimen: EDTA whole blood · Turnaround: routine 60 min, STAT 30 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Species (`species`) | coded | — | Values: No parasites seen (normal), P. falciparum, P. vivax, P. ovale, P. malariae, Mixed infection | — | — |
| Parasite density (`density`) | numeric | /uL | **range required** | — | 0–2000000 |
| Stages seen (`stages`) | text | — | — | — | — |

- [ ] Rule (abnormal): when `species != 'No parasites seen'`: "Malaria parasites seen. Report species and density to the clinician."
- [ ] LOINC: map after importing the table (hints only).

## Stool microscopy (ova, cysts, parasites) (`STOOL-ME`)

- [ ] Department: Parasitology and infectious · Specimen: Stool · Turnaround: routine 120 min, STAT 60 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Macroscopic appearance (`appearance`) | text | — | — | — | — |
| Ova and cysts (`ova_cysts`) | coded | — | Values: No ova or cysts seen (normal), Ova or cysts seen | — | — |
| Organisms identified (`organisms`) | text | — | — | — | — |

- [ ] LOINC: map after importing the table (hints only).

## H. pylori antigen (stool) or antibody (serum) (`HPYL`)

- [ ] Department: Parasitology and infectious · Specimen: Stool (also Serum) · Turnaround: routine 60 min, STAT 30 min · Not sensitive
- [ ] Note: Specify the method on validation (stool antigen preferred for active infection).

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| H. pylori (`result`) | coded | — | Values: Negative (normal), Positive | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Typhoid (Salmonella Typhi) rapid test (`TYPH`)

- [ ] Department: Parasitology and infectious · Specimen: Serum (also Stool) · Turnaround: routine 60 min, STAT 30 min · Not sensitive
- [ ] Note: Widal-only testing is not recommended; record the kit used during validation.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| S. Typhi (`result`) | coded | — | Values: Negative (normal), Positive | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Brucella rapid test (`BRUC-RDT`)

- [ ] Department: Parasitology and infectious · Specimen: Serum · Turnaround: routine 60 min, STAT 30 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Brucella antibody (`result`) | coded | — | Values: Negative (normal), Positive | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Brucella agglutination titre (`BRUC-SAT`)

- [ ] Department: Parasitology and infectious · Specimen: Serum · Turnaround: routine 240 min, STAT 120 min · Not sensitive
- [ ] Note: Titre significance threshold must be set by the lab (seed marks 1:80 and above abnormal as a placeholder).

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Brucella agglutination titre (`titre`) | titre | — | Values: <1:20 (normal), 1:20 (normal), 1:40 (normal), 1:80, 1:160, >=1:320 | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Full haemogram (CBC with differential) (`FHG`)

- [ ] Department: Hematology · Specimen: EDTA whole blood · Turnaround: routine 60 min, STAT 30 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| White blood cells (`wbc`) | numeric | 10^9/L | all 18+ years: 4–11 | not set | 0.1–500 |
| Red blood cells (`rbc`) | numeric | 10^12/L | male 18+ years: 4.5–5.5<br>female 18+ years: 3.8–4.8 | not set | 0.5–10 |
| Haemoglobin (`hb`) | numeric | g/L | male 18+ years: 130–170<br>female 18+ years: 120–150 | male: ≤70 / ≥—<br>female: ≤70 / ≥— | 20–250 |
| Haematocrit (`hct`) | numeric | L/L | male 18+ years: 0.4–0.5<br>female 18+ years: 0.36–0.46 | not set | 0.05–0.8 |
| MCV (`mcv`) | numeric | fL | all 18+ years: 83–101 | not set | 40–150 |
| MCH (`mch`) | numeric | pg | all 18+ years: 27–32 | not set | 10–50 |
| MCHC (`mchc`) | numeric | g/L | all 18+ years: 315–345 | not set | 200–450 |
| RDW-CV (`rdw`) | numeric | % | all 18+ years: 11.6–14 | not set | 5–40 |
| Platelets (`plt`) | numeric | 10^9/L | all 18+ years: 150–410 | all: ≤20 / ≥1000 | 1–3000 |
| MPV (`mpv`) | numeric | fL | **range required** | — | 4–20 |
| Neutrophils % (`neut_pct`) | numeric | % | **range required** | — | 0–100 |
| Lymphocytes % (`lymph_pct`) | numeric | % | **range required** | — | 0–100 |
| Monocytes % (`mono_pct`) | numeric | % | **range required** | — | 0–100 |
| Eosinophils % (`eos_pct`) | numeric | % | **range required** | — | 0–100 |
| Basophils % (`baso_pct`) | numeric | % | **range required** | — | 0–100 |
| Neutrophils (absolute) (`neut_abs`) | numeric | 10^9/L | all 18+ years: 2–7 | not set | 0–200 |
| Lymphocytes (absolute) (`lymph_abs`) | numeric | 10^9/L | all 18+ years: 1–3 | not set | 0–200 |
| Monocytes (absolute) (`mono_abs`) | numeric | 10^9/L | all 18+ years: 0.2–1 | not set | 0–50 |
| Eosinophils (absolute) (`eos_abs`) | numeric | 10^9/L | all 18+ years: 0.02–0.5 | not set | 0–50 |
| Basophils (absolute) (`baso_abs`) | numeric | 10^9/L | all 18+ years: 0.02–0.1 | not set | 0–10 |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Critical limits: Seed default, requires lab validation. Commonly cited critical limit; set according to local critical-value policy.
- [ ] Rule (abnormal): when `abs(neut_pct + lymph_pct + mono_pct + eos_pct + baso_pct - 100) > 1`: "Differential percentages do not total 100%. Check the count before verifying."
- [ ] Rule (critical): when `flag_hb == 'critical_low'`: "Haemoglobin below the critical limit. Communicate to the clinician."
- [ ] Rule (critical): when `flag_plt == 'critical_low' or flag_plt == 'critical_high'`: "Platelet count at a critical limit. Communicate to the clinician."
- [ ] LOINC: map after importing the table (hints only).

## Erythrocyte sedimentation rate (Westergren) (`ESR`)

- [ ] Department: Hematology · Specimen: EDTA whole blood (also Citrated plasma) · Turnaround: routine 90 min, STAT 60 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| ESR (`esr`) | numeric | mm/h | male 18–50 years: 0–15<br>female 18–50 years: 0–20 | not set | 0–200 |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Under 50 years; rises with age.
- [ ] LOINC: map after importing the table (hints only).

## Blood group and Rh(D) (`BG-RH`)

- [ ] Department: Hematology · Specimen: EDTA whole blood · Turnaround: routine 60 min, STAT 20 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| ABO group (`abo`) | coded | — | Values: A (normal), B (normal), AB (normal), O (normal) | — | — |
| Rh(D) (`rhd`) | coded | — | Values: Positive (normal), Negative (normal) | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Sickling test (`SICKLE`)

- [ ] Department: Hematology · Specimen: EDTA whole blood · Turnaround: routine 120 min, STAT 60 min · Not sensitive
- [ ] Note: A positive sickling (solubility) test does not distinguish trait from disease; confirm by Hb electrophoresis.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Sickling (`result`) | coded | — | Values: Negative (normal), Positive | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Prothrombin time and INR (`PT-INR`)

- [ ] Department: Coagulation · Specimen: Citrated plasma · Turnaround: routine 90 min, STAT 45 min · Not sensitive
- [ ] Patient preparation: Record anticoagulant therapy. Fill the citrate tube to the line; process within 4 hours.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Prothrombin time (`pt`) | numeric | s | **range required** | — | 5–200 |
| INR (`inr`) | calculated | — | all 18+ years: 0.8–1.2 | not set | — |

- [ ] **Formula `inr`** (WHO INR): `pow(pt / mean_normal_pt, isi)`
  - Needs lab settings: mean_normal_pt, isi
  - Test case: PT 24 s, MNPT 12 s, ISI 1.0: 2.00
  - Test case: Calibration not configured: not calculable
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Not on anticoagulants; therapeutic targets are clinical.
- [ ] LOINC: map after importing the table (hints only).

## Activated partial thromboplastin time (`APTT`)

- [ ] Department: Coagulation · Specimen: Citrated plasma · Turnaround: routine 90 min, STAT 45 min · Not sensitive
- [ ] Note: Reference interval is reagent- and analyzer-specific: set it during validation.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| APTT (`aptt`) | numeric | s | **range required** | — | 10–300 |

- [ ] LOINC: map after importing the table (hints only).

## Random blood sugar (`RBS`)

- [ ] Department: Biochemistry · Specimen: Fluoride oxalate plasma (also Capillary whole blood, Serum) · Turnaround: routine 30 min, STAT 15 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Glucose (random) (`glucose`) | numeric | mmol/L | all 18+ years: 3.9–7.8 | all: ≤2.5 / ≥25 | 0.5–60 |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Critical limits: Seed default, requires lab validation. Commonly cited critical limit; set according to local critical-value policy.
- [ ] LOINC: map after importing the table (hints only).

## Fasting blood sugar (`FBS`)

- [ ] Department: Biochemistry · Specimen: Fluoride oxalate plasma (also Capillary whole blood, Serum) · Turnaround: routine 30 min, STAT 15 min · Not sensitive
- [ ] Patient preparation: Fast for at least 8 hours (water allowed).

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Glucose (fasting) (`glucose`) | numeric | mmol/L | all 18+ years: 3.9–5.5 | all: ≤2.5 / ≥25 | 0.5–60 |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Fasting 8 hours (ADA: 5.6-6.9 impaired fasting glucose). Critical limits: Seed default, requires lab validation. Commonly cited critical limit; set according to local critical-value policy.
- [ ] LOINC: map after importing the table (hints only).

## HbA1c (`HBA1C`)

- [ ] Department: Biochemistry · Specimen: EDTA whole blood · Turnaround: routine 240 min, STAT 120 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| HbA1c (NGSP) (`hba1c_pct`) | numeric | % | all 18+ years: 4–5.6 | not set | — |
| HbA1c (IFCC) (`hba1c_ifcc`) | calculated | mmol/mol | all 18+ years: 20–38 | not set | — |

- [ ] **Formula `hba1c_ifcc`** (derived): `(hba1c_pct - 2.15) * 10.929`
  - Test case: 6.5% = 48 mmol/mol
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. ADA: 5.7-6.4% prediabetes, 6.5% or above diabetes.
- [ ] LOINC: map after importing the table (hints only).

## Renal panel (urea, electrolytes, creatinine, eGFR) (`UEC`)

- [ ] Department: Biochemistry · Specimen: Serum (also Heparin plasma) · Turnaround: routine 120 min, STAT 60 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Urea (`urea`) | numeric | mmol/L | all 18+ years: 2.5–7.8 | not set | 0.5–100 |
| Creatinine (`creat`) | numeric | umol/L | male 18+ years: 62–106<br>female 18+ years: 44–80 | not set | 10–3000 |
| Sodium (`na`) | numeric | mmol/L | all 18+ years: 135–145 | all: ≤120 / ≥160 | 90–200 |
| Potassium (`k`) | numeric | mmol/L | all 18+ years: 3.5–5.1 | all: ≤2.5 / ≥6.5 | 1–12 |
| Chloride (`cl`) | numeric | mmol/L | all 18+ years: 98–107 | not set | 60–150 |
| eGFR (CKD-EPI 2021) (`egfr`) | calculated | mL/min/1.73m2 | all 18+ years: 90–— | not set | — |

- [ ] **Formula `egfr`** (CKD-EPI 2021 creatinine (race-free)): `142 * pow(min((creat / 88.4) / (0.7 if female else 0.9), 1), (-0.241 if female else -0.302)) * pow(max((creat / 88.4) / (0.7 if female else 0.9), 1), -1.2) * pow(0.9938, age) * (1.012 if female else 1)`
  - Only when `age >= 18`; otherwise "eGFR (CKD-EPI 2021) is not reported under 18 years"
  - Test case: Male 50 y, creatinine 88.4 umol/L (1.0 mg/dL): 91.7
  - Test case: Female 60 y, creatinine 61.88 umol/L (0.7 mg/dL): 98.95
  - Test case: Male 70 y, creatinine 176.8 umol/L (2.0 mg/dL): 35.24
  - Test case: Under 18: not reported
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Critical limits: Seed default, requires lab validation. Commonly cited critical limit; set according to local critical-value policy.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. KDIGO G1 is 90 or above; categories G2-G5 below.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Strongly method dependent (Jaffe vs enzymatic).
- [ ] Rule (abnormal): when `egfr < 60`: "eGFR below 60 mL/min/1.73m2. Interpret with clinical context; chronic kidney disease requires persistence for more than 3 months (KDIGO)."
- [ ] Rule (critical): when `flag_k == 'critical_low' or flag_k == 'critical_high'`: "Potassium at a critical limit. Exclude haemolysis and communicate to the clinician."
- [ ] LOINC: map after importing the table (hints only).

## Liver panel (`LFT`)

- [ ] Department: Biochemistry · Specimen: Serum · Turnaround: routine 180 min, STAT 90 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| ALT (`alt`) | numeric | U/L | **range required** | — | 1–10000 |
| AST (`ast`) | numeric | U/L | **range required** | — | 1–10000 |
| ALP (`alp`) | numeric | U/L | **range required** | — | 5–5000 |
| Total bilirubin (`tbil`) | numeric | umol/L | all 18+ years: 3–21 | not set | 0–1000 |
| Direct bilirubin (`dbil`) | numeric | umol/L | all 18+ years: 0–5 | not set | 0–800 |
| Indirect bilirubin (`ibil`) | calculated | umol/L | **range required** | — | — |
| Albumin (`alb`) | numeric | g/L | all 18+ years: 35–50 | not set | 5–70 |
| Total protein (`tp`) | numeric | g/L | all 18+ years: 60–80 | not set | 20–150 |
| Globulin (`glob`) | calculated | g/L | all 18+ years: 20–35 | not set | — |
| Albumin/globulin ratio (`ag_ratio`) | calculated | — | **range required** | — | — |

- [ ] **Formula `ibil`** (derived): `tbil - dbil`
  - Test case: 20 - 5 = 15
- [ ] **Formula `glob`** (derived): `tp - alb`
  - Test case: 72 - 42 = 30
- [ ] **Formula `ag_ratio`** (derived): `alb / (tp - alb)`
  - Test case: 42 / 30 = 1.4
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population.
- [ ] LOINC: map after importing the table (hints only).

## Lipid profile (`LIPID`)

- [ ] Department: Biochemistry · Specimen: Serum · Turnaround: routine 180 min, STAT 120 min · Not sensitive
- [ ] Patient preparation: Fast 9-12 hours for triglycerides and calculated LDL.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Total cholesterol (`tc`) | numeric | mmol/L | all 18+ years: —–5.2 | not set | — |
| HDL cholesterol (`hdl`) | numeric | mmol/L | male 18+ years: 1–—<br>female 18+ years: 1.2–— | not set | — |
| Triglycerides (`tg`) | numeric | mmol/L | all 18+ years: —–1.7 | not set | — |
| LDL cholesterol (calculated) (`ldl`) | calculated | mmol/L | all 18+ years: —–3.4 | not set | — |
| Non-HDL cholesterol (`non_hdl`) | calculated | mmol/L | all 18+ years: —–4.1 | not set | — |

- [ ] **Formula `ldl`** (friedewald): `tc - hdl - tg / 2.2`
  - Only when `tg < 4.5`; otherwise "Not calculable: triglycerides 4.5 mmol/L (400 mg/dL) or above"
  - Test case: TC 5.2, HDL 1.3, TG 1.5: 3.22
  - Test case: TG 4.5: not calculable
- [ ] **Formula `non_hdl`** (derived): `tc - hdl`
  - Test case: 5.2 - 1.3 = 3.9
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Desirable below 5.2 mmol/L (NCEP ATP III); targets depend on risk.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Low HDL below 1.0 (men) / 1.2 (women).
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. NCEP: LDL goal + 0.8 mmol/L.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Near optimal below 3.4 mmol/L (NCEP ATP III); targets depend on risk.
- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Normal below 1.7 mmol/L (NCEP ATP III), fasting.
- [ ] LOINC: map after importing the table (hints only).

## Uric acid (`URIC`)

- [ ] Department: Biochemistry · Specimen: Serum · Turnaround: routine 120 min, STAT 60 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Uric acid (`urate`) | numeric | umol/L | male 18+ years: 200–430<br>female 18+ years: 140–360 | not set | 10–2000 |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population.
- [ ] LOINC: map after importing the table (hints only).

## C-reactive protein (`CRP`)

- [ ] Department: Biochemistry · Specimen: Serum · Turnaround: routine 120 min, STAT 60 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| CRP (`crp`) | numeric | mg/L | all 18+ years: —–5 | not set | 0–1000 |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population.
- [ ] LOINC: map after importing the table (hints only).

## Urinalysis (dipstick and microscopy) (`UA`)

- [ ] Department: Urinalysis · Specimen: Urine (random) · Turnaround: routine 60 min, STAT 30 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Colour (`colour`) | text | — | — | — | — |
| Appearance (`appearance`) | text | — | — | — | — |
| pH (`ph`) | numeric | — | all 0+ years: 4.5–8 | not set | 4–10 |
| Specific gravity (`sg`) | numeric | — | all 0+ years: 1.005–1.03 | not set | 1–1.06 |
| Protein (`protein`) | semi_quantitative | — | Values: Negative (normal), Trace, +, ++, +++ | — | — |
| Glucose (`glucose`) | semi_quantitative | — | Values: Negative (normal), Trace, +, ++, +++ | — | — |
| Ketones (`ketones`) | semi_quantitative | — | Values: Negative (normal), Trace, +, ++, +++ | — | — |
| Blood (`blood`) | semi_quantitative | — | Values: Negative (normal), Trace, +, ++, +++ | — | — |
| Bilirubin (`bilirubin`) | semi_quantitative | — | Values: Negative (normal), Trace, +, ++, +++ | — | — |
| Urobilinogen (`urobilinogen`) | semi_quantitative | — | Values: Normal (normal), +, ++, +++ | — | — |
| Nitrite (`nitrite`) | coded | — | Values: Negative (normal), Positive | — | — |
| Leukocyte esterase (`leukocytes`) | semi_quantitative | — | Values: Negative (normal), Trace, +, ++, +++ | — | — |
| Pus cells (WBC) (`micro_wbc`) | numeric | /hpf | all 0+ years: 0–5 | not set | — |
| Red cells (RBC) (`micro_rbc`) | numeric | /hpf | all 0+ years: 0–2 | not set | — |
| Epithelial cells (`epithelial`) | text | — | — | — | — |
| Casts (`casts`) | text | — | — | — | — |
| Crystals (`crystals`) | text | — | — | — | — |
| Organisms / yeast / T. vaginalis (`organisms`) | text | — | — | — | — |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population.
- [ ] LOINC: map after importing the table (hints only).

## HIV 1/2 antibody (`HIV`)

- [ ] Department: Serology · Specimen: Serum (also Capillary whole blood, EDTA whole blood) · Turnaround: routine 30 min, STAT 15 min · **Sensitive**
- [ ] Note: Follow the national testing algorithm; a single reactive rapid test is not a diagnosis.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| HIV 1/2 (`result`) | coded | — | Values: Non-reactive (normal), Reactive, Indeterminate | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Hepatitis B surface antigen (`HBSAG`)

- [ ] Department: Serology · Specimen: Serum · Turnaround: routine 30 min, STAT 15 min · **Sensitive**

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| HBsAg (`result`) | coded | — | Values: Non-reactive (normal), Reactive, Indeterminate | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Hepatitis C antibody (`HCV`)

- [ ] Department: Serology · Specimen: Serum · Turnaround: routine 30 min, STAT 15 min · **Sensitive**

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| Anti-HCV (`result`) | coded | — | Values: Non-reactive (normal), Reactive, Indeterminate | — | — |

- [ ] LOINC: map after importing the table (hints only).

## VDRL (syphilis screen) (`VDRL`)

- [ ] Department: Serology · Specimen: Serum · Turnaround: routine 60 min, STAT 30 min · **Sensitive**
- [ ] Note: A reactive non-treponemal test needs treponemal confirmation.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| VDRL (`result`) | coded | — | Values: Non-reactive (normal), Reactive, Indeterminate | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Pregnancy test (urine hCG) (`HCG`)

- [ ] Department: Serology · Specimen: Urine (random) · Turnaround: routine 30 min, STAT 15 min · **Sensitive**
- [ ] Note: Both outcomes are marked normal: a positive result is not abnormal by itself; the lab manager decides.

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| hCG (`result`) | coded | — | Values: Negative (normal), Positive (normal) | — | — |

- [ ] LOINC: map after importing the table (hints only).

## Thyroid panel (TSH, fT3, fT4) (`TFT`)

- [ ] Department: Immunoassay and endocrinology · Specimen: Serum · Turnaround: routine 1440 min, STAT 240 min · Not sensitive

| Parameter | Type | Unit | Reference range (draft) | Critical (draft) | Plausibility |
| --- | --- | --- | --- | --- | --- |
| TSH (`tsh`) | numeric | mIU/L | all 18+ years: 0.4–4 | not set | — |
| Free T4 (`ft4`) | numeric | pmol/L | **range required** | — | — |
| Free T3 (`ft3`) | numeric | pmol/L | **range required** | — | — |

- Range source: Seed default, requires lab validation. Commonly published adult reference interval (SI); confirm against your analyzer, method and population. Assay dependent; not for pregnancy.
- [ ] LOINC: map after importing the table (hints only).

## Panels

- [ ] **Antenatal profile** (`ANC-PROF`, Serology, sensitive): FHG, BG-RH, HIV, HBSAG, VDRL, UA. Approve its member tests first.
- [ ] **Fever workup** (`FEVER`, Parasitology and infectious): MAL-RDT, MAL-BS, FHG, TYPH, UA. Approve its member tests first.
- [ ] **Diabetes review** (`DM-REVIEW`, Biochemistry): FBS, HBA1C, UEC, LIPID, UA. Approve its member tests first.
- [ ] **Liver and renal panel** (`LFT-UEC`, Biochemistry): LFT, UEC. Approve its member tests first.
- [ ] **Coagulation screen** (`COAG-SCR`, Coagulation): PT-INR, APTT. Approve its member tests first.

## Unit conversions (data, used by the engine)

| Analyte | From | To | Factor | Offset |
| --- | --- | --- | --- | --- |
| creatinine | umol/L | mg/dL | 0.0113122 | 0 |
| glucose | mmol/L | mg/dL | 18.016 | 0 |
| cholesterol | mmol/L | mg/dL | 38.67 | 0 |
| triglycerides | mmol/L | mg/dL | 88.57 | 0 |
| bilirubin | umol/L | mg/dL | 0.0584795 | 0 |
| uric_acid | umol/L | mg/dL | 0.0168124 | 0 |
| urea | mmol/L | mg/dL | 2.801 | 0 |
| hba1c | % | mmol/mol | 10.929 | -23.5 |
| generic | g/L | g/dL | 0.1 | 0 |
