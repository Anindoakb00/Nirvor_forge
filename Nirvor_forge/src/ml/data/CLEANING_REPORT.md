# Cleaning Report — `data/medicines_clean.csv`

Source: `data/medicines_raw.csv` → Output: `data/medicines_clean.csv`

## Row accounting

| Stage | Rows |
|---|---:|
| Raw rows loaded | 21,714 |
| Dropped: missing/blank brand_name or generic_name | 2 |
| Dropped: corrupted/unparseable text after cleaning | 0 |
| Dropped: duplicates on brand/generic/strength/dosage_form | 117 |
| Final clean rows | 21,595 |

## Columns

Kept (5): `brand_name`, `generic_name`, `strength`, `dosage_form`, `manufacturer`  
Dropped (5): `brand_id`, `type`, `slug`, `package_container`, `package_size`

## Imputation (filled with `'unknown'`, rows kept)

| Column | Values imputed |
|---|---:|
| strength | 849 |
| dosage_form | 0 |
| manufacturer | 0 |

## Data Cleaning Rules — verification checklist

- [x] Schema is exactly the 5 whitelisted columns, in order
- [x] No price/MRP/pack/URL/ID/description columns
- [x] Column names are lowercase snake_case
- [x] 0 nulls/blank in brand_name
- [x] 0 nulls/blank in generic_name
- [x] 0 nulls anywhere (missing strength/form imputed as 'unknown')
- [x] 0 duplicates on brand/generic/strength/dosage_form
- [x] brand_name is title-cased
- [x] No corrupted/unparseable brand or generic text
- [x] No HTML tags
- [x] Pure ASCII text (no encoding corruption)
- [x] No leading/trailing/double whitespace
- [x] No bare abbreviations (Tab/Cap/Syp) left in dosage_form
- [x] File re-reads as UTF-8

Text fixes applied: HTML-unescape + tag strip, curly quotes → `'`, NBSP → space, `µg` → `mcg`, `β` → `beta-`, remaining non-ASCII removed, whitespace collapsed.
